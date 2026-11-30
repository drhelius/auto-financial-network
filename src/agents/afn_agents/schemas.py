"""Structured outputs of the prompt agents (JSON schema in the agent definition; validated with pydantic)."""

from typing import Any, Literal

from afn_shared.models import ScenarioSpec
from pydantic import BaseModel, Field


class LiquidityChoice(BaseModel):
    option_id: str = Field(description="One option_id from the options list, or 'hold'")
    rationale: str
    citations: list[str] = Field(default_factory=list)


class FraudFinding(BaseModel):
    recommendation: Literal["suspend", "monitor", "dismiss"]
    confidence: float = Field(ge=0, le=1)
    outlet_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    policy_refs: list[str] = Field(default_factory=list)
    summary: str


class Challenge(BaseModel):
    verdict: Literal["uphold", "weaken", "refute"]
    weaknesses: list[str] = Field(default_factory=list)
    decoy_explanation: str = ""
    suggested_recommendation: Literal["suspend", "monitor", "dismiss"]
    summary: str


class KycDecision(BaseModel):
    decision: Literal["approve", "escalate", "request_info"]
    missing: list[str] = Field(default_factory=list)
    rationale: str
    citations: list[str] = Field(default_factory=list)


class DraftSectionOut(BaseModel):
    heading: str
    text: str


class ReportDraft(BaseModel):
    title: str
    sections: list[DraftSectionOut] = Field(min_length=1)
    citations: list[str] = Field(default_factory=list)


OUTPUTS: dict[str, type[BaseModel] | None] = {
    "liquidity": LiquidityChoice,
    "fraud_investigator": FraudFinding,
    "fraud_challenger": Challenge,
    "kyc": KycDecision,
    "support": None,
    "reporting": ReportDraft,
    "scenario_builder": ScenarioSpec,
}


def inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema with $defs inlined (portable across function tools and response formats)."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(dict(defs[node["$ref"].split("/")[-1]]))
            return {k: resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)
