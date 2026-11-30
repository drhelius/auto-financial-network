"""Identity, roles, CSRF and rate limiting for the BFF."""

import os
import time
from collections import deque
from dataclasses import dataclass
from typing import Literal

from fastapi import Depends, HTTPException, Request

DEV_USER = "dev@localhost"
PRINCIPAL_HEADER = "x-ms-client-principal-name"
CSRF_HEADER = "x-afn-csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class User:
    name: str
    role: Literal["operator", "viewer"]

    def as_dict(self) -> dict:
        return {"name": self.name, "role": self.role}


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def easy_auth_required() -> bool:
    """Production: Easy Auth sits in front of the app and is the only source of identity."""
    return _truthy(os.environ.get("REQUIRE_EASY_AUTH")) or _truthy(os.environ.get("WEBSITE_AUTH_ENABLED"))


def deployed() -> bool:
    # Set by Azure Container Apps on every replica.
    return bool(os.environ.get("CONTAINER_APP_NAME"))


def operators() -> set[str]:
    return {u.strip().lower() for u in os.environ.get("AFN_OPERATORS", "").split(",") if u.strip()}


def role_for(name: str) -> Literal["operator", "viewer"]:
    return "operator" if name.lower() in operators() else "viewer"


def _valid_name(name: str) -> bool:
    return 0 < len(name) <= 256 and name.isascii() and name.isprintable()


def current_user(request: Request) -> User:
    name = request.headers.get(PRINCIPAL_HEADER, "").strip()
    if easy_auth_required():
        if not name:
            raise HTTPException(status_code=401, detail="sign-in required")
        if not _valid_name(name):
            raise HTTPException(status_code=401, detail="invalid identity")
        return User(name, role_for(name))
    if deployed():
        # Deployed without Easy Auth: nothing strips spoofed identity headers, so never trust them.
        return User("anonymous", "viewer")
    if name and _valid_name(name):
        return User(name, role_for(name))
    return User(DEV_USER, "operator")


def require_operator(user: User = Depends(current_user)) -> User:
    if user.role != "operator":
        raise HTTPException(status_code=403, detail="operator role required")
    return user


def csrf_ok(request: Request) -> bool:
    return request.method in SAFE_METHODS or request.headers.get(CSRF_HEADER) == "1"


class RateLimiter:
    """Sliding-window limiter per key (in memory, per replica)."""

    def __init__(self, limit: int, window_s: float = 60.0) -> None:
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str, now: float | None = None) -> float | None:
        """Record a hit; return seconds to wait when the key is over the limit, else None."""
        now = time.monotonic() if now is None else now
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= self.window_s:
            hits.popleft()
        if len(hits) >= self.limit:
            return max(0.0, self.window_s - (now - hits[0]))
        hits.append(now)
        if len(self._hits) > 10_000:
            self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < self.window_s}
        return None

    def reset(self) -> None:
        self._hits.clear()
