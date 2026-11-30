"""AFN web: BFF for the Control Center and the Simulation Studio, plus static hosting.

The browser only talks to this app. It forwards the signed-in user and role to core and agents with the web key;
client-supplied X-AFN-* headers are never forwarded. Every mutating /api call needs `X-AFN-CSRF: 1`.
"""

import asyncio
import logging
import os
import zlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from afn_shared.models import (
    AGENT_NAMES,
    BRIEF_LEVEL,
    ApprovalDecision,
    BackfillRequest,
    ChatRequest,
    ControlUpdate,
    ScenarioParseRequest,
    ScenarioSpec,
    StartDayRequest,
)
from afn_shared.telemetry import setup_telemetry
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException

from afn_web.backend import (
    DEFAULT_TIMEOUT,
    LONG_TIMEOUT,
    MAX_TIMEOUT,
    BackendError,
    Service,
    backend_headers,
    base_url,
    call,
    call_json,
    client,
    map_status,
    probe,
)
from afn_web.security import RateLimiter, User, csrf_ok, current_user, easy_auth_required, require_operator
from afn_web.selftest import run_selftest

setup_telemetry("web")
log = logging.getLogger("afn.web")

STATIC = Path(os.environ.get("AFN_STATIC_DIR", Path(__file__).resolve().parent.parent / "static"))
MAX_BODY = 64 * 1024
MAX_INJECTIONS = 50
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
    "frame-ancestors 'none'"
)
chat_limiter = RateLimiter(int(os.environ.get("AFN_CHAT_RATE_PER_MIN", "20")), 60)

UserDep = Annotated[User, Depends(current_user)]
OperatorDep = Annotated[User, Depends(require_operator)]
HttpDep = Annotated[httpx.AsyncClient, Depends(client)]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    transport = getattr(app.state, "transport", None)  # tests inject an httpx.MockTransport
    app.state.http = httpx.AsyncClient(
        transport=transport,
        timeout=DEFAULT_TIMEOUT,
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
    )
    try:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor.instrument_client(app.state.http)
    except Exception:  # noqa: S110 - optional trace propagation
        pass
    try:
        yield
    finally:
        await app.state.http.aclose()


app = FastAPI(title="AFN web", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)


