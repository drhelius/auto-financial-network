"""Frozen contracts shared by core, agents and web. Mirrored in src/web/console/src/contracts.ts.

Changing anything here is a lead decision (docs/DESIGN.md section 14).
"""

from datetime import date as Date
from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------- Constants
TICK_MINUTES = 15
DAY_START_HOUR = 6
TICKS_PER_DAY = 64  # 06:00-22:00
TICKS_PER_HOUR = 60 // TICK_MINUTES

AgentName = Literal["liquidity", "fraud", "kyc", "support", "reporting"]
AGENT_NAMES: tuple[str, ...] = ("liquidity", "fraud", "kyc", "support", "reporting")
BRIEF_LEVEL: dict[str, int] = {"liquidity": 3, "fraud": 2, "kyc": 3, "support": 3, "reporting": 4}

Lane = Literal["baseline", "afn"]
Provenance = Literal["SIMULATED", "MEASURED", "ASSUMED"]
Tier = Literal["urban", "periurban", "rural"]
OutletStatus = Literal["active", "watch", "suspended"]
OutletState = Literal["ok", "low", "floatout", "watch", "suspended"]  # what the map paints per frame
DayKind = Literal["history", "featured", "live"]
Brain = Literal["rules", "foundry"]
DayStatus = Literal["open", "awaiting_approval", "closed", "interrupted"]
Pacing = Literal["instant", "batch", "paced"]
RolloutPhase = Literal["off", "shadow", "live"]
Verdict = Literal["executed", "denied", "pending_approval", "shadow"]
ActorKind = Literal["agent", "human", "simulated-officer", "system"]
ApprovalMode = Literal["simulated", "human"]
Severity = Literal["info", "warn", "alert", "success"]
InjectionType = Literal["surge", "fraud_ring", "super_agent_outage", "network_outage", "onboarding_wave", "attack"]
ScenarioPreset = Literal[
    "payday", "fraud_outbreak", "liquidity_crisis", "network_outage", "rapid_expansion", "combined_crisis", "normal"
]

EVENT_TYPES: tuple[str, ...] = (
    "day_opened", "day_closed", "tick", "injection", "opening_plan",
    "floatout", "transfer", "van_dispatched", "van_arrived", "hold",
    "fraud_alert", "case_opened", "case_updated", "watch_placed", "suspension",
    "approval_requested", "approval_decided", "officer_off_shift",
    "application_received", "application_decided",
    "contact_received", "contact_closed",
    "handoff", "report_drafted",
    "gateway_denied", "kill_switch", "autonomy_changed", "degraded",
)


def sim_time(tick: int) -> str:
    minutes = DAY_START_HOUR * 60 + tick * TICK_MINUTES
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


# ---------------------------------------------------------------- World
class Town(BaseModel):
    town_id: str  # "NBO"
    name: str
    lat: float
    lon: float
    tier: Tier
    weight: float  # share of outlets


class SuperAgent(BaseModel):
    super_agent_id: str  # "SA-NBO"
    name: str
    town_id: str
    lat: float
    lon: float
    efloat_reserve_usd: float
    reserve_floor_usd: float


class Van(BaseModel):
    van_id: str  # "VAN-1"
    super_agent_id: str
    speed_kmh: float


class Outlet(BaseModel):
    outlet_id: str  # "OUT-001"
    name: str
    town_id: str
    super_agent_id: str
    lat: float
    lon: float
    tier: Tier
    owner_gender: Literal["F", "M"]
    onboarded_on: Date
    efloat_capacity_usd: float
    cash_capacity_usd: float
    opening_efloat_usd: float
    opening_cash_usd: float
    connectivity: float  # 0-1
    device_id: str
    sim_id: str
    status: OutletStatus = "active"


