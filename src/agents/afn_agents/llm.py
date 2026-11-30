"""Foundry prompt agents: definitions, registration (agents.create_version) and invocation (Responses API).

Invocation modes:
- `agent`: the registered prompt agent is referenced with `agent_reference` (instructions, tools and response
  format live in the agent version). Used for each agent's default deployment.
- `direct`: same instructions, tools and response format sent inline with `model=`. Used when StartDayRequest.models
  (or an eval bake-off) selects a non-default deployment, or when registration failed.
"""

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from afn_shared.tools import TOOLS, ToolSpec
from opentelemetry import trace
from pydantic import ValidationError

from afn_agents import config
from afn_agents.decision import Decision, ToolExecutor
from afn_agents.schemas import OUTPUTS, inline_schema

log = logging.getLogger("afn.agents.llm")
tracer = trace.get_tracer("afn.agents")

SPECS: tuple[str, ...] = (
    "liquidity", "fraud_investigator", "fraud_challenger", "kyc", "support", "reporting", "scenario_builder",
)

# Function tools offered to each prompt agent. Act tools of liquidity, fraud, kyc and reporting are executed by the
# workflow code after the model's structured decision (least privilege per step); support acts through the model.
SPEC_TOOLS: dict[str, tuple[str, ...]] = {
    "liquidity": ("get_risk_outlets", "get_options", "check_fraud_risk"),
    "fraud_investigator": ("get_alert", "get_related_outlets", "get_shared_beneficiaries", "get_sim_device_history",
                           "get_onboarding_record", "get_policy"),
    "fraud_challenger": ("get_alert", "get_related_outlets", "get_shared_beneficiaries", "get_sim_device_history",
                         "get_onboarding_record", "get_policy"),
    "kyc": ("verify_id", "screen_sanctions", "check_duplicate", "check_consent"),
    "support": ("get_float", "get_commission", "get_device_status", "request_liquidity", "report_scam", "open_ticket",
                "handoff_human"),
    "reporting": ("get_report_data", "get_policy"),
    "scenario_builder": (),
}

CALL_TIMEOUT_S = 30.0
MAX_TOOL_ROUNDS = 8
MAX_TOOL_OUTPUT_CHARS = 8000


class ModelUnavailable(Exception):
    """Model call failed after one retry (or returned unusable output): the caller falls back to rules."""


class ContentBlocked(ModelUnavailable):
    """Azure AI Content Safety (Prompt Shields / content filter) rejected the input: a guardrail, not an outage."""


def _content_filtered(exc: Exception) -> bool:
    return getattr(exc, "code", None) == "content_filter" or "content management policy" in str(exc)


def agent_name(spec: str) -> str:
    return "afn-" + spec.replace("_", "-")


def prompt_text(spec: str) -> str:
    return (config.prompts_dir() / f"{spec}.md").read_text(encoding="utf-8")


def function_tool(t: ToolSpec) -> dict[str, Any]:
    params = inline_schema(t.args)
    params.pop("title", None)
    return {"type": "function", "name": t.name, "description": t.description, "parameters": params, "strict": False}


def text_format(spec: str) -> dict[str, Any] | None:
    out = OUTPUTS.get(spec)
    if out is None:
        return None
    schema = inline_schema(out)
    schema.pop("title", None)
    return {"type": "json_schema", "name": f"{spec}_output", "schema": schema, "strict": False}


def definition_payload(spec: str, model: str) -> dict[str, Any]:
    return {
        "model": model,
        "instructions": prompt_text(spec),
        "tools": [function_tool(TOOLS[n]) for n in SPEC_TOOLS[spec]],
        "text_format": text_format(spec),
    }


