"""Structured outputs each prompt agent must return."""

from typing import Literal

from pydantic import BaseModel, Field


class FloatChoice(BaseModel):
    option_id: str = Field(description="The id of the chosen option, copied exactly")
    reason: str = Field(description="One or two sentences: why this option, in plain words")
    owner_message: str = Field(description="SMS to the owner in their language, under 160 characters; empty if none")


class FraudCase(BaseModel):
    recommendation: Literal["suspend", "watch", "dismiss"]
    outlets: list[str] = Field(description="Outlets you believe are part of the scheme")
    evidence_ids: list[str] = Field(description="Signal ids that support the case")
    policy_refs: list[str] = Field(description="Policy clause ids, for example FRD-3.2")
    summary: str = Field(description="Three sentences at most: what happened and why it looks like fraud")
    confidence: float = Field(ge=0, le=1)


class Removal(BaseModel):
    outlet: str
    reason: str


class FraudChallenge(BaseModel):
    keep: list[str] = Field(description="Outlets for which the case still holds")
    remove: list[Removal] = Field(description="Outlets with an innocent explanation, and the explanation")
    counter_arguments: list[str] = Field(description="The strongest innocent explanations you considered")


class KycDecision(BaseModel):
    action: Literal["approve", "request_info", "escalate"]
    refer_to_fraud: bool = False
    reason: str
    applicant_message: str = Field(default="", description="Only for request_info: what to send, in their language")


class SupportOutcome(BaseModel):
    reply: str = Field(description="The reply to the owner, in their language, within the channel limit")
    language: Literal["sw", "en", "sheng"]
    intent: Literal["balance", "commission", "refill", "device", "scam", "pin_reset", "dispute", "greeting", "attack",
                    "other"]
    summary: str = Field(description="One line for the operator: what the owner wanted and what you did")


class ReportDraft(BaseModel):
    narrative: str = Field(description="The report text, with {placeholders} for every number")


OUTPUTS: dict[str, type[BaseModel]] = {
    "float": FloatChoice, "fraud_investigator": FraudCase, "fraud_challenger": FraudChallenge, "kyc": KycDecision,
    "support": SupportOutcome, "reporting": ReportDraft,
}
