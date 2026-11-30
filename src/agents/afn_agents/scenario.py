"""Scenario Builder: natural language -> ScenarioSpec (structured output, volume model). Never applied here."""

from datetime import date as Date

from afn_shared.models import ScenarioSpec
from pydantic import ValidationError

from afn_agents import config
from afn_agents.decision import Decision
from afn_agents.llm import Invoker, ModelUnavailable
from afn_agents.runtime import data_block


class ScenarioInvalid(Exception):
    pass


async def parse_scenario(invoker: Invoker, text: str, model: str | None = None) -> tuple[ScenarioSpec, Decision]:
    model = model or config.default_model("scenario_builder")
    dec = Decision(agent="support", role="scenario-builder", day=Date.today(), tick=0, brain="foundry", model=model)
    prompt = "Translate the request below into a ScenarioSpec.\n" + data_block("scenario_request", text)
    try:
        result = await invoker.run("scenario_builder", dec, model, prompt)
    except ModelUnavailable as exc:
        if "invalid structured output" in str(exc):
            raise ScenarioInvalid(str(exc)) from exc
        raise
    dec.output["invocation"] = result.mode
    try:
        return ScenarioSpec.model_validate(result.data), dec
    except ValidationError as exc:
        raise ScenarioInvalid(str(exc)[:300]) from exc