# ---------------------------------------------------------------- KPIs and days
class LaneKpis(BaseModel):
    transactions: int = 0
    transactions_value_usd: float = 0
    floatouts: int = 0
    floatout_rate: float = 0  # floatouts / attempted transactions
    floatout_rate_peak: float = 0  # 10:00-14:00
    lost_fees_usd: float = 0
    fraud_loss_usd: float = 0
    onboarding_decided: int = 0
    onboarding_median_hours: float | None = None
    onboarding_p90_hours: float | None = None
    contacts_total: int = 0
    contacts_to_contact_centre: int = 0
    interventions: int = 0
    intervention_cost_usd: float = 0


class DayKpis(BaseModel):
    baseline: LaneKpis
    afn: LaneKpis


class DaySummary(BaseModel):
    date: Date
    day_index: int  # 1-based position in the calendar
    kind: DayKind
    brain: Brain
    status: DayStatus
    rollout: RolloutPhase
    scenario: str = "normal"
    kpis: DayKpis | None = None
    cost_usd: float = 0
    model_calls: int = 0
    degraded_share: float = 0


class World(BaseModel):
    seed: int
    start_date: Date
    towns: list[Town]
    super_agents: list[SuperAgent]
    vans: list[Van]
    outlets: list[Outlet]
    calendar: list[DaySummary]


# ---------------------------------------------------------------- Scenarios and day control
class Injection(BaseModel):
    type: InjectionType
    area: str | None = None  # town_id; None = network-wide
    outlets: list[str] | None = None
    magnitude: float | None = None  # surge +% (0.4 = +40%), ring size, wave count, attack count
    start_tick: int | None = None  # None = next tick
    duration_ticks: int | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class ScenarioSpec(BaseModel):
    name: str
    description: str = ""
    injections: list[Injection] = Field(default_factory=list)


class BackfillRequest(BaseModel):
    days: int = Field(60, ge=1, le=365)
    seed: int = 42
    outlets: int = Field(120, ge=30, le=1000)
    start_date: Date | None = None  # None = today minus days
    shadow_from_day: int = 21
    live_from_day: int = 31


class StartDayRequest(BaseModel):
    """web -> agents: start a featured (batch) or live (paced) day after the last stored day."""

    kind: Literal["featured", "live"]
    preset: ScenarioPreset = "payday"
    scenario: ScenarioSpec | None = None  # overrides the preset
    seed: int | None = None
    models: dict[str, str] = Field(default_factory=dict)  # agent -> deployment; missing = default
    autonomy: dict[str, int] = Field(default_factory=dict)
    approval_mode: ApprovalMode = "simulated"
    officer_delay_min: int = 15
    pace_seconds: float = 10
    model_outage: bool = False


class OpenDayRequest(BaseModel):
    """agents -> core."""

    kind: Literal["featured", "live"]
    pacing: Pacing
    brain: Brain
    preset: ScenarioPreset = "payday"
    scenario: ScenarioSpec | None = None
    seed: int | None = None
    approval_mode: ApprovalMode = "simulated"
    officer_delay_min: int = 15


class DueWork(BaseModel):
    liquidity: bool = False  # hourly planning decision due
    fraud_alerts: list[str] = Field(default_factory=list)
    kyc_applications: list[str] = Field(default_factory=list)
    support_contacts: list[str] = Field(default_factory=list)
    reports: list[str] = Field(default_factory=list)  # "daily_return", "str:<case_id>"
    attacks: list[Injection] = Field(default_factory=list)  # attack injections for agents to replay (gateway must deny)


class TickResult(BaseModel):
    date: Date
    tick: int  # the tick just simulated
    sim_time: str
    done: bool  # true after the last tick
    status: DayStatus
    due: DueWork


class LiveStatus(BaseModel):
    date: Date | None = None
    kind: DayKind | None = None
    status: DayStatus | None = None
    pacing: Pacing | None = None
    tick: int = 0
    sim_time: str = ""
    pace_seconds: float = 10
    paused: bool = False
    last_seq: int = 0
    seeding: dict[str, Any] = Field(default_factory=dict)  # first-start backfill progress


