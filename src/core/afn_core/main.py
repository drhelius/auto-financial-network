"""core API (DESIGN 14.1 and 14.5): the only state owner and the Policy Gateway.

The X-AFN-Key header decides the caller. Agent keys: day lifecycle (as actor "system"), observe, tools, decisions and
contacts. Web key: reads, and for the operator role, approvals, control, admin and inject.
"""

import gzip
import hashlib
import json
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import date as Date
from pathlib import Path
from typing import Annotated, Literal

from afn_shared.auth import Caller, require_caller, require_web
from afn_shared.models import (
    ApprovalDecision,
    BackfillRequest,
    ControlUpdate,
    DecisionRecord,
    OpenDayRequest,
    ScenarioSpec,
    SelfTestCheck,
    SelfTestResult,
    ToolRequest,
)
from afn_shared.telemetry import setup_telemetry
from afn_shared.tools import TOOLS
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from afn_core.service import Service, ServiceError
from afn_core.store import open_store

setup_telemetry("core")
log = logging.getLogger("afn.core")

# Repo root in local development (src/core/afn_core); containers set the env vars.
_PARENTS = Path(__file__).resolve().parents
ROOT = _PARENTS[min(3, len(_PARENTS) - 1)]
KNOWLEDGE_DIR = Path(os.environ.get("AFN_KNOWLEDGE_DIR") or ROOT / "knowledge")
RUNS_DIR = Path(os.environ.get("AFN_RUNS_DIR") or ROOT / "runs")
state: dict = {"svc": None, "store_kind": os.environ.get("AFN_STORE", "sqlite"), "error": None}


def _tracer():
    if not os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        return None
    from opentelemetry import trace

    return trace.get_tracer("afn.core")


def _init() -> None:
    """Open the store and start the service; retry with backoff so a slow database never crashes the app."""
    delay = 2.0
    while True:
        store = None
        try:
            store = open_store()
            svc = Service(store, KNOWLEDGE_DIR, RUNS_DIR, tracer=_tracer())
            svc.startup(auto_seed=os.environ.get("AFN_AUTO_SEED", "1") != "0", background=True)
            state.update(svc=svc, store_kind=store.kind, error=None)
            log.info("core ready: store %s", store.kind)
            return
        except Exception as exc:
            state["error"] = f"{type(exc).__name__}: {exc}"[:300]
            log.exception("core init failed; retrying in %.0f s", delay)
            if store is not None:
                try:
                    store.close()
                except Exception:  # noqa: S110 - best effort before retrying
                    pass
            time.sleep(delay)
            delay = min(delay * 2, 30)


@asynccontextmanager
async def lifespan(_: FastAPI):
    threading.Thread(target=_init, daemon=True, name="afn-core-init").start()
    yield
    svc: Service | None = state["svc"]
    if svc is not None:
        with svc.lock:
            svc.audit.flush()
        svc.store.close()


app = FastAPI(title="AFN core", lifespan=lifespan)


@app.exception_handler(ServiceError)
async def _service_error(_: Request, exc: ServiceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": exc.message, "code": exc.code,
                                                         "rule_id": exc.code})


@app.exception_handler(Exception)
async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "internal error", "code": "INTERNAL"})


# ---------------------------------------------------------------- dependencies
def get_svc() -> Service:
    svc: Service | None = state["svc"]
    if svc is None or not svc.ready:
        raise ServiceError(503, "NOT_READY", "Core is starting: the store is not ready yet.")
    return svc


def require_agent(caller: Annotated[Caller, Depends(require_caller)]) -> Caller:
    if caller.kind != "agent":
        raise HTTPException(status_code=403, detail="agent key required")
    return caller


def require_operator(caller: Annotated[Caller, Depends(require_web)]) -> Caller:
    if caller.role != "operator":
        raise HTTPException(status_code=403, detail="operator role required")
    return caller


Svc = Annotated[Service, Depends(get_svc)]
AnyCaller = Annotated[Caller, Depends(require_caller)]
Web = Annotated[Caller, Depends(require_web)]
Agent = Annotated[Caller, Depends(require_agent)]
Operator = Annotated[Caller, Depends(require_operator)]
DayParam = Annotated[str, PathParam(max_length=10)]
FromQ = Annotated[Date | None, Query(alias="from")]


