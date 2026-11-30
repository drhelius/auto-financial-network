import {
  DAY_START_HOUR, TICK_MINUTES, TICKS_PER_DAY,
  type AgentName, type Application, type Approval, type AuditEntry, type Case, type Contact, type DayBundle,
  type DayKpis, type DaySummary, type DecisionRecord, type Event as AfnEvent, type Frame, type LaneKpis, type Outlet,
  type OutletState, type Provenance, type Report,
} from "../../contracts";

export const LAST_TICK = TICKS_PER_DAY - 1;

export function tickOfSimTime(t: string | null | undefined): number | null {
  if (!t) return null;
  const [h, m] = t.split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return null;
  return Math.round((h * 60 + m - DAY_START_HOUR * 60) / TICK_MINUTES);
}

export type MapState = OutletState | "recovered";

export interface Snapshot {
  tick: number;
  simTime: string;
  frame: Frame | null;
  prevFrame: Frame | null;
  kpis: DayKpis | null;
  events: AfnEvent[];
  decisions: DecisionRecord[];
  cases: Case[];
  applications: Application[];
  contacts: Contact[];
  reports: Report[];
  approvals: Approval[];
  audit: AuditEntry[];
  outletState: Map<string, { e: number; c: number; state: MapState }>;
  stateCounts: Record<OutletState, number>;
}

export function frameAt(frames: Frame[], tick: number): Frame | null {
  let best: Frame | null = null;
  for (const f of frames) {
    if (f.tick <= tick && (!best || f.tick > best.tick)) best = f;
  }
  return best ?? (frames.length ? frames[0] : null);
}

function eventTick(events: AfnEvent[], type: string, ref: string): number | null {
  const e = events.find((x) => x.type === type && x.ref === ref);
  return e ? e.tick : null;
}

export function applicationDecidedTick(a: Application, events: AfnEvent[]): number | null {
  return a.decided_tick ?? eventTick(events, "application_decided", a.application_id);
}

export function approvalDecidedTick(a: Approval): number | null {
  return a.status === "pending" ? null : tickOfSimTime(a.decided_sim_time) ?? a.tick;
}

export function reportTick(r: Report, events: AfnEvent[]): number {
  return eventTick(events, "report_drafted", r.report_id) ?? LAST_TICK;
}

export function buildSnapshot(b: DayBundle, tick: number): Snapshot {
  const frame = frameAt(b.frames, tick);
  const prevFrame = frame ? frameAt(b.frames, frame.tick - 1) : null;
  const events = b.events.filter((e) => e.tick <= tick);

  const approvals: Approval[] = b.approvals
    .filter((a) => a.tick <= tick)
    .map((a) => {
      const dt = approvalDecidedTick(a);
      if (dt == null || dt > tick) return { ...a, status: "pending", decided_by: null, decided_sim_time: null, actor_kind: null };
      return a;
    });
  const apprById = new Map(approvals.map((a) => [a.approval_id, a]));

  const cases: Case[] = b.cases
    .filter((c) => c.opened_tick <= tick)
    .map((c) => {
      const ap = c.approval_id ? apprById.get(c.approval_id) : undefined;
      if (!c.approval_id) return c;
      if (!ap) return { ...c, status: "open", recommendation: null };
      if (ap.status === "pending") return { ...c, status: "recommended" };
      return c;
    });

  const applications: Application[] = b.applications
    .filter((a) => a.received_tick <= tick)
    .map((a) => {
      const dt = applicationDecidedTick(a, b.events);
      if (dt != null && dt <= tick) return a;
      if (dt == null && a.status !== "received" && a.status !== "checking" && tick >= LAST_TICK) return a;
      const checking = tick - a.received_tick >= 1;
      const checks = Object.fromEntries(
        Object.entries(a.checks).map(([k, v], i) => [
          k,
          checking && tick - a.received_tick >= 1 + i * 0.5 ? v : { status: "pending" as const, score: null, detail: "" },
        ]),
      );
      return { ...a, status: checking ? "checking" : "received", checks, decided_tick: null, decision_hours: null, outlet_id: null };
    });

  const outletState = new Map<string, { e: number; c: number; state: MapState }>();
  const stateCounts: Record<OutletState, number> = { ok: 0, low: 0, floatout: 0, watch: 0, suspended: 0 };
  const prevStates = new Map(prevFrame?.outlets.map((o) => [o[0], o[3]]) ?? []);
  for (const [id, e, c, s] of frame?.outlets ?? []) {
    stateCounts[s] = (stateCounts[s] ?? 0) + 1;
    const prev = prevStates.get(id);
    const recovered = s === "ok" && (prev === "low" || prev === "floatout");
    outletState.set(id, { e, c, state: recovered ? "recovered" : s });
  }

  return {
    tick,
    simTime: frame?.sim_time ?? "06:00",
    frame,
    prevFrame,
    kpis: frame?.kpis_cum ?? b.day.kpis,
    events,
    decisions: b.decisions.filter((d) => d.tick <= tick),
    cases,
    applications,
    contacts: b.contacts.filter((c) => c.tick <= tick),
    reports: b.reports.filter((r) => reportTick(r, b.events) <= tick),
    approvals,
    audit: b.audit.filter((a) => a.tick <= tick),
    outletState,
    stateCounts,
  };
}

