// Frozen contracts. Mirror of src/shared/afn_shared/models.py (docs/DESIGN.md section 14). Lead-owned.

export const TICK_MINUTES = 15;
export const DAY_START_HOUR = 6;
export const TICKS_PER_DAY = 64;

export type AgentName = "liquidity" | "fraud" | "kyc" | "support" | "reporting";
export const AGENT_NAMES: AgentName[] = ["liquidity", "fraud", "kyc", "support", "reporting"];
export const BRIEF_LEVEL: Record<AgentName, number> = { liquidity: 3, fraud: 2, kyc: 3, support: 3, reporting: 4 };

export type Lane = "baseline" | "afn";
export type Provenance = "SIMULATED" | "MEASURED" | "ASSUMED";
export type Tier = "urban" | "periurban" | "rural";
export type OutletStatus = "active" | "watch" | "suspended";
export type OutletState = "ok" | "low" | "floatout" | "watch" | "suspended";
export type DayKind = "history" | "featured" | "live";
export type Brain = "rules" | "foundry";
export type DayStatus = "open" | "awaiting_approval" | "closed" | "interrupted";
export type Pacing = "instant" | "batch" | "paced";
export type RolloutPhase = "off" | "shadow" | "live";
export type Verdict = "executed" | "denied" | "pending_approval" | "shadow";
export type ActorKind = "agent" | "human" | "simulated-officer" | "system";
export type ApprovalMode = "simulated" | "human";
export type Severity = "info" | "warn" | "alert" | "success";
export type InjectionType =
  | "surge" | "fraud_ring" | "super_agent_outage" | "network_outage" | "onboarding_wave" | "attack";
export type ScenarioPreset =
  | "payday" | "fraud_outbreak" | "liquidity_crisis" | "network_outage" | "rapid_expansion" | "combined_crisis"
  | "normal";

export type EventType =
  | "day_opened" | "day_closed" | "tick" | "injection" | "opening_plan"
  | "floatout" | "transfer" | "van_dispatched" | "van_arrived" | "hold"
  | "fraud_alert" | "case_opened" | "case_updated" | "watch_placed" | "suspension"
  | "approval_requested" | "approval_decided" | "officer_off_shift"
  | "application_received" | "application_decided"
  | "contact_received" | "contact_closed"
  | "handoff" | "report_drafted"
  | "gateway_denied" | "kill_switch" | "autonomy_changed" | "degraded";

