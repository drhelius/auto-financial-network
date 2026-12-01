"""Microsoft Foundry: the agents' prompt definitions, their registration as versioned prompt agents, and invocation
through the Responses API. Tools the model asks for are run here, through core's gateway, never inside Foundry."""

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from contextlib import AsyncExitStack
from typing import Any

from afn_shared.contracts import MODEL_TOOLS, TOOLS
from opentelemetry import trace
from pydantic import ValidationError

from afn_agents.runtime import MODELS, PROMPTS, Ctx
from afn_agents.schemas import OUTPUTS

log = logging.getLogger("afn.agents.foundry")
tracer = trace.get_tracer("afn.agents")

SPECS = tuple(MODELS)
TIMEOUT = 45.0
MAX_ROUNDS = 6


class ModelUnavailable(Exception):
    pass


class ContentBlocked(ModelUnavailable):
    pass


def agent_name(spec: str) -> str:
    return "afn-" + spec.replace("_", "-")


def instructions(spec: str) -> str:
    return (PROMPTS / f"{spec}.md").read_text(encoding="utf-8")


def _schema(model) -> dict:
    s = model.model_json_schema()
    defs = s.pop("$defs", {})

    def inline(x):
        if isinstance(x, dict):
            if "$ref" in x:
                return inline(defs[x["$ref"].split("/")[-1]])
            return {k: inline(v) for k, v in x.items() if k != "title"}
        if isinstance(x, list):
            return [inline(v) for v in x]
        return x

    return inline(s)


def function_tools(spec: str) -> list[dict]:
    out = []
    for n in MODEL_TOOLS.get(spec, ()):
        t = TOOLS[n]
        out.append({"type": "function", "name": t.name, "description": t.description,
                    "parameters": _schema(t.args), "strict": False})
    return out


def text_format(spec: str) -> dict:
    return {"type": "json_schema", "name": f"{spec}_output", "schema": _schema(OUTPUTS[spec]), "strict": False}


def definition(spec: str, model: str) -> dict:
    return {"model": model, "instructions": instructions(spec), "tools": function_tools(spec),
            "text_format": text_format(spec)}


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        raise ValueError("no JSON object in the model output")
    return json.loads(text[a:b + 1])


