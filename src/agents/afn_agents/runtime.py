"""Per-decision runtime context shared by the five agents (day, brain, models, invoker, tool executor, sink)."""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date as Date
from typing import Any

from afn_shared.models import DecisionRecord, ToolRequest, ToolResponse

from afn_agents import config
from afn_agents.decision import Decision, ToolExecutor, decide_span
from afn_agents.llm import ContentBlocked, Invoker, ModelUnavailable, RunResult

log = logging.getLogger("afn.agents.runtime")

Sink = Callable[[DecisionRecord], Awaitable[None]]


async def _discard(_: DecisionRecord) -> None:
    return None


@dataclass
class Ctx:
    day: Date
    tick: int
    brain: str  # "foundry" or "rules"
    invoker: Invoker
    executor: ToolExecutor
    sink: Sink = _discard
    models: dict[str, str] = field(default_factory=dict)  # gateway agent -> deployment override
    outage: bool = False  # Control.model_outage: every decision uses rules and is marked degraded

    def model_for(self, spec: str) -> str:
        return self.models.get(config.GATEWAY_AGENT[spec]) or config.default_model(spec)

    def new_decision(self, agent: str, role: str, ref: str | None = None, spec: str | None = None) -> Decision:
        model = self.model_for(spec) if spec and self.brain == "foundry" else None
        return Decision(agent=agent, role=role, day=self.day, tick=self.tick, brain=self.brain, ref=ref, model=model)

    async def think(self, spec: str, dec: Decision, user_input: Any, **kwargs: Any) -> RunResult | None:
        """Model step with the failure policy: None means "use the rules brain" (degraded unless brain=rules)."""
        if self.brain == "rules":
            return None
        if self.outage:
            dec.mark_degraded("model outage simulated")
            return None
        try:
            executor = kwargs.pop("executor", None) or self.executor
            result = await self.invoker.run(spec, dec, self.model_for(spec), user_input, executor=executor, **kwargs)
            dec.output.setdefault("invocation", result.mode)
            return result
        except ContentBlocked as exc:
            dec.output["blocked_by"] = "azure_content_safety"
            dec.output["blocked_reason"] = str(exc)[:200]
            return None
        except ModelUnavailable as exc:
            dec.mark_degraded(str(exc))
            return None

    async def emit(self, dec: Decision) -> DecisionRecord:
        record = dec.record()
        try:
            await self.sink(record)
        except Exception as exc:
            log.warning("posting decision %s failed: %s", record.decision_id, type(exc).__name__)
        return record


class decision_scope:
    """`async with ctx_decision(dec)`: OTel agent.decide span around the decision."""

    def __init__(self, dec: Decision):
        self._cm = decide_span(dec)

    async def __aenter__(self) -> None:
        self._cm.__enter__()

    async def __aexit__(self, *exc: Any) -> None:
        self._cm.__exit__(*exc)


class RecordingExecutor:
    """Wraps an executor and keeps raw results (the DecisionRecord only keeps trimmed copies)."""

    def __init__(self, inner: ToolExecutor):
        self.inner = inner
        self.calls: list[tuple[str, dict[str, Any], ToolResponse]] = []

    async def __call__(self, agent: str, tool: str, req: ToolRequest) -> ToolResponse:
        resp = await self.inner(agent, tool, req)
        self.calls.append((tool, req.args, resp))
        return resp


def data_block(label: str, payload: Any) -> str:
    """Untrusted data enters prompts only inside a delimited block, as JSON."""
    body = payload if isinstance(payload, str) else json.dumps(payload, default=str, ensure_ascii=False)
    body = body.replace("</data>", "<\\/data>")
    return f'<data name="{label}" trust="untrusted">\n{body}\n</data>'


def dump(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, list):
        return [dump(o) for o in obj]
    return obj