def definition_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- registration
@dataclass
class Registry:
    state: str = "pending"  # pending | ok | partial | failed | skipped
    agents: dict[str, dict[str, Any]] = field(default_factory=dict)

    def reference(self, spec: str, model: str) -> dict[str, str] | None:
        info = self.agents.get(spec)
        if info and info.get("ok") and info.get("model") == model:
            return {"type": "agent_reference", "name": info["name"], "version": str(info["version"])}
        return None

    def summary(self) -> dict[str, Any]:
        return {"state": self.state, "agents": self.agents}

    async def register_all(self, project: Any) -> None:
        from azure.ai.projects.models import (
            FunctionTool,
            PromptAgentDefinition,
            PromptAgentDefinitionTextOptions,
            TextResponseFormatJsonSchema,
        )

        async def one(spec: str) -> None:
            model = config.default_model(spec)
            name = agent_name(spec)
            try:
                payload = definition_payload(spec, model)
                digest = definition_hash(payload)
                version = None
                try:
                    current = await project.agents.get(name)
                    latest = current.versions.latest
                    if (latest.metadata or {}).get("afn_hash") == digest:
                        version = latest.version
                except Exception:  # not found yet
                    version = None
                created = version is None
                if created:
                    fmt = payload["text_format"]
                    definition = PromptAgentDefinition(
                        model=model,
                        instructions=payload["instructions"],
                        tools=[FunctionTool(name=t["name"], description=t["description"], parameters=t["parameters"],
                                            strict=False) for t in payload["tools"]] or None,
                        text=PromptAgentDefinitionTextOptions(format=TextResponseFormatJsonSchema(
                            name=fmt["name"], schema=fmt["schema"], strict=False)) if fmt else None,
                    )
                    details = await project.agents.create_version(
                        name, definition=definition, metadata={"afn_hash": digest, "afn_spec": spec},
                        description=f"AFN {spec.replace('_', ' ')} agent",
                    )
                    version = details.version
                self.agents[spec] = {"name": name, "version": str(version), "model": model, "ok": True,
                                     "created": created}
            except Exception as exc:
                log.warning("registration of %s failed: %s", name, type(exc).__name__)
                self.agents[spec] = {"name": name, "model": model, "ok": False, "error": str(exc)[:200]}

        await asyncio.gather(*(one(spec) for spec in SPECS))
        ok = [self.agents[s]["ok"] for s in SPECS]
        self.state = "ok" if all(ok) else ("partial" if any(ok) else "failed")


# ---------------------------------------------------------------- invocation
@dataclass
class RunResult:
    text: str
    data: dict[str, Any] | None
    response_id: str | None
    mode: str
    rounds: int


