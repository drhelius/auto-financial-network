"""Calls from the BFF to core and agents: web key, forwarded identity, timeouts and clean error mapping."""

import logging
import os
from typing import Any, Literal

import httpx
from afn_shared.auth import web_key
from fastapi import Request

from afn_web.security import User

log = logging.getLogger("afn.web.backend")

Service = Literal["core", "agents"]

DEFAULT_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
HEALTH_TIMEOUT = httpx.Timeout(3.0, connect=2.0)
LONG_TIMEOUT = httpx.Timeout(120.0, connect=5.0)
# Container Apps ingress ends HTTP requests at 240 s.
MAX_TIMEOUT = httpx.Timeout(230.0, connect=5.0)


class BackendError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def base_url(service: Service) -> str:
    if service == "core":
        return os.environ.get("AFN_CORE_URL", "http://localhost:8101").rstrip("/")
    return os.environ.get("AFN_AGENTS_URL", "http://localhost:8102").rstrip("/")


def backend_headers(user: User) -> dict[str, str]:
    """Built from scratch: client-supplied X-AFN-* headers are never forwarded."""
    return {"X-AFN-Key": web_key(), "X-AFN-User": user.name, "X-AFN-Role": user.role}


def client(request: Request) -> httpx.AsyncClient:
    return request.app.state.http


def _detail(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return ""
    if isinstance(body, dict):
        detail = body.get("detail", body.get("error"))
        if isinstance(detail, str):
            return detail[:300]
        if isinstance(detail, list) and detail and isinstance(detail[0], dict):
            first = detail[0]
            loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
            return f"invalid request: {loc} {first.get('msg', '')}".strip()[:300]
    return ""


def map_status(service: Service, r: httpx.Response) -> BackendError:
    status = r.status_code
    if status == 401:
        log.error("%s rejected the web key", service)
        return BackendError(502, f"{service} rejected the web key")
    if status == 503:
        return BackendError(503, _detail(r) or f"{service} unavailable")
    if status >= 500:
        log.warning("%s returned %s", service, status)
        return BackendError(502, f"{service} error ({status})")
    return BackendError(status, _detail(r) or f"{service} returned {status}")


async def call(
    http: httpx.AsyncClient,
    service: Service,
    method: str,
    path: str,
    user: User,
    *,
    params: dict[str, Any] | None = None,
    json: Any = None,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
) -> httpx.Response:
    params = {k: v for k, v in (params or {}).items() if v is not None}
    try:
        r = await http.request(
            method,
            f"{base_url(service)}{path}",
            headers=backend_headers(user),
            params=params,
            json=json,
            timeout=timeout,
        )
    except httpx.TimeoutException as exc:
        raise BackendError(504, f"{service} timed out") from exc
    except httpx.HTTPError as exc:
        log.warning("%s unreachable: %s", service, type(exc).__name__)
        raise BackendError(502, f"{service} unreachable") from exc
    if r.status_code >= 400:
        raise map_status(service, r)
    return r


async def call_json(http: httpx.AsyncClient, service: Service, method: str, path: str, user: User, **kw) -> Any:
    r = await call(http, service, method, path, user, **kw)
    try:
        return r.json()
    except ValueError as exc:
        raise BackendError(502, f"{service} returned invalid JSON") from exc


async def probe(http: httpx.AsyncClient, service: Service) -> tuple[bool, dict]:
    """Unauthenticated /healthz probe. Returns (reachable, body)."""
    try:
        r = await http.get(f"{base_url(service)}/healthz", timeout=HEALTH_TIMEOUT)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        return r.status_code == 200, body if isinstance(body, dict) else {}
    except (httpx.HTTPError, ValueError):
        return False, {}
