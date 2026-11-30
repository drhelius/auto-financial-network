"""Aggregated self-test: web, core health and store, agents health, core probes, model pings."""

import asyncio
import os
from typing import Any

import httpx
from afn_shared.models import SelfTestCheck, SelfTestResult

from afn_web.backend import LONG_TIMEOUT, BackendError, call_json, probe
from afn_web.security import User


def _store_check(body: dict) -> SelfTestCheck:
    store = body.get("store")
    if body.get("store_ok"):
        if store == "sql":
            return SelfTestCheck(name="store", ok=True, detail="SQL reachable via private endpoint")
        return SelfTestCheck(name="store", ok=True, detail=f"{store} store (local development)")
    return SelfTestCheck(name="store", ok=False, detail=f"store not ready ({store or 'unknown'})")


def _checks_from(body: Any, prefix: str) -> list[SelfTestCheck]:
    """Accept a SelfTestResult, or the agents model-ping shape {ok, models: [{model, ok, latency_ms, error}]}."""
    if isinstance(body, dict) and isinstance(body.get("checks"), list):
        out = []
        for c in body["checks"]:
            if isinstance(c, dict):
                out.append(
                    SelfTestCheck(
                        name=str(c.get("name", prefix))[:120],
                        ok=bool(c.get("ok")),
                        detail=str(c.get("detail", ""))[:500],
                    )
                )
        return out or [SelfTestCheck(name=prefix, ok=bool(body.get("ok")), detail="no checks reported")]
    if isinstance(body, dict) and isinstance(body.get("models"), list):
        out = []
        for m in body["models"]:
            if not isinstance(m, dict):
                continue
            ok = bool(m.get("ok"))
            detail = f"{m.get('latency_ms')} ms" if ok else str(m.get("error", "failed"))[:300]
            out.append(SelfTestCheck(name=f"model {m.get('model', '?')}", ok=ok, detail=detail))
        return out or [SelfTestCheck(name=prefix, ok=False, detail="no model deployments configured")]
    return [SelfTestCheck(name=prefix, ok=False, detail="unexpected response")]


async def _remote(http: httpx.AsyncClient, service: str, path: str, user: User, name: str) -> list[SelfTestCheck]:
    try:
        body = await call_json(http, service, "POST", path, user, timeout=LONG_TIMEOUT)  # type: ignore[arg-type]
    except BackendError as exc:
        return [SelfTestCheck(name=name, ok=False, detail=exc.message)]
    return _checks_from(body, name)


async def run_selftest(http: httpx.AsyncClient, user: User) -> SelfTestResult:
    (core_ok, core), (agents_ok, agents), core_checks, model_checks = await asyncio.gather(
        probe(http, "core"),
        probe(http, "agents"),
        _remote(http, "core", "/selftest", user, "core probes"),
        _remote(http, "agents", "/selftest/models", user, "model ping"),
    )
    checks = [
        SelfTestCheck(name="web", ok=True, detail=f"BFF up (version {os.environ.get('AFN_VERSION', 'dev')})"),
        SelfTestCheck(name="core", ok=core_ok, detail="healthy" if core_ok else "unreachable"),
    ]
    checks.append(_store_check(core) if core_ok else SelfTestCheck(name="store", ok=False, detail="core unreachable"))
    agents_detail = f"healthy, brain {agents.get('brain', '?')}" if agents_ok else "unreachable"
    checks.append(SelfTestCheck(name="agents", ok=agents_ok, detail=agents_detail))
    checks += core_checks + model_checks
    return SelfTestResult(ok=all(c.ok for c in checks), checks=checks)