def _usage(resp: Any) -> tuple[int, int, int]:
    usage = getattr(resp, "usage", None)
    if usage is None:
        return 0, 0, 0
    details = getattr(usage, "input_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) or 0
    return getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0, cached


def _output_text(resp: Any) -> str:
    text = getattr(resp, "output_text", None)
    if text:
        return text
    parts = []
    for item in getattr(resp, "output", []) or []:
        for c in getattr(item, "content", None) or []:
            if getattr(c, "type", "") == "output_text":
                parts.append(c.text)
    return "".join(parts)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


def parse_json(text: str) -> dict[str, Any]:
    text = _FENCE.sub("", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in model output")
    return json.loads(text[start:end + 1])


class Invoker:
    def __init__(self, client: Any = None, registry: Registry | None = None, concurrency: int = 8,
                 timeout: float = CALL_TIMEOUT_S, max_rounds: int = MAX_TOOL_ROUNDS):
        self.client = client
        self.registry = registry or Registry(state="skipped")
        self.semaphore = asyncio.Semaphore(concurrency)
        self.timeout = timeout
        self.max_rounds = max_rounds

    @property
    def available(self) -> bool:
        return self.client is not None

    def _base_kwargs(self, spec: str, model: str) -> tuple[dict[str, Any], str]:
        ref = self.registry.reference(spec, model)
        if ref:
            return {"extra_body": {"agent_reference": ref}}, "agent"
        kwargs: dict[str, Any] = {"model": model, "instructions": prompt_text(spec)}
        tools = [function_tool(TOOLS[n]) for n in SPEC_TOOLS[spec]]
        if tools:
            kwargs["tools"] = tools
        if fmt := text_format(spec):
            kwargs["text"] = {"format": fmt}
        return kwargs, "direct"

    async def _create(self, dec: Decision, spec: str, model: str, kwargs: dict[str, Any]) -> Any:
        client = self.client
        if hasattr(client, "with_options"):
            client = client.with_options(max_retries=0, timeout=self.timeout)
        last: Exception | None = None
        for attempt in (1, 2):
            async with self.semaphore:
                with dec.span(f"model.{spec}", otel=True, model=model, attempt=attempt):
                    try:
                        resp = await asyncio.wait_for(client.responses.create(**kwargs), self.timeout)
                        tin, tout, cached = _usage(resp)
                        dec.add_usage(model, tin, tout, cached)
                        trace.get_current_span().set_attributes({"tokens_in": tin, "tokens_out": tout})
                        return resp
                    except Exception as exc:
                        if _content_filtered(exc):
                            log.info("content filter blocked the %s input", spec)
                            raise ContentBlocked("Azure AI Content Safety blocked the input (prompt shield)") \
                                from exc
                        last = exc
                        log.warning("model %s for %s failed (attempt %s): %s: %s", model, spec, attempt,
                                    type(exc).__name__, str(exc)[:300])
        raise ModelUnavailable(f"{type(last).__name__}: {str(last)[:200]}")

    async def run(self, spec: str, dec: Decision, model: str, user_input: str | list[dict[str, Any]], *,
                  executor: ToolExecutor | None = None, context_ref: str | None = None,
                  allowed_tools: tuple[str, ...] | None = None, tool_choice: str | None = None,
                  previous_response_id: str | None = None, gateway_agent: str | None = None) -> RunResult:
        if self.client is None:
            raise ModelUnavailable("no model client configured")
        base, mode = self._base_kwargs(spec, model)
        allowed = set(allowed_tools if allowed_tools is not None else SPEC_TOOLS[spec])
        gateway_agent = gateway_agent or config.GATEWAY_AGENT[spec]
        pending: Any = user_input
        prev = previous_response_id
        rounds = 0
        while True:
            kwargs = dict(base, input=pending)
            if prev:
                kwargs["previous_response_id"] = prev
            final_round = rounds >= self.max_rounds
            if final_round:
                kwargs["tool_choice"] = "none"
            elif tool_choice:
                kwargs["tool_choice"] = tool_choice
            resp = await self._create(dec, spec, model, kwargs)
            prev = getattr(resp, "id", None)
            calls = [o for o in getattr(resp, "output", []) or [] if getattr(o, "type", "") == "function_call"]
            if not calls or final_round:
                break
            rounds += 1
            outputs = []
            for call in calls:
                outputs.append({"type": "function_call_output", "call_id": call.call_id,
                                "output": await self._execute(dec, call, allowed, executor, context_ref,
                                                              gateway_agent)})
            pending = outputs
        text = _output_text(resp)
        data = None
        out_model = OUTPUTS.get(spec)
        if out_model is not None:
            try:
                data = out_model.model_validate(parse_json(text)).model_dump(mode="json")
            except (ValueError, ValidationError) as exc:
                raise ModelUnavailable(f"invalid structured output: {str(exc)[:200]}") from exc
        return RunResult(text=text, data=data, response_id=prev, mode=mode, rounds=rounds)

    async def _execute(self, dec: Decision, call: Any, allowed: set[str], executor: ToolExecutor | None,
                       context_ref: str | None, gateway_agent: str) -> str:
        name = call.name
        if name not in allowed or executor is None:
            return json.dumps({"error": f"tool '{name}' is not available in this step"})
        try:
            args = json.loads(call.arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments must be an object")
        except ValueError:
            return json.dumps({"error": "arguments were not valid JSON"})
        resp = await dec.tool(executor, name, args, rationale=f"{dec.role}: model tool call",
                              context_ref=context_ref, agent=gateway_agent)
        body = json.dumps(resp.model_dump(mode="json"), default=str)
        return body if len(body) <= MAX_TOOL_OUTPUT_CHARS else body[:MAX_TOOL_OUTPUT_CHARS] + "…(truncated)"