class Foundry:
    """Async Foundry project client plus its OpenAI-compatible Responses client. Safe when no endpoint is set."""

    def __init__(self) -> None:
        self.endpoint = os.environ.get("AZURE_AI_PROJECT_ENDPOINT", "")
        self.project: Any = None
        self.openai: Any = None
        self.error: str | None = None
        self.registered: dict[str, dict] = {}
        self.sem = asyncio.Semaphore(int(os.environ.get("AFN_MODEL_CONCURRENCY", "8")))
        self.no_schema: set[str] = set()
        self._stack = AsyncExitStack()

    @property
    def available(self) -> bool:
        return self.openai is not None

    async def __aenter__(self) -> "Foundry":
        if not self.endpoint:
            self.error = "AZURE_AI_PROJECT_ENDPOINT is not set: agents run on rules"
            return self
        try:
            from azure.ai.projects.aio import AIProjectClient
            from azure.identity.aio import DefaultAzureCredential

            cred = await self._stack.enter_async_context(DefaultAzureCredential())
            self.project = await self._stack.enter_async_context(AIProjectClient(endpoint=self.endpoint,
                                                                                 credential=cred))
            self.openai = self.project.get_openai_client()
            self._stack.push_async_callback(self.openai.close)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("Foundry unavailable: %s", self.error)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.aclose()

    async def register(self) -> dict:
        """Create or reuse one versioned prompt agent per spec; a new version only when the definition changes."""
        if self.project is None:
            return {}
        from azure.ai.projects.models import (
            FunctionTool,
            PromptAgentDefinition,
            PromptAgentDefinitionTextOptions,
            TextResponseFormatJsonSchema,
        )

        async def one(spec: str) -> None:
            name, model = agent_name(spec), MODELS[spec]
            d = definition(spec, model)
            digest = hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]
            try:
                version = None
                try:
                    cur = await self.project.agents.get(name)
                    latest = cur.versions.latest
                    if (latest.metadata or {}).get("afn_hash") == digest:
                        version = latest.version
                except Exception:
                    version = None
                if version is None:
                    fmt = d["text_format"]
                    created = await self.project.agents.create_version(
                        name, description=f"AFN {spec.replace('_', ' ')}", metadata={"afn_hash": digest},
                        definition=PromptAgentDefinition(
                            model=model, instructions=d["instructions"],
                            tools=[FunctionTool(name=t["name"], description=t["description"],
                                                parameters=t["parameters"], strict=False) for t in d["tools"]] or None,
                            text=PromptAgentDefinitionTextOptions(format=TextResponseFormatJsonSchema(
                                name=fmt["name"], schema=fmt["schema"], strict=False))))
                    version = created.version
                self.registered[spec] = {"name": name, "version": str(version), "model": model, "ok": True}
            except Exception as exc:
                log.warning("registering %s failed: %s", name, exc)
                self.registered[spec] = {"name": name, "model": model, "ok": False, "error": str(exc)[:200]}

        await asyncio.gather(*(one(s) for s in SPECS if not self.registered.get(s, {}).get("ok")))
        return self.registered

    async def keep_registered(self) -> None:
        while any(not r.get("ok") for r in self.registered.values()):
            await asyncio.sleep(60)
            await self.register()

    def _kwargs(self, spec: str, model: str) -> dict:
        reg = self.registered.get(spec)
        if reg and reg.get("ok") and reg["model"] == model:
            return {"extra_body": {"agent_reference": {"type": "agent_reference", "name": reg["name"],
                                                       "version": reg["version"]}}}
        kw: dict[str, Any] = {"model": model, "instructions": instructions(spec), "text": {"format": text_format(spec)}}
        if model in self.no_schema:
            fmt = kw.pop("text")["format"]
            kw["instructions"] += "\n\nReturn only a JSON object that matches this JSON schema:\n" + json.dumps(
                fmt["schema"])
        if tools := function_tools(spec):
            kw["tools"] = tools
        return kw

    async def _create(self, ctx: Ctx, spec: str, model: str, kwargs: dict) -> Any:
        client = self.openai.with_options(max_retries=0, timeout=TIMEOUT)
        last: Exception | None = None
        for attempt in (1, 2):
            async with self.sem:
                with tracer.start_as_current_span(f"model.{spec}") as span:
                    span.set_attributes({"gen_ai.request.model": model, "afn.attempt": attempt})
                    t0 = time.perf_counter()
                    try:
                        resp = await asyncio.wait_for(client.responses.create(**kwargs), TIMEOUT)
                        u = getattr(resp, "usage", None)
                        tin = getattr(u, "input_tokens", 0) or 0
                        tout = getattr(u, "output_tokens", 0) or 0
                        cached = getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0
                        ctx.dec.usage(model, tin, tout, cached, int((time.perf_counter() - t0) * 1000))
                        span.set_attributes({"gen_ai.usage.input_tokens": tin, "gen_ai.usage.output_tokens": tout})
                        return resp
                    except Exception as exc:
                        if getattr(exc, "code", None) == "content_filter" or "content management" in str(exc):
                            raise ContentBlocked("Prompt Shields blocked the input") from exc
                        if "text.format" in str(exc) and "text" in kwargs:
                            fmt = kwargs.pop("text")["format"]
                            kwargs["instructions"] = (kwargs.get("instructions", "") + "\n\nReturn only a JSON "
                                                      "object that matches this JSON schema:\n"
                                                      + json.dumps(fmt["schema"]))
                            self.no_schema.add(model)
                            continue
                        last = exc
                        log.warning("%s on %s failed (attempt %s): %s", spec, model, attempt, str(exc)[:200])
        raise ModelUnavailable(f"{type(last).__name__}: {str(last)[:160]}")

    async def run(self, ctx: Ctx, spec: str, prompt: str, model: str | None = None) -> dict:
        """Run one prompt agent to a structured answer, executing its tool calls through the gateway."""
        if not self.available:
            raise ModelUnavailable(self.error or "no model client")
        model = model or (ctx.models or {}).get(spec) or MODELS[spec]
        base = self._kwargs(spec, model)
        allowed = set(MODEL_TOOLS.get(spec, ()))
        pending: Any = prompt
        prev = None
        for rnd in range(MAX_ROUNDS + 1):
            kw = dict(base, input=pending)
            if prev:
                kw["previous_response_id"] = prev
            if rnd == MAX_ROUNDS:
                kw["tool_choice"] = "none"
            resp = await self._create(ctx, spec, model, kw)
            prev = resp.id
            calls = [o for o in resp.output or [] if getattr(o, "type", "") == "function_call"]
            if not calls:
                break
            outputs = []
            for call in calls:
                outputs.append({"type": "function_call_output", "call_id": call.call_id,
                                "output": await self._tool(ctx, call, allowed)})
            pending = outputs
        text = getattr(resp, "output_text", "") or ""
        try:
            return OUTPUTS[spec].model_validate(parse_json(text)).model_dump()
        except (ValueError, ValidationError) as exc:
            raise ModelUnavailable(f"unusable structured output: {str(exc)[:160]}") from exc

    async def _tool(self, ctx: Ctx, call: Any, allowed: set[str]) -> str:
        if call.name not in allowed:
            return json.dumps({"error": f"tool {call.name} is not available here"})
        try:
            args = json.loads(call.arguments or "{}")
        except ValueError:
            return json.dumps({"error": "arguments were not valid JSON"})
        res = await ctx.act(call.name, args if isinstance(args, dict) else {})
        ctx.dec.step("tool", f"{call.name}", ok=res.verdict in ("ok", "executed", "pending", "shadow"),
                     tool=call.name, args=args, verdict=res.verdict, rule=res.rule)
        body = json.dumps({"verdict": res.verdict, "rule": res.rule, "message": res.message, "data": res.data},
                          default=str)
        return body[:6000]

    async def selftest(self) -> dict:
        if not self.available:
            return {"ok": False, "error": self.error}
        client = self.openai.with_options(max_retries=0, timeout=30)

        async def ping(model: str) -> dict:
            t0 = time.perf_counter()
            try:
                r = await client.responses.create(model=model, input="Reply with the single word: ready")
                return {"model": model, "ok": True, "ms": int((time.perf_counter() - t0) * 1000),
                        "reply": (r.output_text or "")[:20]}
            except Exception as exc:
                return {"model": model, "ok": False, "error": str(exc)[:200]}

        res = await asyncio.gather(*(ping(m) for m in sorted(set(MODELS.values()))))
        return {"ok": all(r["ok"] for r in res), "models": res, "agents": self.registered}