# ---------------------------------------------------------------- errors and middleware
def error(status: int, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": message, "status": status}, status_code=status, headers=headers)


@app.exception_handler(BackendError)
async def _backend_error(_: Request, exc: BackendError) -> JSONResponse:
    return error(exc.status, exc.message)


@app.exception_handler(StarletteHTTPException)
async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "request failed"
    return error(exc.status_code, message, getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    errs = exc.errors()
    if errs:
        first = errs[0]
        loc = ".".join(str(p) for p in first.get("loc", []) if p not in ("body", "query", "path"))
        return error(422, f"invalid request: {loc} {first.get('msg', '')}".strip()[:300])
    return error(422, "invalid request")


@app.exception_handler(Exception)
async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error")
    return error(500, "internal error")


def _secure(request: Request, response: Response) -> Response:
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Content-Security-Policy", CSP)
    if request.url.scheme == "https":
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    path = request.url.path
    if path.startswith("/api/") or path == "/healthz":
        h.setdefault("Cache-Control", "no-store")
    elif path.startswith("/assets/"):
        h.setdefault("Cache-Control", "public, max-age=31536000, immutable")
    elif h.get("content-type", "").startswith("text/html"):
        h.setdefault("Cache-Control", "no-cache")
    return response


@app.middleware("http")
async def guard(request: Request, call_next) -> Response:
    if request.url.path.startswith("/api/"):
        if not csrf_ok(request):
            return _secure(request, error(403, "missing X-AFN-CSRF header"))
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_BODY:
            return _secure(request, error(413, "request body too large"))
    return _secure(request, await call_next(request))


# ---------------------------------------------------------------- helpers
def passthrough(r: httpx.Response) -> Response:
    """Return a backend JSON body without re-serialising it."""
    return Response(content=r.content, status_code=r.status_code, media_type="application/json")


async def forward(http: httpx.AsyncClient, service: Service, method: str, path: str, user: User, **kw: Any) -> Response:
    return passthrough(await call(http, service, method, path, user, **kw))


def models_available() -> list[str]:
    return [m.strip() for m in os.environ.get("AFN_MODELS_AVAILABLE", "").split(",") if m.strip()]


def default_models() -> dict[str, str]:
    available = models_available()
    reasoning = os.environ.get("AFN_MODEL_REASONING") or (available[0] if available else "")
    volume = os.environ.get("AFN_MODEL_VOLUME") or (available[1] if len(available) > 1 else reasoning)
    return {a: (volume if a in ("kyc", "support") else reasoning) for a in AGENT_NAMES}


def check_autonomy(levels: dict[str, int] | None) -> None:
    for agent, level in (levels or {}).items():
        if agent not in BRIEF_LEVEL:
            raise HTTPException(status_code=422, detail=f"unknown agent: {agent}")
        if not 0 <= level <= BRIEF_LEVEL[agent]:
            raise HTTPException(status_code=422, detail=f"autonomy for {agent} must be L0-L{BRIEF_LEVEL[agent]}")


def check_models(models: dict[str, str]) -> None:
    available = models_available()
    for agent, model in models.items():
        if agent not in BRIEF_LEVEL:
            raise HTTPException(status_code=422, detail=f"unknown agent: {agent}")
        if available and model not in available:
            raise HTTPException(status_code=422, detail=f"model not available: {model}")


def check_pace(pace: float | None) -> None:
    if pace is not None and not 0.5 <= pace <= 300:
        raise HTTPException(status_code=422, detail="pace_seconds must be between 0.5 and 300")


def check_scenario(spec: ScenarioSpec | None) -> None:
    if spec and len(spec.injections) > MAX_INJECTIONS:
        raise HTTPException(status_code=422, detail=f"at most {MAX_INJECTIONS} injections per scenario")


DateParam = Annotated[date, PathParam(description="YYYY-MM-DD")]
ApprovalId = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_.:\-]{1,80}$")]


# ---------------------------------------------------------------- health and identity
@app.get("/healthz")
async def healthz(request: Request) -> dict:
    """Public and cheap: reachability of core and agents, no error details."""
    http = request.app.state.http
    (core_ok, core), (agents_ok, agents) = await asyncio.gather(probe(http, "core"), probe(http, "agents"))
    keep = ("status", "store", "store_ok", "seeding", "brain", "registered", "version")
    return {
        "service": "web",
        "status": "ok",
        "version": os.environ.get("AFN_VERSION", "dev"),
        "core": {"ok": core_ok, **{k: core[k] for k in keep if k in core}},
        "agents": {"ok": agents_ok, **{k: agents[k] for k in keep if k in agents}},
    }


@app.get("/api/me")
def me(user: UserDep) -> dict:
    return user.as_dict()


@app.get("/api/config")
def config(user: UserDep) -> dict:
    return {
        "models_available": models_available(),
        "default_models": default_models(),
        "brief_level": BRIEF_LEVEL,
        "easy_auth": easy_auth_required(),
        "chat_rate_per_min": chat_limiter.limit,
    }


@app.get("/api/selftest")
async def selftest(user: OperatorDep, http: HttpDep) -> dict:
    return (await run_selftest(http, user)).model_dump()


# ---------------------------------------------------------------- read routes (core, agents)
@app.get("/api/world")
async def world(user: UserDep, http: HttpDep) -> Response:
    return await forward(http, "core", "GET", "/world", user)


@app.get("/api/days")
async def days(
    user: UserDep,
    http: HttpDep,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> Response:
    return await forward(http, "core", "GET", "/days", user, params={"from": from_, "to": to})


@app.get("/api/days/{day}/bundle")
async def bundle(day: DateParam, request: Request, user: UserDep, http: HttpDep) -> Response:
    """Stream the day bundle; gzip from core passes through untouched when the browser accepts it."""
    accept_gzip = "gzip" in request.headers.get("accept-encoding", "").lower()
    headers = backend_headers(user) | {"Accept-Encoding": "gzip" if accept_gzip else "identity"}
    if etag := request.headers.get("if-none-match"):
        headers["If-None-Match"] = etag[:200]
    url = f"{base_url('core')}/days/{day.isoformat()}/bundle"
    req = http.build_request("GET", url, headers=headers, timeout=LONG_TIMEOUT)
    try:
        r = await http.send(req, stream=True)
    except httpx.TimeoutException as exc:
        raise BackendError(504, "core timed out") from exc
    except httpx.HTTPError as exc:
        raise BackendError(502, "core unreachable") from exc
    keep = {k: r.headers[k] for k in ("etag", "last-modified", "cache-control") if k in r.headers}
    if r.status_code == 304:
        await r.aclose()
        return Response(status_code=304, headers=keep)
    if r.status_code >= 400:
        await r.aread()
        await r.aclose()
        raise map_status("core", r)
    encoding = r.headers.get("content-encoding", "").lower()
    gz_body = "gzip" in r.headers.get("content-type", "").lower()  # application/gzip without Content-Encoding
    body: AsyncIterator[bytes]
    if (encoding == "gzip" or gz_body) and accept_gzip:
        keep |= {"Content-Encoding": "gzip", "Vary": "Accept-Encoding"}
        if "content-length" in r.headers:
            keep["Content-Length"] = r.headers["content-length"]
        body = r.aiter_raw()
    elif gz_body:
        body = _gunzip(r.aiter_raw())
    else:
        body = r.aiter_bytes()  # httpx decodes any Content-Encoding
    return StreamingResponse(body, media_type="application/json", headers=keep, background=BackgroundTask(r.aclose))


async def _gunzip(chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    d = zlib.decompressobj(wbits=31)
    async for chunk in chunks:
        if out := d.decompress(chunk):
            yield out
    if tail := d.flush():
        yield tail


@app.get("/api/days/{day}/events")
async def events(day: DateParam, user: UserDep, http: HttpDep, after_seq: Annotated[int, Query(ge=0)] = 0) -> Response:
    return await forward(http, "core", "GET", f"/days/{day.isoformat()}/events", user, params={"after_seq": after_seq})


@app.get("/api/live")
async def live(user: UserDep, http: HttpDep) -> Response:
    return await forward(http, "core", "GET", "/live", user)


@app.get("/api/approvals")
async def approvals(
    user: UserDep, http: HttpDep, status: Literal["pending", "approved", "rejected", "expired"] | None = None
) -> Response:
    return await forward(http, "core", "GET", "/approvals", user, params={"status": status})


@app.get("/api/control")
async def get_control(user: UserDep, http: HttpDep) -> Response:
    return await forward(http, "core", "GET", "/control", user)


@app.get("/api/audit")
async def audit(user: UserDep, http: HttpDep, date_: Annotated[date | None, Query(alias="date")] = None) -> Response:
    return await forward(http, "core", "GET", "/audit", user, params={"date": date_})


@app.get("/api/audit/verify")
async def audit_verify(user: UserDep, http: HttpDep) -> Response:
    return await forward(http, "core", "GET", "/audit/verify", user, timeout=LONG_TIMEOUT)


@app.get("/api/invariants")
async def invariants(
    user: UserDep,
    http: HttpDep,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> Response:
    return await forward(http, "core", "GET", "/invariants", user, params={"from": from_, "to": to})


@app.get("/api/evals/latest")
async def evals_latest(user: UserDep, http: HttpDep) -> Response:
    try:
        return await forward(http, "agents", "GET", "/evals/latest", user)
    except BackendError as exc:
        if exc.status == 404:
            return Response(content=b"null", media_type="application/json")
        raise


# ---------------------------------------------------------------- mutations (operator)
@app.post("/api/approvals/{approval_id}")
async def decide(approval_id: ApprovalId, body: ApprovalDecision, user: OperatorDep, http: HttpDep) -> Response:
    if len(body.note) > 1000:
        raise HTTPException(status_code=422, detail="note is limited to 1000 characters")
    return await forward(http, "core", "POST", f"/approvals/{approval_id}", user, json=body.model_dump(mode="json"))


@app.post("/api/control")
async def set_control(body: ControlUpdate, user: OperatorDep, http: HttpDep) -> Response:
    check_autonomy(body.autonomy)
    check_pace(body.pace_seconds)
    return await forward(http, "core", "POST", "/control", user, json=body.model_dump(mode="json", exclude_none=True))


@app.post("/api/studio/days")
async def start_day(body: StartDayRequest, user: OperatorDep, http: HttpDep) -> Response:
    check_autonomy(body.autonomy)
    check_models(body.models)
    check_scenario(body.scenario)
    check_pace(body.pace_seconds)
    update: dict[str, Any] = {"model_outage": body.model_outage, "paused": False}
    if body.autonomy:
        update["autonomy"] = body.autonomy
    if body.kind == "live":
        update["pace_seconds"] = body.pace_seconds
    await call(http, "core", "POST", "/control", user, json=update)
    payload = body.model_dump(mode="json", exclude_none=True)
    return await forward(http, "agents", "POST", "/days", user, json=payload, timeout=LONG_TIMEOUT)


@app.post("/api/studio/days/current/{action}")
async def day_action(action: Literal["pause", "resume", "stop"], user: OperatorDep, http: HttpDep) -> Response:
    if action == "stop":
        return await forward(http, "agents", "POST", "/days/current/stop", user, timeout=LONG_TIMEOUT)
    await call(http, "core", "POST", "/control", user, json={"paused": action == "pause"})
    try:
        return await forward(http, "agents", "POST", f"/days/current/{action}", user)
    except BackendError as exc:
        # The pause flag in core is what the pacer obeys; report the live status anyway.
        log.warning("agents %s failed (%s); returning core live status", action, exc.status)
        return await forward(http, "core", "GET", "/live", user)


@app.post("/api/studio/inject")
async def inject(spec: ScenarioSpec, user: OperatorDep, http: HttpDep) -> Response:
    check_scenario(spec)
    status = await call_json(http, "core", "GET", "/live", user)
    day = status.get("date") if isinstance(status, dict) else None
    if not day or status.get("status") not in ("open", "awaiting_approval"):
        raise HTTPException(status_code=409, detail="no open day: start a live or featured day first")
    try:
        day = date.fromisoformat(str(day)).isoformat()
    except ValueError as exc:
        raise BackendError(502, "core returned an invalid date") from exc
    return await forward(http, "core", "POST", f"/days/{day}/inject", user, json=spec.model_dump(mode="json"))


@app.post("/api/studio/scenario/parse")
async def parse_scenario(body: ScenarioParseRequest, user: OperatorDep, http: HttpDep) -> Response:
    return await forward(http, "agents", "POST", "/scenario/parse", user, json=body.model_dump(), timeout=LONG_TIMEOUT)


@app.post("/api/studio/backfill")
async def backfill(body: BackfillRequest, user: OperatorDep, http: HttpDep) -> Response:
    payload = body.model_dump(mode="json")
    return await forward(http, "core", "POST", "/admin/backfill", user, json=payload, timeout=MAX_TIMEOUT)


@app.post("/api/studio/reset")
async def reset(user: OperatorDep, http: HttpDep) -> Response:
    return await forward(http, "core", "POST", "/admin/reset", user, timeout=MAX_TIMEOUT)


@app.post("/api/studio/evals")
async def run_evals(user: OperatorDep, http: HttpDep) -> Response:
    return await forward(http, "agents", "POST", "/evals", user, timeout=MAX_TIMEOUT)


# ---------------------------------------------------------------- chat (any signed-in user)
@app.post("/api/chat")
async def chat(body: ChatRequest, user: UserDep, http: HttpDep) -> Response:
    if wait := chat_limiter.hit(user.name):
        return error(429, "too many chat messages; try again shortly", {"Retry-After": str(int(wait) + 1)})
    payload = body.model_dump(mode="json")
    return await forward(http, "agents", "POST", "/chat", user, json=payload, timeout=LONG_TIMEOUT)


# ---------------------------------------------------------------- static hosting
if (STATIC / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")


def _html(name: str) -> Response:
    page = STATIC / name
    if not page.is_file():
        return error(404, "console not built")
    return FileResponse(page)


@app.get("/studio{rest:path}", include_in_schema=False)
def studio(rest: str = "") -> Response:
    return _html("studio.html")


@app.get("/{rest:path}", include_in_schema=False)
def control_center(rest: str = "") -> Response:
    if rest == "api" or rest.startswith("api/"):
        raise HTTPException(status_code=404, detail="not found")
    root = STATIC.resolve()
    candidate = (STATIC / rest).resolve()
    if rest and candidate.is_relative_to(root) and candidate.is_file():
        return FileResponse(candidate)
    return _html("index.html")
