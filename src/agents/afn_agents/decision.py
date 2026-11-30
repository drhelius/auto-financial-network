"""Decision recording: spans, tool calls through the gateway, usage, cost and the final DecisionRecord."""

import hashlib
import json
import logging
import re
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date as Date
from typing import Any, Protocol

from afn_shared.models import DecisionRecord, Span, ToolCallRecord, ToolRequest, ToolResponse, sim_time
from afn_shared.tools import TOOLS
from opentelemetry import trace

from afn_agents import config

log = logging.getLogger("afn.agents.decision")
tracer = trace.get_tracer("afn.agents")


class ToolExecutor(Protocol):
    """Executes one tool call for an agent. Core implementation posts to the gateway; evals use a fake."""

    async def __call__(self, agent: str, tool: str, req: ToolRequest) -> ToolResponse: ...


class CoreExecutor:
    def __init__(self, core: Any, day: Date):
        self.core = core
        self.day = day

    async def __call__(self, agent: str, tool: str, req: ToolRequest) -> ToolResponse:
        return await self.core.tool(self.day, agent, tool, req)


def idempotency_key(decision_id: str, tool: str, args: dict[str, Any]) -> str:
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(f"{decision_id}|{tool}|{canonical}".encode()).hexdigest()[:32]


# ---------------------------------------------------------------- pseudonymisation for "what the model saw"
_MASK_KEYS = {"phone", "national_id", "applicant_name", "msisdn", "name"}
_PHONE = re.compile(r"\+?\d[\d\s-]{7,}\d")


