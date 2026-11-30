"""Foundry clients, tracing setup and the model self-test (shared by the app, the eval CLI and the smoke test)."""

import asyncio
import logging
import os
import time
from contextlib import AsyncExitStack
from typing import Any

from afn_agents import config

log = logging.getLogger("afn.agents.foundry")


def setup_tracing() -> dict[str, bool]:
    """Ensure a TracerProvider exists (trace_ids for DecisionRecords) and enable SDK GenAI instrumentation.

    Prompt and completion content is never recorded (enable_content_recording / sensitive data off).
    """
    status = {"provider": False, "projects": False, "agent_framework": False}
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider

        if not isinstance(trace.get_tracer_provider(), TracerProvider):
            trace.set_tracer_provider(TracerProvider())
        status["provider"] = True
    except Exception as exc:
        log.info("tracer provider not configured: %s", type(exc).__name__)
    try:
        os.environ.setdefault("AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING", "true")
        from azure.ai.projects.telemetry import AIProjectInstrumentor

        AIProjectInstrumentor().instrument(enable_content_recording=False)
        status["projects"] = True
    except Exception as exc:
        log.info("Foundry SDK instrumentation unavailable: %s", type(exc).__name__)
    try:
        from agent_framework.observability import enable_instrumentation

        enable_instrumentation(enable_sensitive_data=False)
        status["agent_framework"] = True
    except Exception as exc:
        log.info("Agent Framework instrumentation unavailable: %s", type(exc).__name__)
    return status


class Foundry:
    """Async project client + OpenAI (Responses) client; None-safe when no endpoint is configured."""

    def __init__(self) -> None:
        self._stack = AsyncExitStack()
        self.project: Any = None
        self.openai: Any = None
        self.error: str | None = None

    async def __aenter__(self) -> "Foundry":
        endpoint = config.project_endpoint()
        if not endpoint:
            self.error = "AZURE_AI_PROJECT_ENDPOINT not set"
            return self
        try:
            from azure.ai.projects.aio import AIProjectClient
            from azure.identity.aio import DefaultAzureCredential

            cred = await self._stack.enter_async_context(DefaultAzureCredential())
            self.project = await self._stack.enter_async_context(AIProjectClient(endpoint=endpoint, credential=cred))
            self.openai = self.project.get_openai_client()
            self._stack.push_async_callback(self.openai.close)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("Foundry client unavailable: %s", type(exc).__name__)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.aclose()


async def selftest_models(openai: Any, models: list[str], timeout: float = 60) -> dict[str, Any]:
    async def ping(model: str) -> dict[str, Any]:
        start = time.perf_counter()
        try:
            if openai is None:
                raise RuntimeError("no model client configured")
            resp = await asyncio.wait_for(
                openai.responses.create(model=model, input="Reply with the single word: ready"), timeout)
            return {"model": model, "ok": True, "latency_ms": round((time.perf_counter() - start) * 1000),
                    "reply": (resp.output_text or "")[:40]}
        except Exception as exc:
            return {"model": model, "ok": False, "latency_ms": round((time.perf_counter() - start) * 1000),
                    "error": f"{type(exc).__name__}: {str(exc)[:300]}"}

    results = list(await asyncio.gather(*(ping(m) for m in models)))
    return {"ok": all(r["ok"] for r in results), "models": results}