/** Find the DecisionRecord behind an event (same agent and reference, latest at or before the event tick). */
export function decisionForEvent(ev: AfnEvent, decisions: DecisionRecord[]): DecisionRecord | null {
  if (!ev.agent) return null;
  const refs = new Set<string>();
  if (ev.ref) refs.add(ev.ref);
  for (const m of ev.text.matchAll(/\b(OUT-\d+|CASE-\d+|APP-\d+|CON-\d+|REP-\d+)\b/g)) refs.add(m[1]);
  let best: DecisionRecord | null = null;
  for (const d of decisions) {
    if (d.agent !== ev.agent || d.tick > ev.tick) continue;
    if (!(d.ref && refs.has(d.ref))) continue;
    if (!best || d.tick > best.tick) best = d;
  }
  if (!best && ev.type === "approval_requested") {
    best = decisions.find((d) => d.agent === ev.agent && d.tool_calls.some((t) => t.verdict === "pending_approval")) ?? null;
  }
  return best;
}

export function outletFromText(text: string): string | null {
  const m = text.match(/\bOUT-\d+\b/);
  return m ? m[0] : null;
}

// ------------------------------------------------------------ KPIs
export interface KpiDef {
  id: "floatout" | "fraud" | "onboarding" | "contacts";
  label: string;
  target: string;
  targetPct: number | null; // relative change target (e.g. -50)
  absTarget: number | null; // absolute target (onboarding hours)
  unit: "pct" | "usd" | "hours" | "count";
  provenance: Provenance;
  pick: (k: LaneKpis) => number | null;
  better: "lower";
  scoreKey: string;
}

export const KPI_DEFS: KpiDef[] = [
  {
    id: "floatout", label: "Float-out rate", target: "-50%", targetPct: -50, absTarget: null, unit: "pct",
    provenance: "SIMULATED", pick: (k) => k.floatout_rate, better: "lower", scoreKey: "Float-out rate",
  },
  {
    id: "fraud", label: "Fraud losses", target: "-35%", targetPct: -35, absTarget: null, unit: "usd",
    provenance: "SIMULATED", pick: (k) => k.fraud_loss_usd, better: "lower", scoreKey: "Fraud losses",
  },
  {
    id: "onboarding", label: "Onboarding time (median)", target: "≤ 48 h", targetPct: null, absTarget: 48, unit: "hours",
    provenance: "MEASURED", pick: (k) => k.onboarding_median_hours, better: "lower", scoreKey: "Onboarding time (median)",
  },
  {
    id: "contacts", label: "Contacts to contact centre", target: "-40%", targetPct: -40, absTarget: null, unit: "count",
    provenance: "MEASURED", pick: (k) => k.contacts_to_contact_centre, better: "lower", scoreKey: "Contacts to contact centre",
  },
];

export interface KpiValue {
  def: KpiDef;
  baseline: number | null;
  afn: number | null;
  deltaPct: number | null;
  met: boolean | null;
}