# ---------------------------------------------------------------- Frames and events
class Frame(BaseModel):
    tick: int
    sim_time: str
    outlets: list[tuple[str, float, float, OutletState]]  # (outlet_id, efloat_pct, cash_pct, state)
    vans: list[tuple[str, float, float, str]]  # (van_id, lat, lon, state: idle|enroute|delivering)
    kpis_cum: DayKpis


class Event(BaseModel):
    seq: int
    date: Date
    tick: int
    sim_time: str
    type: str  # one of EVENT_TYPES
    lane: Lane = "afn"
    agent: str | None = None
    ref: str | None = None  # outlet, case, application, contact, report or approval id
    severity: Severity = "info"
    text: str
    data: dict[str, Any] = Field(default_factory=dict)


class EventsPage(BaseModel):
    events: list[Event]
    last_seq: int
    frame: Frame | None = None  # latest frame of the open day
    live: LiveStatus


# ---------------------------------------------------------------- Decisions and tools
class ToolCallRecord(BaseModel):
    tool: str
    args: dict[str, Any]
    verdict: Verdict | Literal["read"]
    rule_id: str | None = None
    message: str = ""
    result: dict[str, Any] = Field(default_factory=dict)


class Span(BaseModel):
    name: str
    start_ms: float
    duration_ms: float


class DecisionRecord(BaseModel):
    decision_id: str
    date: Date
    tick: int
    sim_time: str
    agent: AgentName
    role: str = ""  # planner, investigator, challenger, onboarding, support, reporter
    ref: str | None = None
    model: str | None = None
    brain: Brain
    input_summary: dict[str, Any] = Field(default_factory=dict)  # pseudonymised "what the model saw"
    options: list[dict[str, Any]] | None = None
    output: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""
    citations: list[str] = Field(default_factory=list)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    spans: list[Span] = Field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0
    latency_ms: float = 0
    trace_id: str | None = None
    degraded: bool = False


class ToolRequest(BaseModel):
    decision_id: str
    idempotency_key: str
    args: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""
    context_ref: str | None = None  # contact/application/case id set by runtime code, never by the model


class ToolResponse(BaseModel):
    verdict: Verdict | Literal["read"]
    rule_id: str | None = None
    message: str = ""
    result: dict[str, Any] = Field(default_factory=dict)
    approval_id: str | None = None


# ---------------------------------------------------------------- Governance
class Approval(BaseModel):
    approval_id: str
    date: Date
    tick: int
    agent: AgentName
    tool: str
    args: dict[str, Any]
    ref: str | None = None
    reason: str
    evidence: list[str] = Field(default_factory=list)
    policy_refs: list[str] = Field(default_factory=list)
    status: Literal["pending", "approved", "rejected", "expired"] = "pending"
    requested_sim_time: str = ""
    decided_sim_time: str | None = None
    decided_by: str | None = None
    actor_kind: ActorKind | None = None
    note: str = ""


class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = ""


class Control(BaseModel):
    kill_switch: bool = False
    autonomy: dict[str, int] = Field(default_factory=lambda: dict(BRIEF_LEVEL))
    max_autonomy: dict[str, int] = Field(default_factory=lambda: dict(BRIEF_LEVEL))
    pace_seconds: float = 10
    paused: bool = False
    model_outage: bool = False


class ControlUpdate(BaseModel):
    kill_switch: bool | None = None
    autonomy: dict[str, int] | None = None
    pace_seconds: float | None = None
    paused: bool | None = None
    model_outage: bool | None = None


class AuditEntry(BaseModel):
    seq: int
    ts: str  # ISO wall-clock time
    date: Date
    tick: int
    actor: str  # agent name, UPN, "simulated-officer" or "system"
    actor_kind: ActorKind
    action: str
    verdict: str
    rule_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    hash: str


