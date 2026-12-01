"""What every agent shares: settings, the core client, the decision record and a small Agent Framework helper."""

import asyncio
import copy
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from afn_shared.contracts import DecisionRecord, ToolRequest, ToolResult, Usage, WorkItem
from agent_framework import Executor, WorkflowBuilder, WorkflowContext, handler
from opentelemetry import trace

log = logging.getLogger("afn.agents")
tracer = trace.get_tracer("afn.agents")

ROOT = Path(__file__).resolve().parents[min(3, len(Path(__file__).resolve().parents) - 1)]
CORE_URL = os.environ.get("AFN_CORE_URL", "http://localhost:8001")
ORCH_KEY = os.environ.get("AFN_KEY_ORCHESTRATOR", "dev-orchestrator")
MODELS = {
    "float": os.environ.get("AFN_MODEL_REASONING", "gpt-6.1-sol"),
    "fraud_investigator": os.environ.get("AFN_MODEL_REASONING", "gpt-6.1-sol"),
    "fraud_challenger": os.environ.get("AFN_MODEL_REASONING", "gpt-6.1-sol"),
    "reporting": os.environ.get("AFN_MODEL_REASONING", "gpt-6.1-sol"),
    "kyc": os.environ.get("AFN_MODEL_VOLUME", "gpt-6-luna"),
    "support": os.environ.get("AFN_MODEL_VOLUME", "gpt-6-luna"),
}
PROMPTS = Path(__file__).resolve().parent / "prompts"


def agent_key(agent: str) -> str:
    return os.environ.get(f"AFN_KEY_{agent.upper()}", f"dev-{agent}")


def prices() -> dict[str, dict[str, float]]:
    f = Path(os.environ.get("AFN_PRICES") or ROOT / "config" / "prices.json")
    try:
        return json.loads(f.read_text())["models"]
    except OSError:
        return {}


PRICES = prices()


def cost(model: str, tin: int, tout: int, cached: int = 0) -> float:
    p = PRICES.get(model) or {"input": 2.0, "cached_input": 0.2, "output": 10.0}
    return ((tin - cached) * p["input"] + cached * p.get("cached_input", p["input"]) + tout * p["output"]) / 1e6


class Core:
    def __init__(self, base: str = CORE_URL, transport: httpx.AsyncBaseTransport | None = None):
        self.http = httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(40, connect=5), transport=transport)

    async def close(self) -> None:
        await self.http.aclose()

    async def work(self, wait: float = 20) -> list[WorkItem]:
        r = await self.http.get("/work", params={"wait": wait}, headers={"X-AFN-Key": ORCH_KEY},
                                timeout=wait + 15)
        r.raise_for_status()
        return [WorkItem.model_validate(x) for x in r.json()]

    async def observe(self, work_id: str) -> dict:
        r = await self.http.get(f"/observe/{work_id}", headers={"X-AFN-Key": ORCH_KEY})
        r.raise_for_status()
        return r.json()

    async def done(self, work_id: str, decision: DecisionRecord | None, error: str | None = None) -> None:
        body = {"decision": decision.model_dump(mode="json") if decision else None, "error": error}
        r = await self.http.post(f"/work/{work_id}/done", json=body, headers={"X-AFN-Key": ORCH_KEY})
        r.raise_for_status()

    async def tool(self, agent: str, name: str, req: ToolRequest) -> ToolResult:
        r = await self.http.post(f"/tools/{name}", json=req.model_dump(), headers={"X-AFN-Key": agent_key(agent)})
        if r.status_code >= 400:
            return ToolResult(verdict="refused", rule=f"HTTP_{r.status_code}", message=r.text[:200])
        return ToolResult.model_validate(r.json())