export function kpiValue(def: KpiDef, k: DayKpis | null): KpiValue {
  const baseline = k ? def.pick(k.baseline) : null;
  const afn = k ? def.pick(k.afn) : null;
  const deltaPct = baseline != null && afn != null && baseline !== 0 ? ((afn - baseline) / baseline) * 100 : null;
  let met: boolean | null = null;
  if (def.absTarget != null && afn != null) met = afn <= def.absTarget;
  else if (def.targetPct != null && deltaPct != null) met = deltaPct <= def.targetPct;
  return { def, baseline, afn, deltaPct, met };
}

/** Aggregate KPIs over a set of days (sums for counts and money; float-out rate = floatouts / (transactions + floatouts)). */
export function aggregateKpis(days: DaySummary[]): DayKpis | null {
  const ds = days.filter((d) => d.kpis);
  if (!ds.length) return null;
  const lane = (l: "baseline" | "afn"): LaneKpis => {
    const sum = (f: (k: LaneKpis) => number) => ds.reduce((s, d) => s + f(d.kpis![l]), 0);
    const tx = sum((k) => k.transactions);
    const fo = sum((k) => k.floatouts);
    const med = ds.map((d) => d.kpis![l].onboarding_median_hours).filter((v): v is number => v != null).sort((a, b) => a - b);
    return {
      transactions: tx,
      transactions_value_usd: sum((k) => k.transactions_value_usd),
      floatouts: fo,
      floatout_rate: tx + fo > 0 ? fo / (tx + fo) : 0,
      floatout_rate_peak: Math.max(...ds.map((d) => d.kpis![l].floatout_rate_peak)),
      lost_fees_usd: sum((k) => k.lost_fees_usd),
      fraud_loss_usd: sum((k) => k.fraud_loss_usd),
      onboarding_decided: sum((k) => k.onboarding_decided),
      onboarding_median_hours: med.length ? med[Math.floor(med.length / 2)] : null,
      onboarding_p90_hours: null,
      contacts_total: sum((k) => k.contacts_total),
      contacts_to_contact_centre: sum((k) => k.contacts_to_contact_centre),
      interventions: sum((k) => k.interventions),
      intervention_cost_usd: sum((k) => k.intervention_cost_usd),
    };
  };
  return { baseline: lane("baseline"), afn: lane("afn") };
}

/** Net simulated value: avoided lost fees and fraud losses minus extra intervention cost and model cost. */
export function netValue(days: DaySummary[]) {
  let fees = 0, fraud = 0, interventions = 0, models = 0;
  for (const d of days) {
    if (!d.kpis) continue;
    fees += d.kpis.baseline.lost_fees_usd - d.kpis.afn.lost_fees_usd;
    fraud += d.kpis.baseline.fraud_loss_usd - d.kpis.afn.fraud_loss_usd;
    interventions += d.kpis.afn.intervention_cost_usd - d.kpis.baseline.intervention_cost_usd;
    models += d.cost_usd;
  }
  return { fees, fraud, interventions, models, net: fees + fraud - interventions - models };
}

export function outletsById(outlets: Outlet[]): Map<string, Outlet> {
  return new Map(outlets.map((o) => [o.outlet_id, o]));
}

export function agentStats(snap: Snapshot, agent: AgentName) {
  const ds = snap.decisions.filter((d) => d.agent === agent);
  let executed = 0, denied = 0, pending = 0;
  for (const d of ds) for (const t of d.tool_calls) {
    if (t.verdict === "executed") executed++;
    else if (t.verdict === "denied") denied++;
    else if (t.verdict === "pending_approval") pending++;
  }
  const deniedEvents = snap.events.filter((e) => e.agent === agent && e.type === "gateway_denied").length;
  denied = Math.max(denied, deniedEvents);
  const cost = ds.reduce((s, d) => s + d.cost_usd, 0);
  const evs = snap.events.filter((e) => e.agent === agent && e.lane === "afn");
  return {
    decisions: ds.length,
    executed,
    denied,
    pending,
    cost,
    events: evs.length,
    last: evs.length ? evs[evs.length - 1] : null,
    lastDecision: ds.length ? ds[ds.length - 1] : null,
    activeNow: ds.some((d) => d.tick === snap.tick) || evs.some((e) => e.tick === snap.tick),
  };
}
