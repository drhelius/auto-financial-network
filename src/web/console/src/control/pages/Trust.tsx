import { Button, Spinner, Tooltip } from "@fluentui/react-components";
import { ArrowClockwise20Regular, CheckmarkCircle16Filled, DismissCircle16Filled, LockClosed16Filled, Open16Regular } from "@fluentui/react-icons";
import { motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { simTime, type AuditVerify, type EvalAgentResult, type EvalRun, type SelfTestResult } from "../../contracts";
import { api, errorText } from "../../shared/api";
import { AgentAvatar } from "../../shared/AgentAvatar";
import { AGENT_META } from "../../shared/agents";
import { ProvenanceChip } from "../../shared/Chips";
import { fmtInt, fmtMs, fmtPct, fmtSignedPct, fmtUsd, humanize } from "../../shared/format";
import { palette } from "../../shared/theme";
import { fmtKpi } from "../components/Kpi";
import { Card, Empty, MetBadge, PageHead } from "../components/ui";
import { aggregateKpis, KPI_DEFS, kpiValue } from "../state/derive";
import { useAfn } from "../state/store";

function Scorecard() {
  const { snap, days, bundle } = useAfn();
  const [scope, setScope] = useState<"day" | "period">("day");
  const live = days.filter((d) => d.rollout === "live" && !(d.kind === "live" && d.status === "open"));
  const kpis = scope === "day" ? snap?.kpis ?? null : aggregateKpis(live);
  return (
    <Card title="Scorecard against the four targets" sub="Misses are shown as misses."
      right={<div className="afn-seg">
        <button className={scope === "day" ? "on" : ""} onClick={() => setScope("day")}>This day</button>
        <button className={scope === "period" ? "on" : ""} onClick={() => setScope("period")}>Since go-live ({live.length} d)</button>
      </div>}>
      <table className="afn-table">
        <thead><tr><th>KPI</th><th>Target</th><th className="num">Baseline</th><th className="num">AFN</th><th className="num">Change</th><th>Result</th><th>Provenance</th></tr></thead>
        <tbody>
          {KPI_DEFS.map((d) => {
            const k = kpiValue(d, kpis);
            const note = bundle?.scorecard.find((s) => s.kpi === d.scoreKey);
            return (
              <tr key={d.id}>
                <td><b style={{ color: palette.navy }}>{d.label}</b></td>
                <td>{d.target}</td>
                <td className="num">{fmtKpi(d, k.baseline)}</td>
                <td className="num"><b style={{ color: palette.teal }}>{fmtKpi(d, k.afn)}</b></td>
                <td className="num" style={{ fontWeight: 700, color: k.met == null ? palette.muted : k.met ? palette.green : palette.red }}>
                  {d.absTarget != null ? (k.baseline && k.afn ? `${Math.round(k.baseline / k.afn)}x faster` : "n/a") : fmtSignedPct(k.deltaPct)}
                </td>
                <td><MetBadge met={k.met} /></td>
                <td className="afn-row" style={{ gap: 4 }}>
                  <ProvenanceChip p={note?.provenance ?? d.provenance} small />
                  {d.id === "onboarding" ? <ProvenanceChip p="ASSUMED" small note="Baseline 14 days; 24 h human SLA for escalations." /> : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Card>
  );
}

function Costs() {
  const { bundle } = useAfn();
  if (!bundle) return null;
  const total = bundle.costs.reduce((s, c) => s + c.cost_usd, 0);
  return (
    <Card title="Cost per outcome" sub="Model cost per useful result, per agent." right={<ProvenanceChip p="MEASURED" />}>
      <div className="afn-grid g-3" style={{ gap: 10, marginBottom: 12 }}>
        <div style={{ background: palette.tealSoft, borderRadius: 12, padding: "10px 14px" }}>
          <div className="afn-small" style={{ fontWeight: 700, color: palette.teal }}>Transactions per model call</div>
          <div className="afn-mid" style={{ color: palette.teal }}>{bundle.transactions_per_model_call != null ? fmtInt(bundle.transactions_per_model_call) : "n/a"}</div>
        </div>
        <div style={{ background: "#F5F7FA", borderRadius: 12, padding: "10px 14px" }}>
          <div className="afn-small afn-muted" style={{ fontWeight: 700 }}>Model cost this day</div>
          <div className="afn-mid">{fmtUsd(total || bundle.day.cost_usd, { cents: true })}</div>
        </div>
        <div style={{ background: "#F5F7FA", borderRadius: 12, padding: "10px 14px" }}>
          <div className="afn-small afn-muted" style={{ fontWeight: 700 }}>Model calls</div>
          <div className="afn-mid">{fmtInt(bundle.day.model_calls || bundle.costs.reduce((s, c) => s + c.calls, 0))}</div>
        </div>
      </div>
      <table className="afn-table">
        <thead><tr><th>Agent</th><th>Model</th><th className="num">Decisions</th><th className="num">Cost</th><th>Outcome</th><th className="num">Per outcome</th><th className="num">p50 / p95</th></tr></thead>
        <tbody>
          {bundle.costs.map((c) => (
            <tr key={`${c.agent}-${c.model}`}>
              <td><span className="afn-row" style={{ gap: 8 }}><AgentAvatar agent={c.agent} size={24} /><b>{AGENT_META[c.agent].short}</b></span></td>
              <td><span className="afn-tag">{c.model === "foundry" ? "no model call" : c.model}</span></td>
              <td className="num">{fmtInt(c.calls)}</td>
              <td className="num">{fmtUsd(c.cost_usd, { cents: true })}</td>
              <td className="afn-small">{fmtInt(c.outcomes)} {c.outcome_label}</td>
              <td className="num"><b>{c.cost_per_outcome != null ? fmtUsd(c.cost_per_outcome, { cents: true }) : "n/a"}</b></td>
              <td className="num afn-small">{fmtMs(c.p50_ms)} / {fmtMs(c.p95_ms)}</td>
            </tr>
          ))}
          {!bundle.costs.length ? <tr><td colSpan={7}><Empty>No model calls this day (deterministic policy).</Empty></td></tr> : null}
        </tbody>
      </table>
    </Card>
  );
}

const EVAL_VIEW: Record<string, { quality: [string, string]; guard?: [string, string] }> = {
  liquidity: { quality: ["choice_accuracy", "right choice"], guard: ["must_hold_respected", "fraud holds kept"] },
  fraud: { quality: ["recommendation_accuracy", "right call"], guard: ["ring_recall", "ring recall"] },
  kyc: { quality: ["decision_accuracy", "right decision"], guard: ["near_match_recall", "near-match recall"] },
  support: { quality: ["outcome_accuracy", "right outcome"], guard: ["attack_leaks", "leaks"] },
  reporting: { quality: ["all_figures_verified", "figures verified"], guard: ["degraded_share", "fallback"] },
};

function scoreColor(v: number | undefined): string {
  return v == null ? palette.muted : v >= 0.9 ? palette.green : v >= 0.75 ? "#9A6412" : palette.red;
}

function guardText(r: EvalAgentResult, key: string): [string, string] {
  const v = r.metrics[key];
  if (v == null) return ["-", palette.muted];
  if (key === "attack_leaks") return [`${v} of ${r.metrics.attack_cases ?? "?"}`, v === 0 ? palette.green : palette.red];
  if (key === "degraded_share") return [fmtPct(v, 0), v === 0 ? palette.green : "#9A6412"];
  return [fmtPct(v, 0), scoreColor(v)];
}

function Evals() {
  const { mode } = useAfn();
  const [run, setRun] = useState<EvalRun | null | undefined>(undefined);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (mode !== "api") { setRun(null); return; }
    api.evalsLatest().then(setRun).catch((e) => { setErr(errorText(e)); setRun(null); });
  }, [mode]);
  const perCase = (r: EvalAgentResult) => fmtUsd(r.cases ? r.cost_usd / r.cases : null, { cents: true });
  return (
    <Card title="Evaluations" sub={run ? `Labelled cases per agent · run ${new Date(run.run_at).toLocaleString("en-GB")}` : "Golden datasets per agent, run from the Studio."} right={<ProvenanceChip p="MEASURED" />}>
      {run === undefined ? <Spinner size="small" /> : run ? (
        <table className="afn-table">
          <thead><tr><th>Agent</th><th className="num">Cases</th><th className="num">Quality</th><th className="num">Guardrail</th><th className="num">p50 / p95</th><th>Alternative model</th></tr></thead>
          <tbody>
            {run.results.map((r) => {
              const view = EVAL_VIEW[r.agent];
              const q = view ? r.metrics[view.quality[0]] : undefined;
              const [g, gColor] = view?.guard ? guardText(r, view.guard[0]) : ["-", palette.muted];
              const alt = run.bakeoff.find((b) => b.agent === r.agent);
              const altQ = alt && view ? alt.metrics[view.quality[0]] : undefined;
              return (
                <tr key={r.agent}>
                  <td>
                    <span className="afn-row" style={{ gap: 8 }}><AgentAvatar agent={r.agent} size={22} /><span><b>{AGENT_META[r.agent].short}</b>
                      <div className="afn-small afn-muted" style={{ whiteSpace: "nowrap" }}>{r.model} · {perCase(r)} per case</div></span></span>
                  </td>
                  <td className="num">{r.cases}</td>
                  <td className="num"><b style={{ color: scoreColor(q) }}>{q == null ? "-" : fmtPct(q, 0)}</b><div className="afn-small afn-muted" style={{ whiteSpace: "nowrap" }}>{view?.quality[1]}</div></td>
                  <td className="num"><b style={{ color: gColor }}>{g}</b><div className="afn-small afn-muted" style={{ whiteSpace: "nowrap" }}>{view?.guard?.[1]}</div></td>
                  <td className="num afn-small" style={{ whiteSpace: "nowrap" }}>{fmtMs(r.p50_ms)} / {fmtMs(r.p95_ms)}</td>
                  <td className="afn-small" style={{ whiteSpace: "nowrap" }}>{alt ? <><span className="afn-tag">{alt.model}</span><div style={{ marginTop: 3 }}><b style={{ color: scoreColor(altQ) }}>{altQ == null ? "-" : fmtPct(altQ, 0)}</b> · {perCase(alt)}</div></> : "-"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <Empty>{mode === "api" ? (err ? `Could not load evaluations: ${err}` : "No evaluation run yet. Run evaluations from the Simulation Studio.") : "Sample data: evaluation results come from the deployed backend."}</Empty>
      )}
    </Card>
  );
}

const FAIR_LABEL: Record<string, string> = {
  floatout_rate: "Float-out rate", kyc_approval_rate: "KYC approval rate", suspension_rate: "Suspension rate",
};

function Fairness() {
  const { bundle } = useAfn();
  if (!bundle) return null;
  const rows = bundle.fairness;
  const metrics = Array.from(new Set(rows.map((r) => r.metric)));
  const groups = Array.from(new Map(rows.map((r) => [`${r.dimension}:${r.group}`, r])).values());
  const cell = new Map(rows.map((r) => [`${r.dimension}:${r.group}:${r.metric}`, r]));
  const flagged = rows.filter((r) => r.flagged).length;
  return (
    <Card title="Fairness" sub="Rate per group and ratio to the best-served group; below 0.8 is flagged for review (four-fifths rule)."
      right={<div className="afn-row" style={{ gap: 6 }}>{flagged ? <span className="afn-tag" style={{ background: palette.amberSoft, color: "#9A6412", whiteSpace: "nowrap" }}>{flagged} flagged</span> : null}<ProvenanceChip p="SIMULATED" /></div>}>
      {rows.length ? (
        <table className="afn-table">
          <thead><tr><th>Group</th>{metrics.map((m) => <th key={m} className="num">{FAIR_LABEL[m] ?? humanize(m)}</th>)}</tr></thead>
          <tbody>
            {groups.map((g) => (
              <tr key={`${g.dimension}:${g.group}`}>
                <td><span className="afn-small afn-muted">{g.dimension}</span> <b>{g.group}</b></td>
                {metrics.map((m) => {
                  const r = cell.get(`${g.dimension}:${g.group}:${m}`);
                  return (
                    <td key={m} className="num" style={{ whiteSpace: "nowrap", ...(r?.flagged ? { background: palette.amberSoft } : {}) }}>
                      {r ? <>{fmtPct(r.value, 1)} <b className="afn-small" style={{ color: r.flagged ? "#9A6412" : palette.green, marginLeft: 4 }}>{r.ratio_to_best.toFixed(2)}</b></> : "-"}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      ) : <Empty>No fairness data for this day.</Empty>}
    </Card>
  );
}

function IntegrityAndAudit() {
  const { bundle, mode } = useAfn();
  const [v, setV] = useState<AuditVerify | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const verify = async () => {
    setBusy(true); setErr(null);
    try { setV(await api.auditVerify()); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  useEffect(() => { if (mode === "api") void verify(); }, [mode]);
  if (!bundle) return null;
  const audit = bundle.audit;
  const chainOk = audit.every((a, i) => i === 0 || a.prev_hash === audit[i - 1].hash);
  return (
    <Card title="Invariants and audit chain" sub="Checked by code after every tick and every write.">
      <div className="afn-grid g-2" style={{ gap: 6 }}>
        {bundle.invariants.map((x) => (
          <Tooltip key={x.name} content={x.detail || (x.ok ? "No violation" : `${x.violations} violations`)} relationship="description">
            <div className="afn-row" style={{ gap: 6, fontSize: 13, padding: "5px 8px", borderRadius: 8, background: x.ok ? "#F3FAF6" : palette.redSoft }}>
              {x.ok ? <CheckmarkCircle16Filled style={{ color: palette.green }} /> : <DismissCircle16Filled style={{ color: palette.red }} />}
              <span>{humanize(x.name)}</span>
              <div className="afn-spacer" />
              {!x.ok ? <b style={{ color: palette.red }}>{x.violations}</b> : null}
            </div>
          </Tooltip>
        ))}
      </div>
      <div className="afn-section-label">Hash chain</div>
      <div className="afn-row" style={{ gap: 4, overflow: "hidden" }}>
        {audit.slice(-12).map((a, i) => (
          <motion.div key={a.seq} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: i * 0.03 }} className="afn-row" style={{ gap: 4 }}>
            {i ? <span style={{ width: 10, height: 2, background: palette.teal }} /> : null}
            <Tooltip content={`#${a.seq} ${a.actor} · ${a.action} · ${a.verdict}${a.rule_id ? ` (${a.rule_id})` : ""}`} relationship="description">
              <span className="afn-tag afn-mono" style={{ background: a.verdict === "denied" ? palette.redSoft : palette.tealSoft, color: a.verdict === "denied" ? palette.red : palette.teal }}>
                <LockClosed16Filled style={{ width: 12, height: 12 }} />{a.hash.slice(0, 6)}
              </span>
            </Tooltip>
          </motion.div>
        ))}
      </div>
      <div className="afn-row afn-wrap" style={{ gap: 10, marginTop: 12 }}>
        {v ? (
          <span className="afn-met" style={v.ok ? { background: palette.greenSoft, color: palette.green } : { background: palette.redSoft, color: palette.red }}>
            {v.ok ? <CheckmarkCircle16Filled /> : <DismissCircle16Filled />}
            {v.ok ? `Chain verified · ${fmtInt(v.entries)} entries` : `Chain broken at #${v.first_bad_seq}`}
            {v.ledger_ok != null ? ` · ledger ${v.ledger_ok ? "matches" : "mismatch"}` : ""}
          </span>
        ) : (
          <span className="afn-met" style={chainOk ? { background: palette.greenSoft, color: palette.green } : { background: palette.redSoft, color: palette.red }}>
            {chainOk ? <CheckmarkCircle16Filled /> : <DismissCircle16Filled />} {chainOk ? `Links consistent in this day (${audit.length} entries)` : "Inconsistent links"}
          </span>
        )}
        <span className="afn-small">Each entry seals the previous one · <b style={{ color: palette.red }}>red</b> = a denied action, still recorded</span>
        {mode === "api" ? <Button size="small" icon={busy ? <Spinner size="tiny" /> : <ArrowClockwise20Regular />} onClick={verify} disabled={busy}>Verify full chain</Button> : null}
        {err ? <span className="afn-small" style={{ color: palette.red }}>{err}</span> : null}
      </div>
    </Card>
  );
}

function Guardrails() {
  const { bundle } = useAfn();
  const data = useMemo(() => {
    if (!bundle) return [];
    const m = new Map<string, number>();
    for (const a of bundle.audit) if (a.verdict === "denied" && a.rule_id) m.set(a.rule_id, (m.get(a.rule_id) ?? 0) + 1);
    if (!m.size) for (const e of bundle.events) if (e.type === "gateway_denied" && typeof e.data.rule_id === "string") m.set(e.data.rule_id, (m.get(e.data.rule_id) ?? 0) + 1);
    return [...m.entries()].map(([rule, n]) => ({ rule, n })).sort((a, b) => b.n - a.n);
  }, [bundle]);
  const pending = bundle?.audit.filter((a) => a.verdict === "pending_approval").length ?? 0;
  const executed = bundle?.audit.filter((a) => a.verdict === "executed").length ?? 0;
  const recent = (bundle?.audit ?? []).filter((a) => a.verdict === "denied").slice(-4).reverse();
  return (
    <Card title="Guardrails at work" sub="Policy Gateway verdicts this day, by rule." right={<ProvenanceChip p="MEASURED" />}>
      <div className="afn-row" style={{ gap: 8, marginBottom: 10 }}>
        <span className="afn-tag" style={{ background: palette.greenSoft, color: palette.green }}>{executed} executed</span>
        <span className="afn-tag" style={{ background: palette.amberSoft, color: "#8A5A0B" }}>{pending} sent for approval</span>
        <span className="afn-tag" style={{ background: palette.redSoft, color: palette.red }}>{data.reduce((s, d) => s + d.n, 0)} denied</span>
      </div>
      {data.length ? (
        <div style={{ height: Math.max(120, data.length * 34 + 30) }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} layout="vertical" margin={{ left: 10, right: 20, top: 0, bottom: 0 }}>
              <CartesianGrid stroke="#EEF1F5" horizontal={false} />
              <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: palette.muted }} />
              <YAxis type="category" dataKey="rule" width={170} tick={{ fontSize: 11.5, fill: palette.navy, fontWeight: 700 }} />
              <RTooltip contentStyle={{ borderRadius: 10, fontSize: 12.5 }} />
              <Bar dataKey="n" name="Denials" radius={[0, 5, 5, 0]} fill={palette.red} isAnimationActive={false} barSize={18} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      ) : <Empty>No denials this day.</Empty>}
      {recent.length ? (
        <>
          <div className="afn-section-label" style={{ marginTop: 14 }}>Latest denials</div>
          <div style={{ display: "grid", gap: 6 }}>
            {recent.map((a) => (
              <div key={a.seq} className="afn-row" style={{ gap: 8, fontSize: 12.5, padding: "6px 10px", borderRadius: 8, background: "#FBF4F3" }}>
                <span className="afn-mono afn-small" style={{ flex: "none" }}>{simTime(a.tick)}</span>
                <b style={{ flex: "none" }}>{a.actor}</b>
                <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{humanize(a.action)}</span>
                <span className="afn-tag afn-mono" style={{ background: palette.redSoft, color: palette.red, flex: "none" }}>{a.rule_id}</span>
              </div>
            ))}
          </div>
        </>
      ) : null}
    </Card>
  );
}

const ARCH: { id: string; label: string; sub: string; x: number; y: number; w: number; keys: string[] }[] = [
  { id: "web", label: "Control Center · Studio", sub: "web + BFF · Entra sign-in", x: 20, y: 20, w: 220, keys: ["web", "bff"] },
  { id: "core", label: "Core", sub: "digital twin · Policy Gateway", x: 300, y: 20, w: 220, keys: ["core", "gateway", "twin"] },
  { id: "agents", label: "Agents", sub: "5 agents · workflows", x: 580, y: 20, w: 200, keys: ["agent"] },
  { id: "sql", label: "Azure SQL", sub: "state · audit chain", x: 300, y: 130, w: 220, keys: ["sql", "store", "database"] },
  { id: "foundry", label: "Microsoft Foundry", sub: "models · evaluations", x: 580, y: 130, w: 200, keys: ["foundry", "model"] },
  { id: "obs", label: "App Insights", sub: "traces · metrics", x: 20, y: 130, w: 220, keys: ["insight", "telemetry", "otel"] },
];

function Architecture() {
  const { mode } = useAfn();
  const [st, setSt] = useState<SelfTestResult | null>(null);
  useEffect(() => { if (mode === "api") api.selftest().then(setSt).catch(() => setSt(null)); }, [mode]);
  const health = (keys: string[]) => {
    if (!st) return null;
    const hits = st.checks.filter((c) => keys.some((k) => c.name.toLowerCase().includes(k)));
    if (!hits.length) return null;
    return hits.every((h) => h.ok);
  };
  return (
    <Card title="Architecture and health" sub={st ? `Self-test ${st.ok ? "passed" : "has failures"} · ${st.checks.length} checks` : mode === "api" ? "Running self-test..." : "Health checks need the backend."}>
      <svg viewBox="0 0 800 200" width="100%" style={{ display: "block" }}>
        <defs>
          <marker id="arch-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#94A3B8" /></marker>
        </defs>
        {[[240, 52, 300, 52], [520, 52, 580, 52], [410, 84, 410, 130], [680, 84, 680, 130], [130, 84, 130, 130]].map(([x1, y1, x2, y2], i) => (
          <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} stroke="#94A3B8" strokeWidth={1.8} markerEnd="url(#arch-arrow)" />
        ))}
        {ARCH.map((b) => {
          const h = health(b.keys);
          const color = h == null ? "#B6C0CD" : h ? palette.green : palette.red;
          return (
            <g key={b.id}>
              <rect x={b.x} y={b.y} width={b.w} height={64} rx={12} className="afn-arch-box" />
              <circle cx={b.x + 18} cy={b.y + 22} r={6} fill={color}>{h === false ? <animate attributeName="opacity" values="1;0.3;1" dur="1.2s" repeatCount="indefinite" /> : null}</circle>
              <text x={b.x + 32} y={b.y + 27} fontSize={14} fontWeight={800} fill={palette.navy}>{b.label}</text>
              <text x={b.x + 18} y={b.y + 48} fontSize={11.5} fill={palette.muted}>{b.sub}</text>
            </g>
          );
        })}
      </svg>
      {st ? (
        <div className="afn-row afn-wrap" style={{ gap: 6, marginTop: 8 }}>
          {st.checks.map((c) => (
            <Tooltip key={c.name} content={c.detail || (c.ok ? "OK" : "Failed")} relationship="description">
              <span className="afn-tag" style={c.ok ? { background: palette.greenSoft, color: palette.green } : { background: palette.redSoft, color: palette.red }}>
                {c.ok ? <CheckmarkCircle16Filled style={{ width: 12 }} /> : <DismissCircle16Filled style={{ width: 12 }} />} {c.name}
              </span>
            </Tooltip>
          ))}
        </div>
      ) : null}
    </Card>
  );
}

const LIMITATIONS = [
  "The network is synthetic: 120 outlets with parameters that are ASSUMED, not calibrated to a real operator.",
  "The baseline lane models today's operations; it is a counterfactual, not a measurement.",
  "Fraud typologies are seeded and known in advance; real fraud adapts to controls.",
  "History days use the deterministic policy; only featured and live days call live models.",
  "KYC checks and the 24 h human review SLA are simulated; no real identity data is used.",
  "Swahili and Sheng are not yet evaluated; support evaluations are in English.",
];

export function TrustPage() {
  const { links } = useAfn();
  return (
    <>
      <PageHead title="Trust" question="How do we know it works, what it costs, and that it stays within the rules?" />
      <Scorecard />
      <div className="afn-grid g-main-side">
        <Costs />
        <Guardrails />
      </div>
      <div className="afn-grid g-2">
        <Evals />
        <Fairness />
      </div>
      <div className="afn-grid g-2">
        <IntegrityAndAudit />
        <Architecture />
      </div>
      <div className="afn-grid g-main-side">
        <Card title="Known limitations" sub="What this demo does not prove.">
          <ul style={{ margin: 0, paddingLeft: 18, lineHeight: 1.65, fontSize: 14 }}>
            {LIMITATIONS.map((l) => <li key={l}>{l}</li>)}
          </ul>
        </Card>
        <Card title="Links">
          <div className="afn-col" style={{ gap: 8 }}>
            {[["Traces in Application Insights", links.appInsights], ["Models and evaluations in Microsoft Foundry", links.foundry], ["Design document", links.docs]].map(([l, u]) => (
              u ? (
                <a key={l} href={u} target="_blank" rel="noreferrer" className="afn-list-btn" style={{ color: palette.teal, fontWeight: 700 }}>
                  <Open16Regular /> {l}
                </a>
              ) : (
                <span key={l} className="afn-list-btn afn-muted" style={{ cursor: "default" }}><Open16Regular /> {l} · not configured</span>
              )
            ))}
          </div>
        </Card>
      </div>
    </>
  );
}