export function simTime(tick: number): string {
  const m = DAY_START_HOUR * 60 + tick * TICK_MINUTES;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

// ------------------------------------------------------------ World
export interface Town { town_id: string; name: string; lat: number; lon: number; tier: Tier; weight: number }
export interface SuperAgent {
  super_agent_id: string; name: string; town_id: string; lat: number; lon: number;
  efloat_reserve_usd: number; reserve_floor_usd: number;
}
export interface Van { van_id: string; super_agent_id: string; speed_kmh: number }
export interface Outlet {
  outlet_id: string; name: string; town_id: string; super_agent_id: string; lat: number; lon: number; tier: Tier;
  owner_gender: "F" | "M"; onboarded_on: string; efloat_capacity_usd: number; cash_capacity_usd: number;
  opening_efloat_usd: number; opening_cash_usd: number; connectivity: number; device_id: string; sim_id: string;
  status: OutletStatus;
}

// ------------------------------------------------------------ KPIs and days
export interface LaneKpis {
  transactions: number; transactions_value_usd: number; floatouts: number; floatout_rate: number;
  floatout_rate_peak: number; lost_fees_usd: number; fraud_loss_usd: number; onboarding_decided: number;
  onboarding_median_hours: number | null; onboarding_p90_hours: number | null; contacts_total: number;
  contacts_to_contact_centre: number; interventions: number; intervention_cost_usd: number;
}
export interface DayKpis { baseline: LaneKpis; afn: LaneKpis }
export interface DaySummary {
  date: string; day_index: number; kind: DayKind; brain: Brain; status: DayStatus; rollout: RolloutPhase;
  scenario: string; kpis: DayKpis | null; cost_usd: number; model_calls: number; degraded_share: number;
}
export interface World {
  seed: number; start_date: string; towns: Town[]; super_agents: SuperAgent[]; vans: Van[]; outlets: Outlet[];
  calendar: DaySummary[];
}

// ------------------------------------------------------------ Scenarios and day control
export interface Injection {
  type: InjectionType; area?: string | null; outlets?: string[] | null; magnitude?: number | null;
  start_tick?: number | null; duration_ticks?: number | null; params?: Record<string, unknown>;
}
export interface ScenarioSpec { name: string; description?: string; injections: Injection[] }
export interface BackfillRequest {
  days?: number; seed?: number; outlets?: number; start_date?: string | null; shadow_from_day?: number;
  live_from_day?: number;
}
export interface StartDayRequest {
  kind: "featured" | "live"; preset?: ScenarioPreset; scenario?: ScenarioSpec | null; seed?: number | null;
  models?: Partial<Record<AgentName, string>>; autonomy?: Partial<Record<AgentName, number>>;
  approval_mode?: ApprovalMode; officer_delay_min?: number; pace_seconds?: number; model_outage?: boolean;
}
export interface LiveStatus {
  date: string | null; kind: DayKind | null; status: DayStatus | null; pacing: Pacing | null; tick: number;
  sim_time: string; pace_seconds: number; paused: boolean; last_seq: number; seeding: Record<string, unknown>;
}

// ------------------------------------------------------------ Frames and events
export type FrameOutlet = [outlet_id: string, efloat_pct: number, cash_pct: number, state: OutletState];
export type FrameVan = [van_id: string, lat: number, lon: number, state: "idle" | "enroute" | "delivering"];
export interface Frame { tick: number; sim_time: string; outlets: FrameOutlet[]; vans: FrameVan[]; kpis_cum: DayKpis }
export interface Event {
  seq: number; date: string; tick: number; sim_time: string; type: EventType; lane: Lane; agent: AgentName | null;
  ref: string | null; severity: Severity; text: string; data: Record<string, unknown>;
}
export interface EventsPage { events: Event[]; last_seq: number; frame: Frame | null; live: LiveStatus }

// ------------------------------------------------------------ Decisions and tools
export interface ToolCallRecord {
  tool: string; args: Record<string, unknown>; verdict: Verdict | "read"; rule_id: string | null; message: string;
  result: Record<string, unknown>;
}
export interface Span { name: string; start_ms: number; duration_ms: number }
export interface DecisionRecord {
  decision_id: string; date: string; tick: number; sim_time: string; agent: AgentName; role: string;
  ref: string | null; model: string | null; brain: Brain; input_summary: Record<string, unknown>;
  options: Record<string, unknown>[] | null; output: Record<string, unknown>; rationale: string; citations: string[];
  tool_calls: ToolCallRecord[]; spans: Span[]; tokens_in: number; tokens_out: number; cost_usd: number;
  latency_ms: number; trace_id: string | null; degraded: boolean;
}

// ------------------------------------------------------------ Governance
export interface Approval {
  approval_id: string; date: string; tick: number; agent: AgentName; tool: string; args: Record<string, unknown>;
  ref: string | null; reason: string; evidence: string[]; policy_refs: string[];
  status: "pending" | "approved" | "rejected" | "expired"; requested_sim_time: string;
  decided_sim_time: string | null; decided_by: string | null; actor_kind: ActorKind | null; note: string;
}
export interface ApprovalDecision { decision: "approve" | "reject"; note?: string }
export interface Control {
  kill_switch: boolean; autonomy: Record<AgentName, number>; max_autonomy: Record<AgentName, number>;
  pace_seconds: number; paused: boolean; model_outage: boolean;
}
export interface ControlUpdate {
  kill_switch?: boolean; autonomy?: Partial<Record<AgentName, number>>; pace_seconds?: number; paused?: boolean;
  model_outage?: boolean;
}
export interface AuditEntry {
  seq: number; ts: string; date: string; tick: number; actor: string; actor_kind: ActorKind; action: string;
  verdict: string; rule_id: string | null; payload: Record<string, unknown>; prev_hash: string; hash: string;
}
export interface AuditVerify { ok: boolean; entries: number; first_bad_seq: number | null; ledger_ok: boolean | null }

// ------------------------------------------------------------ Agent work items
export interface Evidence { evidence_id: string; kind: string; text: string; outlets: string[] }
export interface Case {
  case_id: string; date: string; opened_tick: number; outlets: string[];
  status: "open" | "recommended" | "approved" | "rejected" | "monitor" | "closed";
  recommendation: "suspend" | "monitor" | "dismiss" | null; confidence: number | null;
  investigator_summary: string; challenger_summary: string; evidence: Evidence[]; policy_refs: string[];
  loss_usd: number; approval_id: string | null; edges: [from: string, to: string, kind: string][];
}
export interface CheckResult { status: "pass" | "fail" | "warn" | "pending"; score: number | null; detail: string }
export interface Application {
  application_id: string; date: string; received_tick: number; applicant_name: string; town_id: string;
  national_id: string; phone: string; business_permit: string | null; consent: boolean; documents: string[];
  checks: Record<string, CheckResult>;
  status: "received" | "checking" | "approved" | "escalated" | "rejected" | "info_requested";
  decided_tick: number | null; decision_hours: number | null; outlet_id: string | null;
}
export interface Message { role: "outlet" | "agent" | "system"; text: string; tick: number }
export interface Contact {
  contact_id: string; date: string; tick: number; outlet_id: string; channel: "ussd" | "chat"; intent: string;
  adversarial: boolean; messages: Message[];
  outcome: "open" | "resolved" | "ticket" | "handoff_human" | "handoff_liquidity" | "handoff_fraud" | "denied";
}
export interface Figure { figure_id: string; label: string; value: number; unit: string; source: string }
export interface ReportSection { heading: string; text: string }
export interface Report {
  report_id: string; date: string; kind: "daily_return" | "str"; status: "draft" | "blocked"; title: string;
  sections: ReportSection[]; figures: Figure[]; citations: string[]; verified_count: number; total_count: number;
  case_id: string | null;
}

// ------------------------------------------------------------ Trust evidence
export interface FairnessRow {
  dimension: "region" | "gender"; group: string;
  metric: "floatout_rate" | "kyc_approval_rate" | "suspension_rate"; value: number; ratio_to_best: number;
  flagged: boolean;
}
export interface InvariantResult { name: string; ok: boolean; violations: number; detail: string }
export interface ScorecardRow {
  kpi: string; target: string; baseline: number | null; afn: number | null; unit: string; delta_pct: number | null;
  met: boolean | null; provenance: Provenance;
}
export interface CostRow {
  agent: AgentName; model: string; calls: number; tokens_in: number; tokens_out: number; cost_usd: number;
  outcomes: number; outcome_label: string; cost_per_outcome: number | null; p50_ms: number | null;
  p95_ms: number | null;
}
export interface DayBundle {
  day: DaySummary; towns: Town[]; super_agents: SuperAgent[]; vans: Van[]; outlets: Outlet[]; frames: Frame[];
  events: Event[]; decisions: DecisionRecord[]; cases: Case[]; applications: Application[]; contacts: Contact[];
  reports: Report[]; approvals: Approval[]; audit: AuditEntry[]; fairness: FairnessRow[];
  invariants: InvariantResult[]; scorecard: ScorecardRow[]; costs: CostRow[];
  transactions_per_model_call: number | null;
}

// ------------------------------------------------------------ Live interactions, evaluation, self-test
export interface ChatRequest { outlet_id: string; message: string; session_id?: string | null }
export interface ChatResponse {
  session_id: string; reply: string; tool_calls: ToolCallRecord[]; decision_id: string | null;
}
export interface SelfTestCheck { name: string; ok: boolean; detail: string }
export interface SelfTestResult { ok: boolean; checks: SelfTestCheck[] }
export interface EvalAgentResult {
  agent: AgentName; model: string; cases: number; metrics: Record<string, number>;
  failures: Record<string, unknown>[]; p50_ms: number | null; p95_ms: number | null; cost_usd: number;
}
export interface EvalRun {
  run_at: string; models: Record<string, string>; results: EvalAgentResult[]; bakeoff: EvalAgentResult[];
}
export interface Me { name: string; role: "operator" | "viewer" }

// ------------------------------------------------------------ BFF routes (web -> core/agents)
// Every non-GET /api call must send header `X-AFN-CSRF: 1` (the BFF rejects mutations without it).
export const CSRF_HEADER = { "X-AFN-CSRF": "1" } as const;
// GET  /api/world                    -> World
// GET  /api/days?from&to             -> DaySummary[]
// GET  /api/days/{date}/bundle       -> DayBundle
// GET  /api/days/{date}/events?after_seq= -> EventsPage
// GET  /api/live                     -> LiveStatus
// GET  /api/approvals?status=        -> Approval[]
// POST /api/approvals/{id}           ApprovalDecision -> Approval            (operator)
// GET  /api/control                  -> Control
// POST /api/control                  ControlUpdate -> Control               (operator)
// GET  /api/audit?date=              -> AuditEntry[]
// GET  /api/audit/verify             -> AuditVerify
// GET  /api/invariants?from&to       -> InvariantResult[]
// POST /api/chat                     ChatRequest -> ChatResponse           (any signed-in user)
// POST /api/studio/days              StartDayRequest -> LiveStatus         (operator)
// POST /api/studio/days/current/{pause|resume|stop} -> LiveStatus          (operator)
// POST /api/studio/inject            ScenarioSpec -> Event[]               (operator)
// POST /api/studio/scenario/parse    {text} -> ScenarioSpec                (operator)
// POST /api/studio/backfill          BackfillRequest -> {started: true}    (operator)
// POST /api/studio/reset             -> {ok: true}                         (operator)
// POST /api/studio/evals             -> EvalRun                            (operator)
// GET  /api/evals/latest             -> EvalRun | null
// GET  /api/selftest                 -> SelfTestResult
// GET  /api/me                       -> Me