class Decision:
    """Builds the decision record: what the agent saw, chose and did, and what it cost."""

    def __init__(self, work: WorkItem):
        self.work = work
        self.rec = DecisionRecord(id=work.id, run_id=work.run_id, lane=work.lane, agent=work.agent, work_id=work.id,
                                  kind=work.kind, ref=work.ref, tick=work.tick, clock=work.clock, brain=work.brain,
                                  headline="")
        if work.payload.get("outage_drill") and work.brain == "rules":
            self.rec.fallback_reason = "model outage drill"
        self.t0 = time.perf_counter()
        self._n = 0

    def step(self, name: str, detail: str, ok: bool = True, **extra) -> None:
        self.rec.steps.append({"step": name, "detail": detail, "ok": ok, **extra})

    def usage(self, model: str, tin: int, tout: int, cached: int, ms: int) -> None:
        self.rec.usage.append(Usage(model=model, tokens_in=tin, tokens_out=tout, cost_usd=round(cost(model, tin, tout,
                                                                                                         cached), 6),
                                    latency_ms=ms))

    def fallback(self, reason: str) -> None:
        self.rec.brain = "rules"
        self.rec.fallback_reason = reason
        self.step("fallback", f"Rules decided: {reason}", ok=False)

    def key(self, name: str) -> str:
        self._n += 1
        return f"{self.work.id}:{name}:{self._n}"

    def finish(self, headline: str, outcome: str = "") -> DecisionRecord:
        self.rec.headline = headline
        self.rec.outcome = outcome or headline
        self.rec.latency_ms = int((time.perf_counter() - self.t0) * 1000)
        span = trace.get_current_span().get_span_context()
        if span and span.trace_id:
            self.rec.trace_id = f"{span.trace_id:032x}"
        return self.rec


@dataclass
class Ctx:
    work: WorkItem
    core: Core
    dec: Decision
    llm: Any
    view: dict = field(default_factory=dict)
    models: dict | None = None

    @property
    def foundry(self) -> bool:
        return self.work.brain == "foundry" and self.llm is not None and self.llm.available

    async def act(self, name: str, args: dict) -> ToolResult:
        req = ToolRequest(run_id=self.work.run_id, lane=self.work.lane, args=args, decision_id=self.work.id,
                          idempotency_key=self.dec.key(name))
        with tracer.start_as_current_span(f"tool.{name}") as span:
            res = await self.core.tool(self.work.agent, name, req)
            span.set_attribute("afn.verdict", res.verdict)
        if res.verdict != "ok":
            self.dec.rec.actions.append({"tool": name, "args": args, "verdict": res.verdict, "rule": res.rule,
                                         "message": res.message, "checks": res.checks})
        return res


# ---------------------------------------------------------------- Agent Framework helper

StepFn = Callable[[dict], Awaitable[None]]


class _Step(Executor):
    def __init__(self, sid: str, fn: StepFn, terminal: bool):
        super().__init__(id=sid)
        self._fn, self._terminal = fn, terminal

    @handler
    async def run(self, state: dict, ctx: WorkflowContext[dict, dict]) -> None:
        state = copy.deepcopy(state)
        state.setdefault("trail", []).append(self.id)
        await self._fn(state)
        if self._terminal or state.get("next") == "end":
            await ctx.yield_output(state)
        else:
            await ctx.send_message(state)


class Flow:
    """A small state graph on Agent Framework. Each step returns by setting state['next']; edges route on it."""

    def __init__(self, name: str):
        self.name = name
        self.steps: dict[str, StepFn] = {}
        self.edges: list[tuple[str, str]] = []
        self.terminal: set[str] = set()

    def step(self, sid: str, fn: StepFn, terminal: bool = False) -> "Flow":
        self.steps[sid] = fn
        if terminal:
            self.terminal.add(sid)
        return self

    def edge(self, a: str, b: str) -> "Flow":
        self.edges.append((a, b))
        return self

    async def run(self, state: dict) -> dict:
        ex = {sid: _Step(sid, fn, sid in self.terminal) for sid, fn in self.steps.items()}
        first = next(iter(self.steps))
        b = WorkflowBuilder(start_executor=ex[first], name=self.name, max_iterations=40)
        for a, c in self.edges:
            b.add_edge(ex[a], ex[c], condition=lambda s, target=c: s.get("next") == target)
        result = await b.build().run(state)
        outs = result.get_outputs()
        return outs[-1] if outs else state


async def gather_limited(coros: list[Awaitable], limit: int = 8) -> list:
    sem = asyncio.Semaphore(limit)

    async def one(c):
        async with sem:
            return await c

    return await asyncio.gather(*(one(c) for c in coros), return_exceptions=True)
