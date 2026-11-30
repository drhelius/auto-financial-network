"""agents service: orchestrator/pacer, five agents (Foundry prompt agents or rules brain), chat, scenario builder,
evaluations and model self-test. Every endpoint except /healthz requires the web key."""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from typing import Any

import httpx
from afn_shared.auth import Caller, require_web
from afn_shared.models import (
    ChatRequest,
    ChatResponse,
    EvalRun,
    LiveStatus,
    ScenarioParseRequest,
    ScenarioSpec,
    StartDayRequest,
)
from afn_shared.telemetry import setup_telemetry
from fastapi import Body, Depends, FastAPI, HTTPException, Request

from afn_agents import config, evals
from afn_agents.chat import ChatService, SessionMismatch
from afn_agents.coreclient import CoreClient, CoreError
from afn_agents.foundry import Foundry, selftest_models, setup_tracing
from afn_agents.llm import Invoker, ModelUnavailable, Registry
from afn_agents.orchestrator import DayConflict, NoRunningDay, Orchestrator
from afn_agents.scenario import ScenarioInvalid, parse_scenario

setup_telemetry("agents")
log = logging.getLogger("afn.agents")


class Services:
    def __init__(self, core: CoreClient, invoker: Invoker, openai: Any = None):
        self.core = core
        self.invoker = invoker
        self.openai = openai
        self.orchestrator = Orchestrator(core, invoker)
        self.chat = ChatService(core, invoker)
        self.last_eval: EvalRun | None = None
        self.eval_lock = asyncio.Lock()
        self.tracing: dict[str, bool] = {}
        self.registration_task: asyncio.Task | None = None


def _load_latest_eval() -> EvalRun | None:
    path = config.evals_dir() / "results" / "latest.json"
    try:
        return EvalRun.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


class _NoFoundry:
    project = None
    error = None
    openai = None

    async def __aenter__(self) -> "_NoFoundry":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None