def _mask(key: str, value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value
    if key == "applicant_name" or key == "name":
        return " ".join(p[0] + "." for p in value.split() if p)
    return "***" + value[-3:] if len(value) > 3 else "***"


def summarize(obj: Any, depth: int = 0, max_list: int = 8, max_str: int = 300) -> Any:
    """Trimmed, pseudonymised copy of an input for the DecisionRecord (never full payloads)."""
    if depth > 5:
        return "…"
    if isinstance(obj, dict):
        return {k: (_mask(k, v) if k in _MASK_KEYS else summarize(v, depth + 1, max_list, max_str))
                for k, v in list(obj.items())[:30]}
    if isinstance(obj, list | tuple):
        items = [summarize(v, depth + 1, max_list, max_str) for v in list(obj)[:max_list]]
        if len(obj) > max_list:
            items.append(f"… {len(obj) - max_list} more")
        return items
    if isinstance(obj, str):
        text = _PHONE.sub("***", obj)
        return text if len(text) <= max_str else text[:max_str] + "…"
    return obj


def _jsonable(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, list):
        return [_jsonable(o) for o in obj]
    return obj


@dataclass
class Decision:
    """Collects everything about one decision; `record()` builds the DecisionRecord."""

    agent: str
    role: str
    day: Date
    tick: int
    brain: str
    ref: str | None = None
    model: str | None = None
    decision_id: str = ""
    degraded: bool = False
    input_summary: dict[str, Any] = field(default_factory=dict)
    options: list[dict[str, Any]] | None = None
    output: dict[str, Any] = field(default_factory=dict)
    rationale: str = ""
    citations: list[str] = field(default_factory=list)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    spans: list[Span] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0
    model_calls: int = 0
    trace_id: str | None = None
    t0: float = field(default_factory=time.perf_counter)
    latency_ms: float | None = None

    def __post_init__(self) -> None:
        if not self.decision_id:
            self.decision_id = f"D-{self.day:%Y%m%d}-{self.tick:02d}-{self.agent[:3].upper()}-{uuid.uuid4().hex[:8]}"

    # ------------------------------------------------------------ spans
    @contextmanager
    def span(self, name: str, otel: bool = False, **attributes: Any) -> Iterator[None]:
        start = time.perf_counter()
        if otel:
            with tracer.start_as_current_span(name, attributes={k: v for k, v in attributes.items() if v is not None}):
                try:
                    yield
                finally:
                    self._add_span(name, start)
        else:
            try:
                yield
            finally:
                self._add_span(name, start)

    def _add_span(self, name: str, start: float) -> None:
        self.spans.append(Span(name=name, start_ms=round((start - self.t0) * 1000, 1),
                               duration_ms=round((time.perf_counter() - start) * 1000, 1)))

    def see(self, **inputs: Any) -> None:
        for k, v in inputs.items():
            self.input_summary[k] = summarize(_jsonable(v))

    def add_usage(self, model: str, tokens_in: int, tokens_out: int, cached: int = 0) -> None:
        self.model = self.model or model
        self.model_calls += 1
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        self.cost_usd = round(self.cost_usd + config.cost_usd(model, tokens_in, tokens_out, cached), 6)

    def mark_degraded(self, reason: str) -> None:
        self.degraded = True
        self.output.setdefault("degraded_reason", reason[:300])

    # ------------------------------------------------------------ tools
    async def tool(self, executor: ToolExecutor, tool: str, args: dict[str, Any], rationale: str = "",
                   context_ref: str | None = None, agent: str | None = None) -> ToolResponse:
        agent = agent or self.agent
        req = ToolRequest(decision_id=self.decision_id, idempotency_key=idempotency_key(self.decision_id, tool, args),
                          args=args, rationale=rationale[:500], context_ref=context_ref)
        kind = TOOLS[tool].kind if tool in TOOLS else "act"
        name = f"tool.{tool}" if kind == "read" else f"gateway.{tool}"
        with self.span(name, otel=True, agent=agent, tool=tool):
            try:
                resp = await executor(agent, tool, req)
            except Exception as exc:  # network or core failure: never assume success
                log.warning("tool %s failed: %s", tool, type(exc).__name__)
                resp = ToolResponse(verdict="denied", rule_id="CORE_UNAVAILABLE", message=type(exc).__name__)
            current = trace.get_current_span()
            current.set_attribute("verdict", resp.verdict)
            if resp.rule_id:
                current.set_attribute("rule_id", resp.rule_id)
        self.tool_calls.append(ToolCallRecord(tool=tool, args=args, verdict=resp.verdict, rule_id=resp.rule_id,
                                              message=resp.message[:300], result=summarize(resp.result)))
        return resp

    # ------------------------------------------------------------ record
    def record(self) -> DecisionRecord:
        latency = self.latency_ms if self.latency_ms is not None else (time.perf_counter() - self.t0) * 1000
        used = self.model_calls or self.degraded or "blocked_by" in self.output  # no model step: deterministic
        return DecisionRecord(
            decision_id=self.decision_id, date=self.day, tick=self.tick, sim_time=sim_time(self.tick),
            agent=self.agent, role=self.role, ref=self.ref,
            model=self.model if self.brain == "foundry" and used else None,
            brain=self.brain, input_summary=self.input_summary, options=self.options, output=self.output,
            rationale=self.rationale[:2000], citations=self.citations, tool_calls=self.tool_calls, spans=self.spans,
            tokens_in=self.tokens_in, tokens_out=self.tokens_out, cost_usd=self.cost_usd,
            latency_ms=round(latency, 1), trace_id=self.trace_id, degraded=self.degraded,
        )


@contextmanager
def decide_span(dec: Decision) -> Iterator[None]:
    """OTel `agent.decide` span around a whole decision; attributes are filled at the end."""
    with tracer.start_as_current_span("agent.decide", attributes={"agent": dec.agent, "role": dec.role}) as span:
        ctx = span.get_span_context()
        if ctx.is_valid:
            dec.trace_id = format(ctx.trace_id, "032x")
        try:
            yield
        finally:
            dec.latency_ms = (time.perf_counter() - dec.t0) * 1000
            span.set_attributes({
                "model": dec.model or "rules", "brain": dec.brain, "tokens_in": dec.tokens_in,
                "tokens_out": dec.tokens_out, "cost_usd": dec.cost_usd, "latency_ms": round(dec.latency_ms, 1),
                "degraded": dec.degraded, "decision_id": dec.decision_id,
            })