def actor(caller: Caller) -> str:
    return (caller.user or "officer")[:200]


class ContactRequest(BaseModel):
    outlet_id: str = Field(max_length=40)
    message: str = Field(min_length=1, max_length=2000)


def _iso(d: Date | None) -> str | None:
    return d.isoformat() if d else None


# ---------------------------------------------------------------- health and self-test
@app.get("/healthz")
def healthz() -> dict:
    svc: Service | None = state["svc"]
    store_ok = False
    if svc is not None and svc.ready:
        try:
            store_ok = bool(svc.store.ping())
        except Exception as exc:
            state["error"] = f"{type(exc).__name__}: {exc}"[:300]
    return {
        "service": "core",
        "status": "ok",
        "store": state["store_kind"] if svc is not None else "initialising",
        "store_ok": store_ok,
        "store_error": None if store_ok else state["error"],
        "ready": bool(svc is not None and svc.ready),
        "seeding": dict(svc.seeding) if svc is not None else {},
        "version": os.environ.get("AFN_VERSION", "dev"),
    }


@app.post("/selftest")
def selftest(_: Web, s: Svc) -> dict:
    checks: list[SelfTestCheck] = []

    def probe(name: str, fn) -> None:
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"[:300]
        checks.append(SelfTestCheck(name=name, ok=ok, detail=detail))

    probe("core store", lambda: (bool(s.store.ping()), f"{s.store.kind} reachable"))
    probe("core calendar", lambda: (s.world is not None,
                                    f"{len(s.store.days_list())} days stored; seeding {s.seeding.get('state')}"))

    def audit():
        v = s.audit_verify()
        ledger = {True: ", ledger verified", False: ", LEDGER FAILED", None: ""}[v.get("ledger_ok")]
        return v["ok"] and v.get("ledger_ok") is not False, f"{v['entries']} entries, hash chain " \
            f"{'intact' if v['ok'] else 'broken at ' + str(v['first_bad_seq'])}{ledger}"

    probe("audit chain", audit)

    def gateway():
        sections = len(s.knowledge.ids())
        ctrl = s.get_control()
        return bool(TOOLS) and sections > 0, (f"{len(TOOLS)} tools, {sections} policy sections, kill switch "
                                              f"{'ON' if ctrl['kill_switch'] else 'off'}")

    probe("policy gateway", gateway)
    return SelfTestResult(ok=all(c.ok for c in checks), checks=checks).model_dump()


# ---------------------------------------------------------------- reads (web; world, live and control for any key)
@app.get("/world")
def world(_: AnyCaller, s: Svc) -> dict:
    return s.world_view()


@app.get("/live")
def live(_: AnyCaller, s: Svc) -> dict:
    return s.live()


@app.get("/control")
def get_control(_: AnyCaller, s: Svc) -> dict:
    return s.get_control()


@app.get("/days")
def days(_: Web, s: Svc, from_: FromQ = None, to: Date | None = None) -> list[dict]:
    return s.days(_iso(from_), _iso(to))


@app.get("/days/{day}/bundle")
def bundle(day: DayParam, request: Request, _: Web, s: Svc) -> Response:
    body = json.dumps(s.bundle(s.resolve_date(day)), separators=(",", ":"), default=str).encode()
    etag = f'W/"{hashlib.sha256(body).hexdigest()[:32]}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        body = gzip.compress(body, compresslevel=6)
        headers["Content-Encoding"] = "gzip"
    return Response(content=body, media_type="application/json", headers=headers)


@app.get("/days/{day}/events")
def events(day: DayParam, _: Web, s: Svc, after_seq: Annotated[int, Query(ge=0)] = 0) -> dict:
    return s.events_page(s.resolve_date(day), after_seq)


@app.get("/approvals")
def approvals(_: Web, s: Svc,
              status: Literal["pending", "approved", "rejected", "expired"] | None = None) -> list[dict]:
    return s.list_approvals(status)


@app.get("/audit")
def audit(_: Web, s: Svc, date_: Annotated[Date | None, Query(alias="date")] = None) -> list[dict]:
    return s.audit_entries(_iso(date_))


@app.get("/audit/verify")
def audit_verify(_: Web, s: Svc) -> dict:
    return s.audit_verify()