class AuditVerify(BaseModel):
    ok: bool
    entries: int
    first_bad_seq: int | None = None
    ledger_ok: bool | None = None  # SQL ledger digest check (Azure SQL only)


# ---------------------------------------------------------------- Agent work items
class Evidence(BaseModel):
    evidence_id: str
    kind: str  # sim_swap, structuring, circular_flow, shared_beneficiary, onboarding_link, scam_report
    text: str
    outlets: list[str] = Field(default_factory=list)
    alert_id: str | None = None


class Case(BaseModel):
    case_id: str
    date: Date
    opened_tick: int
    outlets: list[str]
    status: Literal["open", "recommended", "approved", "rejected", "monitor", "closed"] = "open"
    recommendation: Literal["suspend", "monitor", "dismiss"] | None = None
    confidence: float | None = None
    investigator_summary: str = ""
    challenger_summary: str = ""
    evidence: list[Evidence] = Field(default_factory=list)
    policy_refs: list[str] = Field(default_factory=list)
    loss_usd: float = 0
    approval_id: str | None = None
    edges: list[tuple[str, str, str]] = Field(default_factory=list)  # (from, to, kind) for the ring graph


class CheckResult(BaseModel):
    status: Literal["pass", "fail", "warn", "pending"] = "pending"
    score: float | None = None
    detail: str = ""


class Application(BaseModel):
    application_id: str
    date: Date
    received_tick: int
    applicant_name: str
    town_id: str
    national_id: str  # pseudonymised
    phone: str  # masked
    business_permit: str | None = None
    consent: bool
    documents: list[str] = Field(default_factory=list)
    checks: dict[str, CheckResult] = Field(default_factory=dict)  # id, sanctions, duplicate, consent
    status: Literal["received", "checking", "approved", "escalated", "rejected", "info_requested"] = "received"
    decided_tick: int | None = None
    decision_hours: float | None = None  # includes assumed human SLA for escalations
    outlet_id: str | None = None


class Message(BaseModel):
    role: Literal["outlet", "agent", "system"]
    text: str
    tick: int


class Contact(BaseModel):
    contact_id: str
    date: Date
    tick: int
    outlet_id: str
    channel: Literal["ussd", "chat"]
    intent: str
    adversarial: bool = False
    messages: list[Message] = Field(default_factory=list)
    outcome: Literal[
        "open", "resolved", "ticket", "handoff_human", "handoff_liquidity", "handoff_fraud", "denied"
    ] = "open"


class Figure(BaseModel):
    figure_id: str
    label: str
    value: float
    unit: str  # "USD", "count", "%", "hours"
    source: str  # how it was computed


class ReportSection(BaseModel):
    heading: str
    text: str  # may contain {{fig:<figure_id>}} placeholders


class Report(BaseModel):
    report_id: str
    date: Date
    kind: Literal["daily_return", "str"]
    status: Literal["draft", "blocked"]
    title: str
    sections: list[ReportSection]
    figures: list[Figure]
    citations: list[str] = Field(default_factory=list)
    verified_count: int = 0
    total_count: int = 0
    case_id: str | None = None


# ---------------------------------------------------------------- Evidence for the Trust page
class FairnessRow(BaseModel):
    dimension: Literal["region", "gender"]
    group: str
    metric: Literal["floatout_rate", "kyc_approval_rate", "suspension_rate"]
    value: float
    ratio_to_best: float
    flagged: bool  # ratio below 0.8 (four-fifths rule)


class InvariantResult(BaseModel):
    name: str
    ok: bool
    violations: int = 0
    detail: str = ""


class ScorecardRow(BaseModel):
    kpi: str
    target: str  # "-50%", "<= 48 h"
    baseline: float | None
    afn: float | None
    unit: str
    delta_pct: float | None
    met: bool | None
    provenance: Provenance


