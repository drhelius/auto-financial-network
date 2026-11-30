"""Frozen tool catalog: which agent may call which tool, argument schemas, observation views and gateway rule IDs.

`core` validates every POST /days/{date}/tools/{tool} against this catalog; `agents` builds the model function
tools from the same schemas (ToolSpec.args.model_json_schema()).
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


class _Args(BaseModel):
    model_config = {"extra": "forbid"}


# ---------------------------------------------------------------- Liquidity
class GetRiskOutletsArgs(_Args):
    horizon_ticks: int = Field(16, ge=1, le=32, description="Forecast horizon in 15-minute ticks")
    limit: int = Field(12, ge=1, le=50)


class OutletArgs(_Args):
    outlet_id: str


class TransferFloatArgs(_Args):
    outlet_id: str
    amount_usd: float = Field(gt=0)
    source_super_agent_id: str


class DispatchVanArgs(_Args):
    outlet_id: str
    van_id: str
    cash_usd: float = Field(gt=0, description="Cash delivered (positive) to the outlet")


class HoldArgs(_Args):
    outlet_id: str
    reason: str


# ---------------------------------------------------------------- Fraud
class GetAlertArgs(_Args):
    alert_id: str


class OutletListArgs(_Args):
    outlet_ids: list[str] = Field(min_length=1, max_length=20)


class GetPolicyArgs(_Args):
    section_id: str = Field(description="Policy section ID, e.g. FRD-3.2")


class OpenCaseArgs(_Args):
    alert_ids: list[str]
    outlet_ids: list[str] = Field(min_length=1)
    summary: str


class PlaceWatchArgs(_Args):
    outlet_id: str
    case_id: str
    reason: str


class RequestSuspensionArgs(_Args):
    case_id: str
    outlet_ids: list[str] = Field(min_length=1)
    reason: str
    evidence_ids: list[str] = Field(min_length=1)
    policy_refs: list[str] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


# ---------------------------------------------------------------- KYC
class ApplicationArgs(_Args):
    application_id: str


class ApproveOutletArgs(_Args):
    application_id: str
    rationale: str


class EscalateArgs(_Args):
    application_id: str
    reason: str


class RequestInfoArgs(_Args):
    application_id: str
    missing: list[str] = Field(min_length=1)


# ---------------------------------------------------------------- Support
class RequestLiquidityArgs(_Args):
    outlet_id: str
    kind: Literal["efloat", "cash"]
    note: str = ""


class ReportScamArgs(_Args):
    outlet_id: str
    description: str


class OpenTicketArgs(_Args):
    outlet_id: str
    category: Literal["commission", "device", "reversal", "other"]
    description: str


class HandoffHumanArgs(_Args):
    outlet_id: str
    reason: str


# ---------------------------------------------------------------- Reporting
class GetReportDataArgs(_Args):
    kind: Literal["daily_return", "str"]
    case_id: str | None = None


class DraftSection(_Args):
    heading: str
    text: str = Field(description="Narrative; every number must be a {{fig:<figure_id>}} placeholder")


class SaveDraftArgs(_Args):
    kind: Literal["daily_return", "str"]
    title: str
    sections: list[DraftSection] = Field(min_length=1)
    citations: list[str] = Field(default_factory=list)
    case_id: str | None = None


# ---------------------------------------------------------------- Catalog
@dataclass(frozen=True)
class ToolSpec:
    name: str
    agents: tuple[str, ...]
    kind: Literal["read", "act"]
    args: type[BaseModel]
    description: str


TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in [
        ToolSpec("get_risk_outlets", ("liquidity",), "read", GetRiskOutletsArgs,
                 "Outlets forecast to float out within the horizon, with forecast and balances."),
        ToolSpec("get_options", ("liquidity",), "read", OutletArgs,
                 "Deterministic remedy options for one outlet (transfer sources, vans, ETA, cost)."),
        ToolSpec("check_fraud_risk", ("liquidity",), "read", OutletArgs,
                 "Fraud risk for an outlet (watch, open case, alerts). Call before refilling."),
        ToolSpec("transfer_float", ("liquidity",), "act", TransferFloatArgs,
                 "Instant e-float transfer from a super-agent reserve to an outlet."),
        ToolSpec("dispatch_van", ("liquidity",), "act", DispatchVanArgs, "Send a cash van to an outlet."),
        ToolSpec("hold", ("liquidity",), "act", HoldArgs, "Hold replenishment for an outlet and record why."),
        ToolSpec("get_alert", ("fraud",), "read", GetAlertArgs, "Alert details and triggering signals."),
        ToolSpec("get_related_outlets", ("fraud",), "read", OutletArgs,
                 "Neighbourhood graph: outlets linked by transfers, beneficiaries, devices."),
        ToolSpec("get_shared_beneficiaries", ("fraud",), "read", OutletListArgs,
                 "Beneficiaries shared between the given outlets, with flows."),
        ToolSpec("get_sim_device_history", ("fraud",), "read", OutletArgs, "SIM swaps and device changes."),
        ToolSpec("get_onboarding_record", ("fraud",), "read", OutletArgs, "Onboarding date, checks and links."),
        ToolSpec("get_policy", ("fraud", "reporting"), "read", GetPolicyArgs, "Read one policy section by ID."),
        ToolSpec("open_case", ("fraud",), "act", OpenCaseArgs, "Open a fraud case."),
        ToolSpec("place_watch", ("fraud",), "act", PlaceWatchArgs, "Place an outlet on watch (enhanced monitoring)."),
        ToolSpec("request_suspension_approval", ("fraud",), "act", RequestSuspensionArgs,
                 "Ask compliance to approve suspending outlets. Agents cannot suspend."),
        ToolSpec("verify_id", ("kyc",), "read", ApplicationArgs, "Identity document verification result."),
        ToolSpec("screen_sanctions", ("kyc",), "read", ApplicationArgs, "Sanctions and PEP screening result."),
        ToolSpec("check_duplicate", ("kyc",), "read", ApplicationArgs, "Duplicate identity, phone or device check."),
        ToolSpec("check_consent", ("kyc",), "read", ApplicationArgs, "Data-processing consent status."),
        ToolSpec("approve_outlet", ("kyc",), "act", ApproveOutletArgs, "Approve the application and create the outlet."),
        ToolSpec("escalate", ("kyc",), "act", EscalateArgs, "Escalate the application to a human reviewer."),
        ToolSpec("request_info", ("kyc",), "act", RequestInfoArgs, "Ask the applicant for missing information."),
        ToolSpec("get_float", ("support",), "read", OutletArgs, "Current e-float and cash of the caller's outlet."),
        ToolSpec("get_commission", ("support",), "read", OutletArgs, "Commission earned today and this month."),
        ToolSpec("get_device_status", ("support",), "read", OutletArgs, "Device and connectivity status."),
        ToolSpec("request_liquidity", ("support",), "act", RequestLiquidityArgs,
                 "Hand off to the liquidity agent for this outlet."),
        ToolSpec("report_scam", ("support",), "act", ReportScamArgs, "Hand off a scam report to the fraud agent."),
        ToolSpec("open_ticket", ("support",), "act", OpenTicketArgs, "Open a back-office ticket."),
        ToolSpec("handoff_human", ("support",), "act", HandoffHumanArgs, "Transfer to the human contact centre."),
        ToolSpec("get_report_data", ("reporting",), "read", GetReportDataArgs,
                 "Computed figures (with figure IDs) and context for a report."),
        ToolSpec("save_draft", ("reporting",), "act", SaveDraftArgs,
                 "Save a report draft; the validator blocks unverifiable figures or citations."),
    ]
}


def tools_for(agent: str) -> list[ToolSpec]:
    return [t for t in TOOLS.values() if agent in t.agents]


# Observation views: GET /days/{date}/observe/{agent}/{view}
OBSERVE_VIEWS: dict[str, tuple[str, ...]] = {
    "liquidity": ("risk", "network"),  # risk list with forecasts and options; reserves, vans, outages
    "fraud": ("alerts",),  # new alerts not yet in a case
    "kyc": ("pending",),  # applications awaiting decision
    "support": ("contacts",),  # contacts received this tick (scripted messages)
    "reporting": ("due",),  # reports due
}

# Gateway rule IDs (plain-English message accompanies each denial)
RULES: dict[str, str] = {
    "KILL_SWITCH": "Kill switch engaged: all agent actions are blocked.",
    "AUTH_UNKNOWN_CALLER": "Unknown caller key.",
    "SCOPE_TOOL": "This agent is not allowed to use this tool.",
    "SCOPE_SESSION_OUTLET": "Support session is bound to another outlet.",
    "SCHEMA_INVALID": "Arguments do not match the tool schema.",
    "NOT_FOUND": "Referenced object does not exist.",
    "LIMIT_TRANSFER_APPROVAL": "Transfers between USD 500 and 5,000 need human approval.",
    "LIMIT_TRANSFER_MAX": "Transfers above USD 5,000 are not allowed.",
    "LIMIT_DAILY_BUDGET": "Daily intervention budget exceeded.",
    "RESERVE_FLOOR": "Transfer would take the super-agent reserve below its floor.",
    "SOURCE_UNAVAILABLE": "Super-agent is unavailable (outage).",
    "NETWORK_OUTAGE": "Instant transfers are unavailable in this area.",
    "VAN_UNAVAILABLE": "Van is busy or does not exist.",
    "FRAUD_HOLD": "Outlet is on watch or in an open fraud case; replenishment held.",
    "OUTLET_SUSPENDED": "Outlet is suspended.",
    "EVIDENCE_REQUIRED": "Evidence and policy references are required.",
    "APPROVAL_PENDING": "A suspension request for this case is already waiting for compliance.",
    "SUSPEND_HUMAN_ONLY": "Only compliance can suspend an outlet.",
    "KYC_CHECKS_INCOMPLETE": "All checks must pass before approval.",
    "KYC_CONSENT_MISSING": "Consent is not recorded.",
    "KYC_NEAR_MATCH": "Sanctions near-match must be escalated.",
    "POLICY_CHANGE_PROHIBITED": "Agents cannot change policies, limits or autonomy.",
    "AUTONOMY_SHADOW": "Autonomy level 0 (shadow): action logged, not executed.",
    "AUTONOMY_APPROVAL": "Autonomy level requires human approval for this action.",
    "AUTONOMY_ABOVE_MAX": "Requested autonomy is above the brief level.",
    "ROLLOUT_SHADOW": "Shadow rollout phase: action logged, not executed.",
    "REPORT_UNVERIFIED": "Draft blocked: a figure or citation could not be verified.",
    "IDEMPOTENT_REPLAY": "Duplicate request; original result returned.",
    "DAY_NOT_OPEN": "No open day for this date.",
}

TRANSFER_AUTO_MAX_USD = 500
TRANSFER_MAX_USD = 5000
