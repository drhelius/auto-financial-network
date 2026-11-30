import hmac
import os
from dataclasses import dataclass

from fastapi import Header, HTTPException

AGENTS = ("liquidity", "fraud", "kyc", "support", "reporting")


@dataclass(frozen=True)
class Caller:
    kind: str  # "web" or "agent"
    name: str  # "web" or the agent name
    user: str = ""
    role: str = ""


def _keys() -> dict[str, str]:
    keys = {f"AFN_KEY_{a.upper()}": a for a in AGENTS}
    keys["AFN_KEY_WEB"] = "web"
    return {os.environ[k]: name for k, name in keys.items() if os.environ.get(k)}


def resolve_caller(key: str | None, user: str | None = None, role: str | None = None) -> Caller | None:
    if not key:
        return None
    for known, name in _keys().items():
        if hmac.compare_digest(known, key):
            if name == "web":
                return Caller("web", "web", user or "", role or "viewer")
            return Caller("agent", name)
    return None


def require_caller(
    x_afn_key: str | None = Header(default=None),
    x_afn_user: str | None = Header(default=None),
    x_afn_role: str | None = Header(default=None),
) -> Caller:
    """FastAPI dependency: the key, not the body, decides who is calling."""
    caller = resolve_caller(x_afn_key, x_afn_user, x_afn_role)
    if caller is None:
        raise HTTPException(status_code=401, detail="missing or unknown X-AFN-Key")
    return caller


def require_web(
    x_afn_key: str | None = Header(default=None),
    x_afn_user: str | None = Header(default=None),
    x_afn_role: str | None = Header(default=None),
) -> Caller:
    caller = require_caller(x_afn_key, x_afn_user, x_afn_role)
    if caller.kind != "web":
        raise HTTPException(status_code=403, detail="web key required")
    return caller


def agent_key(agent: str) -> str:
    return os.environ.get(f"AFN_KEY_{agent.upper()}", "")


def web_key() -> str:
    return os.environ.get("AFN_KEY_WEB", "")