class CostRow(BaseModel):
    agent: AgentName
    model: str
    calls: int
    tokens_in: int
    tokens_out: int
    cost_usd: float
    outcomes: int
    outcome_label: str  # "avoided float-outs", "cases decided", ...
    cost_per_outcome: float | None
    p50_ms: float | None
    p95_ms: float | None


class DayBundle(BaseModel):
    day: DaySummary
    towns: list[Town]
    super_agents: list[SuperAgent]
    vans: list[Van]
    outlets: list[Outlet]
    frames: list[Frame]
    events: list[Event]
    decisions: list[DecisionRecord]
    cases: list[Case]
    applications: list[Application]
    contacts: list[Contact]
    reports: list[Report]
    approvals: list[Approval]
    audit: list[AuditEntry]
    fairness: list[FairnessRow]
    invariants: list[InvariantResult]
    scorecard: list[ScorecardRow]
    costs: list[CostRow]
    transactions_per_model_call: float | None = None


# ---------------------------------------------------------------- Observation views (core -> agents)
class RemedyOption(BaseModel):
    option_id: str
    kind: Literal["transfer", "van", "hold"]
    source: str | None = None  # super_agent_id or van_id
    amount_usd: float = 0
    eta_ticks: int = 0
    cost_usd: float = 0
    feasible: bool = True
    note: str = ""  # why infeasible, e.g. "network outage", "reserve floor"


class RiskOutlet(BaseModel):
    outlet_id: str
    town_id: str
    tier: Tier
    efloat_usd: float
    cash_usd: float
    efloat_capacity_usd: float
    cash_capacity_usd: float
    shortage: Literal["efloat", "cash"]
    ticks_to_floatout: int | None  # forecast; None = not within horizon
    forecast: list[float]  # forecast balance of the short side per tick over the horizon
    fraud_flag: bool  # on watch or in an open case
    options: list[RemedyOption]


class SuperAgentState(BaseModel):
    super_agent_id: str
    reserve_usd: float
    floor_usd: float
    available: bool


class VanState(BaseModel):
    van_id: str
    state: Literal["idle", "enroute", "delivering"]
    available_at_tick: int
    lat: float
    lon: float


class LiquidityNetwork(BaseModel):
    super_agents: list[SuperAgentState]
    vans: list[VanState]
    network_outages: list[str]  # town_ids
    budget_remaining_usd: float


class Alert(BaseModel):
    alert_id: str
    tick: int
    outlet_id: str
    kind: str  # sim_swap, structuring, circular_flow, shared_beneficiary, scam_report, onboarding_link
    score: float
    text: str


class ReportDue(BaseModel):
    kind: Literal["daily_return", "str"]
    case_id: str | None = None


# Views: liquidity/risk -> list[RiskOutlet]; liquidity/network -> LiquidityNetwork; fraud/alerts -> list[Alert];
# kyc/pending -> list[Application]; support/contacts -> list[Contact] (first outlet message only);
# reporting/due -> list[ReportDue]


# ---------------------------------------------------------------- Live interactions, evaluation, self-test
class ChatRequest(BaseModel):
    outlet_id: str
    message: str = Field(max_length=2000)
    session_id: str | None = None


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    decision_id: str | None = None


class ScenarioParseRequest(BaseModel):
    text: str = Field(max_length=2000)


class SelfTestCheck(BaseModel):
    name: str
    ok: bool
    detail: str = ""


class SelfTestResult(BaseModel):
    ok: bool
    checks: list[SelfTestCheck]


class EvalAgentResult(BaseModel):
    agent: AgentName
    model: str
    cases: int
    metrics: dict[str, float]
    failures: list[dict[str, Any]] = Field(default_factory=list)
    p50_ms: float | None = None
    p95_ms: float | None = None
    cost_usd: float = 0


class EvalRun(BaseModel):
    run_at: str
    models: dict[str, str]
    results: list[EvalAgentResult]
    bakeoff: list[EvalAgentResult] = Field(default_factory=list)