@app.get("/invariants")
def invariants(_: Web, s: Svc, from_: FromQ = None, to: Date | None = None) -> list[dict]:
    return s.invariants(_iso(from_), _iso(to))


@app.get("/forecast")
def forecast(_: Web, s: Svc) -> dict:
    return s.forecast_report()


# ---------------------------------------------------------------- operator mutations (web key, operator role)
@app.post("/approvals/{approval_id}")
def decide(approval_id: Annotated[str, PathParam(max_length=64)], body: ApprovalDecision, caller: Operator,
           s: Svc) -> dict:
    return s.decide_approval(approval_id, body.decision, body.note[:1000], actor(caller))


@app.post("/control")
def set_control(body: ControlUpdate, caller: Operator, s: Svc) -> dict:
    return s.update_control(body.model_dump(exclude_none=True), actor(caller))


@app.post("/days/{day}/inject")
def inject(day: DayParam, spec: ScenarioSpec, caller: Operator, s: Svc) -> list[dict]:
    return s.inject(s.resolve_date(day), spec.model_dump(mode="json"), actor(caller))


@app.post("/admin/backfill")
def backfill(body: BackfillRequest, caller: Operator, s: Svc) -> dict:
    res = s.backfill(body.model_dump(mode="json"), background=True, actor=actor(caller))
    return res | {"seeding": dict(s.seeding)}


@app.post("/admin/reset")
def reset(caller: Operator, s: Svc) -> dict:
    return s.reset(actor(caller))


@app.post("/admin/import")
def import_reference(caller: Operator, s: Svc) -> dict:
    return s.import_reference(actor(caller))


@app.get("/admin/export/{day}")
def export_day(day: DayParam, _: Operator, s: Svc) -> dict:
    """Reference-day export (afn-reference-v1) used to record runs/reference/."""
    return s.export_day(s.resolve_date(day))


# ---------------------------------------------------------------- agents: day lifecycle (actor "system")
@app.post("/days")
def open_day(body: OpenDayRequest, _: Agent, s: Svc) -> dict:
    return s.open_day(body.model_dump(mode="json"))


@app.post("/days/{day}/tick")
def tick(day: DayParam, _: Agent, s: Svc) -> dict:
    return s.tick(s.resolve_date(day))


@app.post("/days/{day}/close")
def close(day: DayParam, _: Agent, s: Svc, partial: bool = False) -> dict:
    return s.close_day(s.resolve_date(day), partial)


# ---------------------------------------------------------------- agents: observe, act, record
@app.get("/days/{day}/observe/{agent}/{view}", response_model=None)
def observe(
    day: DayParam,
    agent: Annotated[str, PathParam(max_length=20)],
    view: Annotated[str, PathParam(max_length=40)],
    caller: Agent,
    s: Svc,
    horizon_ticks: Annotated[int | None, Query(ge=1, le=64)] = None,
    limit: Annotated[int | None, Query(ge=1, le=200)] = None,
) -> object:
    if agent != caller.name:
        raise ServiceError(403, "SCOPE_TOOL", "Agents can only read their own views.")
    params = {k: v for k, v in (("horizon_ticks", horizon_ticks), ("limit", limit)) if v is not None}
    return s.observe(s.resolve_date(day), agent, view, params)


@app.post("/days/{day}/tools/{tool}")
def call_tool(day: DayParam, tool: Annotated[str, PathParam(max_length=64)], body: ToolRequest, caller: Agent,
              s: Svc) -> dict:
    return s.call_tool(caller.name, s.resolve_date(day), tool, body.model_dump(mode="json"))


@app.post("/days/{day}/decisions")
def record_decision(day: DayParam, body: DecisionRecord, caller: Agent, s: Svc) -> dict:
    if body.date.isoformat() != s.resolve_date(day):
        raise ServiceError(422, "SCHEMA_INVALID", "Decision date does not match the path date.")
    return s.record_decision(caller.name, body.model_dump(mode="json"))


@app.post("/contacts")
def add_contact(body: ContactRequest, caller: Agent, s: Svc) -> dict:
    if caller.name != "support":
        raise ServiceError(403, "SCOPE_TOOL", "Only the support agent creates contacts.")
    return s.add_contact(body.outlet_id, body.message)