def create_app(core_transport: httpx.AsyncBaseTransport | None = None, openai: Any = None,
               register: bool = True, load_latest: bool = True) -> FastAPI:
    """`core_transport` and `openai` are injection points for tests (fake core, fake Responses client)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tracing = setup_tracing()
        core = CoreClient(transport=core_transport)
        async with Foundry() if openai is None else _NoFoundry() as foundry:
            client = openai if openai is not None else foundry.openai
            registry = Registry(state="pending" if foundry.project is not None and register else "skipped")
            if foundry.error:
                registry.agents["_client"] = {"ok": False, "error": foundry.error}
            services = Services(core, Invoker(client, registry), client)
            services.tracing = tracing
            services.last_eval = _load_latest_eval() if load_latest else None
            if foundry.project is not None and register:
                services.registration_task = asyncio.create_task(_register(registry, foundry.project))
            app.state.services = services
            try:
                yield
            finally:
                for task in (services.orchestrator._task, services.registration_task):
                    if task is not None and not task.done():
                        task.cancel()
                await core.aclose()

    app = FastAPI(title="AFN agents", lifespan=lifespan)
    _routes(app)
    return app


async def _register(registry: Registry, project: Any) -> None:
    try:
        await registry.register_all(project)
        log.info("prompt agent registration: %s", registry.state)
    except Exception as exc:  # never crash the app
        registry.state = "failed"
        log.warning("prompt agent registration failed: %s", type(exc).__name__)


def svc(request: Request) -> Services:
    return request.app.state.services


def _core_http(exc: CoreError) -> HTTPException:
    status = exc.status if 400 <= exc.status < 500 else 502
    return HTTPException(status, f"core: {exc.detail[:300]}")


def _routes(app: FastAPI) -> None:
    web = [Depends(require_web)]

    @app.get("/healthz")
    async def healthz(request: Request) -> dict:
        s = svc(request)
        reg = s.invoker.registry
        return {
            "service": "agents",
            "status": "ok",
            "brain": config.brain_env(),
            "models": config.models_available(),
            "defaults": {"reasoning": config.model_reasoning(), "volume": config.model_volume()},
            "version": os.environ.get("AFN_VERSION", "dev"),
            "registration": {"state": reg.state, "agents": {
                k: {kk: v[kk] for kk in ("name", "version", "model", "ok", "error") if kk in v}
                for k, v in reg.agents.items()}},
            "day_running": s.orchestrator.running,
            "tracing": s.tracing,
        }

    # ------------------------------------------------------------ days
    @app.post("/days", dependencies=web)
    async def start_day(req: StartDayRequest, request: Request) -> LiveStatus:
        try:
            return await svc(request).orchestrator.start(req)
        except DayConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except CoreError as exc:
            raise _core_http(exc) from exc

    @app.get("/days/current", dependencies=web)
    async def current(request: Request) -> LiveStatus:
        try:
            return await svc(request).core.live()
        except CoreError as exc:
            raise _core_http(exc) from exc

    @app.post("/days/current/pause", dependencies=web)
    @app.post("/days/current/resume", dependencies=web)
    async def pause_resume(request: Request) -> LiveStatus:
        # Control.paused is set by the web BFF on core /control; the pacer reads it every tick.
        return await svc(request).orchestrator.status()

    @app.post("/days/current/stop", dependencies=web)
    async def stop(request: Request) -> LiveStatus:
        try:
            return await svc(request).orchestrator.stop()
        except NoRunningDay as exc:
            raise HTTPException(409, str(exc)) from exc
        except CoreError as exc:
            raise _core_http(exc) from exc

    @app.post("/days/current/resume-interrupted", dependencies=web)
    async def resume_interrupted(request: Request) -> LiveStatus:
        try:
            return await svc(request).orchestrator.resume_interrupted()
        except (DayConflict, NoRunningDay) as exc:
            raise HTTPException(409, str(exc)) from exc
        except CoreError as exc:
            raise _core_http(exc) from exc

    # ------------------------------------------------------------ chat and scenario builder
    @app.post("/chat", dependencies=web)
    async def chat(req: ChatRequest, request: Request) -> ChatResponse:
        s = svc(request)
        models = s.orchestrator.state.models if s.orchestrator.state else {}
        try:
            return await s.chat.turn(req, models)
        except SessionMismatch as exc:
            raise HTTPException(400, str(exc)) from exc
        except CoreError as exc:
            raise _core_http(exc) from exc

    @app.post("/scenario/parse", dependencies=web)
    async def scenario(req: ScenarioParseRequest, request: Request) -> ScenarioSpec:
        s = svc(request)
        if not s.invoker.available:
            raise HTTPException(503, "scenario builder needs a model (no Foundry project configured)")
        try:
            spec, _ = await parse_scenario(s.invoker, req.text)
            return spec
        except ScenarioInvalid as exc:
            raise HTTPException(422, f"could not build a valid scenario: {str(exc)[:200]}") from exc
        except ModelUnavailable as exc:
            raise HTTPException(503, "model unavailable") from exc

    # ------------------------------------------------------------ evaluations
    @app.post("/evals", dependencies=web)
    async def run_evals(request: Request, req: evals.EvalRequest | None = Body(None)) -> EvalRun:
        s = svc(request)
        if s.eval_lock.locked():
            raise HTTPException(409, "an evaluation run is already in progress")
        async with s.eval_lock:
            run = await evals.run_evals(s.invoker, req)
            s.last_eval = run
            evals.write_latest(run)
            return run

    @app.get("/evals/latest", dependencies=web)
    async def latest(request: Request) -> EvalRun:
        run = svc(request).last_eval
        if run is None:
            raise HTTPException(404, "no evaluation run yet")
        return run

    # ------------------------------------------------------------ self-test
    @app.post("/selftest/models")
    async def selftest(request: Request, _: Caller = Depends(require_web)) -> dict:
        """Ping every deployed model through the Foundry project with the app's managed identity."""
        return await selftest_models(svc(request).openai, config.models_available())


app = create_app()
