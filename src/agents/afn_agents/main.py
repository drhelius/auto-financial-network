"""agents: fixed routing of work to five agents. Each agent's mind is a prompt agent in Microsoft Foundry; its hands
are tools that only reach core's gateway. This app never touches money or the database."""

import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from opentelemetry import trace

from afn_agents import float_agent, fraud_agent, kyc_agent, reporting_agent, support_agent
from afn_agents.foundry import Foundry
from afn_agents.runtime import MODELS, Core, Ctx, Decision

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
for noisy in ("azure", "httpx", "agent_framework", "azure.monitor"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("afn.agents")
tracer = trace.get_tracer("afn.agents")

ROUTES = {"float": float_agent.handle, "fraud": fraud_agent.handle, "kyc": kyc_agent.handle,
          "support": support_agent.handle, "reporting": reporting_agent.handle}


def telemetry() -> None:
    conn = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if conn:
        try:
            from azure.monitor.opentelemetry import configure_azure_monitor

            configure_azure_monitor(connection_string=conn, logger_name="afn")
        except Exception as exc:
            log.warning("Azure Monitor not configured: %s", exc)


class Orchestrator:
    def __init__(self, core: Core, llm: Foundry, concurrency: int = 12):
        self.core, self.llm = core, llm
        self.sem = asyncio.Semaphore(concurrency)
        self.stats = {"done": 0, "failed": 0}
        self.tasks: set[asyncio.Task] = set()

    async def loop(self) -> None:
        while True:
            try:
                items = await self.core.work(wait=20)
            except Exception as exc:
                log.info("core not reachable: %s", type(exc).__name__)
                await asyncio.sleep(2)
                continue
            for item in items:
                t = asyncio.create_task(self.handle(item))
                self.tasks.add(t)
                t.add_done_callback(self.tasks.discard)

    async def handle(self, item) -> None:
        async with self.sem:
            dec = Decision(item)
            if item.brain == "foundry" and not self.llm.available:
                dec.fallback(self.llm.error or "no model configured")
            ctx = Ctx(work=item, core=self.core, dec=dec, llm=self.llm)
            with tracer.start_as_current_span(f"agent.{item.agent}") as span:
                span.set_attributes({"afn.agent": item.agent, "afn.kind": item.kind, "afn.ref": item.ref,
                                     "afn.lane": item.lane, "afn.brain": item.brain})
                try:
                    await ROUTES[item.agent](ctx, self.llm)
                    rec = dec.rec
                    span.set_attributes({"afn.headline": rec.headline[:200], "afn.cost_usd":
                                         sum(u.cost_usd for u in rec.usage), "afn.fallback": rec.brain == "rules"
                                         and item.brain == "foundry"})
                    await self.core.done(item.id, rec)
                    self.stats["done"] += 1
                except Exception as exc:
                    log.exception("work %s failed", item.id)
                    self.stats["failed"] += 1
                    with contextlib.suppress(Exception):
                        await self.core.done(item.id, None, f"{type(exc).__name__}: {str(exc)[:200]}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    telemetry()
    core = Core()
    async with Foundry() as llm:
        retry = None
        if llm.available:
            await llm.register()
            retry = asyncio.create_task(llm.keep_registered())
        orch = Orchestrator(core, llm)
        app.state.llm, app.state.orch = llm, orch
        task = asyncio.create_task(orch.loop())
        yield
        task.cancel()
        if retry:
            retry.cancel()
        await core.close()


app = FastAPI(title="AFN agents", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.get("/healthz")
def healthz() -> dict:
    llm: Foundry = app.state.llm
    return {"ok": True, "foundry": llm.available, "error": llm.error, "agents": llm.registered,
            "models": MODELS, "work": app.state.orch.stats}


@app.post("/selftest")
async def selftest() -> dict:
    return await app.state.llm.selftest()
