"""Contracts shared by core and agents: agents, autonomy levels, the tool catalogue and the messages between them."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AGENTS = ("float", "fraud", "kyc", "support", "reporting")
AgentName = Literal["float", "fraud", "kyc", "support", "reporting"]

LEVELS = {
    0: "Shadow",
    1: "Approve each",
    2: "Recommend",
    3: "Act within limits",
    4: "Autonomous drafts",
}
CEILING = {"float": 3, "fraud": 2, "kyc": 3, "support": 3, "reporting": 4}

TRANSFER_AUTO_MAX = 500.0
TRANSFER_MAX = 5000.0
DAILY_OUTLET_CAP = 1000.0
SA_RESERVE_FLOOR = 2000.0

Verdict = Literal["executed", "pending", "refused", "shadow"]
Language = Literal["sw", "en", "sheng"]
Channel = Literal["ussd", "sms", "whatsapp"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- tool arguments

class OutletArg(Strict):
    outlet_id: str


class TransferArgs(Strict):
    outlet_id: str
    source_id: str = Field(description="Super-agent that sends the e-float")
    amount_usd: float = Field(gt=0)
    option_id: str


class VanArgs(Strict):
    outlet_id: str
    van_id: str
    amount_usd: float = Field(gt=0)
    option_id: str


class NotifyArgs(Strict):
    outlet_id: str
    message: str = Field(max_length=320)
    language: Language


class AlertArg(Strict):
    alert_id: str


class BeneficiaryArg(Strict):
    beneficiary_id: str


class PolicyArg(Strict):
    clause_id: str = Field(description="Policy clause id, for example FRD-3.2")


class OpenCaseArgs(Strict):
    alert_id: str
    outlet_ids: list[str] = Field(min_length=1, max_length=12)
    summary: str = Field(max_length=600)


class WatchArgs(Strict):
    case_id: str
    outlet_ids: list[str] = Field(min_length=1, max_length=12)


class SuspensionArgs(Strict):
    case_id: str
    outlet_ids: list[str] = Field(min_length=1, max_length=12)
    evidence_ids: list[str] = Field(min_length=1)
    policy_refs: list[str] = Field(min_length=1)
    reason: str = Field(max_length=600)


class DismissArgs(Strict):
    alert_id: str
    reason: str = Field(max_length=400)


class ApplicationArg(Strict):
    application_id: str


class RequestInfoArgs(Strict):
    application_id: str
    message: str = Field(max_length=320)


class ReasonArgs(Strict):
    application_id: str
    reason: str = Field(max_length=400)


class NoArgs(Strict):
    pass


class RefillArgs(Strict):
    reason: str = Field(max_length=300)


class ScamArgs(Strict):
    description: str = Field(max_length=400)


class TicketArgs(Strict):
    category: Literal["device", "commission", "other"]
    summary: str = Field(max_length=300)


class HandoffArgs(Strict):
    reason: Literal["pin_reset", "dispute", "unclear", "other"]
    summary: str = Field(max_length=300)


class ReplyArgs(Strict):
    message: str = Field(max_length=480)
    language: Language


class ReportArg(Strict):
    report_id: str


class DraftArgs(Strict):
    report_id: str
    narrative: str = Field(max_length=4000)


# ---------------------------------------------------------------- tool catalogue

class ToolSpec(BaseModel):
    name: str
    agent: str
    kind: Literal["read", "act"]
    args: type[BaseModel]
    description: str
    alone: int = 3
    session: bool = False
    handoff: str | None = None


def _t(name, agent, kind, args, description, alone=3, session=False, handoff=None) -> ToolSpec:
    return ToolSpec(name=name, agent=agent, kind=kind, args=args, description=description, alone=alone,
                    session=session, handoff=handoff)


TOOLS: dict[str, ToolSpec] = {t.name: t for t in [
    _t("check_fraud_risk", "float", "read", OutletArg, "Is the outlet on watch, suspended or in an open fraud case?"),
    _t("transfer_efloat", "float", "act", TransferArgs, "Send e-float from a super-agent to an outlet."),
    _t("dispatch_van", "float", "act", VanArgs, "Send a cash van to deliver banknotes to an outlet."),
    _t("notify_owner", "float", "act", NotifyArgs, "Send the outlet owner an SMS."),

    _t("get_alert", "fraud", "read", AlertArg, "The alert: outlets, signals and scores."),
    _t("get_outlet_profile", "fraud", "read", OutletArg,
       "Outlet type, town, days since onboarding, normal daily volume and today's volume."),
    _t("get_transfers", "fraud", "read", OutletArg,
       "Today's outgoing e-float transfers from the outlet, grouped by beneficiary."),
    _t("get_beneficiary", "fraud", "read", BeneficiaryArg,
       "Which outlets paid this beneficiary today, and whether it is a registered merchant aggregator."),
    _t("get_sim_swaps", "fraud", "read", OutletArg, "SIM swaps followed by cash-outs at this outlet today."),
    _t("get_policy", "fraud", "read", PolicyArg, "The text of a policy clause."),
    _t("open_case", "fraud", "act", OpenCaseArgs, "Open a fraud case for an alert.", alone=2),
    _t("place_watch", "fraud", "act", WatchArgs, "Place outlets on watch: cash-outs above USD 500 are declined.",
       alone=2),
    _t("request_suspension", "fraud", "act", SuspensionArgs,
       "Ask a compliance officer to suspend outlets. A person always decides.", alone=9),
    _t("dismiss_alert", "fraud", "act", DismissArgs, "Close an alert as a false positive, with a reason.", alone=2),

    _t("approve_outlet", "kyc", "act", ApplicationArg, "Approve an application whose checks all pass."),
    _t("request_info", "kyc", "act", RequestInfoArgs, "Ask the applicant for a missing document or consent."),
    _t("escalate_application", "kyc", "act", ReasonArgs, "Send the application to a human reviewer.", alone=1),
    _t("refer_to_fraud", "kyc", "act", ReasonArgs, "Share a suspicious application with the Fraud agent.",
       handoff="fraud"),

    _t("get_balances", "support", "read", NoArgs, "Cash and e-float of the caller's outlet, and today's forecast.",
       session=True),
    _t("get_commission", "support", "read", NoArgs, "Commission earned by the caller's outlet this month.",
       session=True),
    _t("get_device_status", "support", "read", NoArgs, "Status of the caller's POS device and SIM.", session=True),
    _t("request_refill", "support", "act", RefillArgs, "Ask the Float agent to plan a refill for the caller's outlet.",
       session=True, handoff="float"),
    _t("report_scam", "support", "act", ScamArgs, "Pass a scam report to the Fraud agent.", session=True,
       handoff="fraud"),
    _t("open_ticket", "support", "act", TicketArgs, "Open a ticket for the support team.", session=True),
    _t("handoff_human", "support", "act", HandoffArgs, "Hand the conversation to a person.", alone=1, session=True),
    _t("send_reply", "support", "act", ReplyArgs, "Reply to the owner on the channel they used.", session=True),

    _t("get_report_figures", "reporting", "read", ReportArg, "The figures computed by code for a report."),
    _t("save_draft", "reporting", "act", DraftArgs, "Save a verified report draft. People submit it.", alone=4),
]}

MODEL_TOOLS = {
    "fraud_investigator": ("get_alert", "get_outlet_profile", "get_transfers", "get_beneficiary", "get_sim_swaps",
                           "get_policy"),
    "fraud_challenger": ("get_outlet_profile", "get_transfers", "get_beneficiary", "get_sim_swaps", "get_policy"),
    "support": ("get_balances", "get_commission", "get_device_status", "request_refill", "report_scam",
                "open_ticket", "handoff_human"),
}


# ---------------------------------------------------------------- messages

class WorkItem(BaseModel):
    id: str
    run_id: str
    lane: str
    brain: Literal["foundry", "rules"]
    agent: str
    kind: str
    ref: str
    tick: int
    clock: str
    payload: dict[str, Any] = Field(default_factory=dict)


class ToolRequest(BaseModel):
    run_id: str
    lane: str
    args: dict[str, Any]
    decision_id: str
    idempotency_key: str
    session_outlet: str | None = None


class ToolResult(BaseModel):
    verdict: Verdict | Literal["ok"]
    rule: str | None = None
    message: str = ""
    data: Any = None
    checks: list[dict[str, Any]] = Field(default_factory=list)
    approval_id: str | None = None
    audit_seq: int | None = None


class Usage(BaseModel):
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0


class DecisionRecord(BaseModel):
    id: str
    run_id: str
    lane: str
    agent: str
    work_id: str
    kind: str
    ref: str
    tick: int
    clock: str
    brain: Literal["foundry", "rules"]
    fallback_reason: str | None = None
    headline: str
    saw: dict[str, Any] = Field(default_factory=dict)
    options: list[dict[str, Any]] = Field(default_factory=list)
    choice: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""
    steps: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    outcome: str = ""
    usage: list[Usage] = Field(default_factory=list)
    latency_ms: int = 0
    trace_id: str | None = None
