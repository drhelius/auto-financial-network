import { AnimatePresence, motion } from "motion/react";
import { useMemo } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Application, CheckResult } from "../../contracts";
import { ProvenanceChip } from "../../shared/Chips";
import { fmtHours, fmtInt } from "../../shared/format";
import { palette } from "../../shared/theme";
import { Card, PageHead, WhyButton } from "../components/ui";
import { useAfn } from "../state/store";

const COLUMNS: { id: string; label: string; statuses: Application["status"][]; color: string }[] = [
  { id: "received", label: "Received", statuses: ["received"], color: palette.baseline },
  { id: "checking", label: "Checking", statuses: ["checking"], color: "#5B5FC7" },
  { id: "approved", label: "Approved", statuses: ["approved"], color: palette.green },
  { id: "escalated", label: "Escalated to a human", statuses: ["escalated", "rejected"], color: palette.amber },
  { id: "info", label: "Info requested", statuses: ["info_requested"], color: palette.violet },
];

const CHECK_STYLE: Record<CheckResult["status"], [string, string, string]> = {
  pass: [palette.green, palette.greenSoft, "✓"],
  warn: ["#9A6412", palette.amberSoft, "!"],
  fail: [palette.red, palette.redSoft, "✕"],
  pending: [palette.muted, "#EEF1F5", "…"],
};

const BASELINE_HOURS = 336;

function AppCard({ a, focused }: { a: Application; focused: boolean }) {
  const { snap, bundle } = useAfn();
  const col = COLUMNS.find((c) => c.statuses.includes(a.status));
  const d = snap?.decisions.find((x) => x.agent === "kyc" && x.ref === a.application_id);
  const issue = Object.entries(a.checks).find(([, v]) => v.status === "fail" || v.status === "warn");
  const town = bundle?.towns.find((t) => t.town_id === a.town_id)?.name ?? a.town_id;
  return (
    <motion.div layout layoutId={a.application_id} initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }}
      transition={{ type: "spring", stiffness: 260, damping: 26 }}
      className="afn-kcard" style={{ borderLeftColor: col?.color, boxShadow: focused ? `0 0 0 2px ${palette.amber}, 0 8px 22px rgba(232,163,61,0.3)` : undefined }}>
      <div className="afn-row" style={{ gap: 6 }}>
        <b style={{ color: palette.navy, fontSize: 13, whiteSpace: "nowrap" }}>{a.application_id}</b>
        <span className="afn-small afn-muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0, flex: 1 }}>{a.applicant_name} · {town}</span>
        {a.decision_hours != null ? <span className="afn-tag" style={{ whiteSpace: "nowrap", flex: "none", background: a.decision_hours <= 48 ? palette.greenSoft : palette.amberSoft, color: a.decision_hours <= 48 ? palette.green : "#8A5A0B" }}>{fmtHours(a.decision_hours)}</span> : null}
      </div>
      <div className="afn-row afn-wrap" style={{ gap: 4 }}>
        {Object.entries(a.checks).map(([k, v]) => {
          const [fg, bg, ic] = CHECK_STYLE[v.status];
          return <span key={k} className="afn-check" style={{ color: fg, background: bg }} title={v.detail || v.status}>{ic} {k}</span>;
        })}
      </div>
      {issue && a.status !== "checking" && a.status !== "received" ? (
        <div style={{ fontSize: 12.5, color: issue[1].status === "fail" ? palette.red : "#8A5A0B" }}>{issue[1].detail}</div>
      ) : null}
      {a.status === "escalated" ? <div className="afn-small afn-muted">Human review · 24 h SLA (ASSUMED)</div> : null}
      {a.outlet_id ? <div className="afn-small" style={{ color: palette.green }}>Outlet {a.outlet_id} created</div> : null}
      {d ? <div className="afn-row"><div className="afn-spacer" /><WhyButton decision={d} /></div> : null}
    </motion.div>
  );
}

export function OnboardingPage() {
  const { snap, focus } = useAfn();
  const chart = useMemo(() => (snap?.applications ?? []).filter((a) => a.decision_hours != null).map((a) => ({
    id: a.application_id, h: a.decision_hours!, status: a.status,
  })), [snap]);
  if (!snap) return null;
  const apps = snap.applications;
  const decided = apps.filter((a) => a.decision_hours != null);
  const hours = decided.map((a) => a.decision_hours!).sort((x, y) => x - y);
  const median = snap.kpis?.afn.onboarding_median_hours ?? (hours.length ? hours[Math.floor(hours.length / 2)] : null);
  const auto = apps.filter((a) => a.status === "approved").length;
  const esc = apps.filter((a) => a.status === "escalated" || a.status === "rejected").length;
  const info = apps.filter((a) => a.status === "info_requested").length;

  return (
    <>
      <PageHead title="Onboarding" question="How fast and how safely do new outlets join? Clean files in hours; the hard ones go to people." />
      <div className="afn-grid g-4">
        <Card title="Median time to decision" right={<ProvenanceChip p="MEASURED" small />}>
          <div className="afn-row" style={{ alignItems: "baseline", gap: 10 }}>
            <div className="afn-big" style={{ color: palette.teal }}>{fmtHours(median)}</div>
            <span className="afn-small afn-muted">target ≤ 48 h</span>
          </div>
        </Card>
        <Card title="Baseline today" right={<ProvenanceChip p="ASSUMED" small note="14 days median for a paper-based process." />}>
          <div className="afn-big" style={{ color: palette.baseline }}>{fmtHours(BASELINE_HOURS)}</div>
          <div className="afn-small afn-muted" style={{ marginTop: 4 }}>manual review, paper documents</div>
        </Card>
        <Card title="Approved by the agent" right={<ProvenanceChip p="MEASURED" small />}>
          <div className="afn-big" style={{ color: palette.green }}>{fmtInt(auto)}</div>
          <div className="afn-small afn-muted" style={{ marginTop: 4 }}>all checks passed and consent recorded</div>
        </Card>
        <Card title="Sent to people" right={<ProvenanceChip p="MEASURED" small />}>
          <div className="afn-big" style={{ color: palette.amber }}>{fmtInt(esc + info)}</div>
          <div className="afn-small afn-muted" style={{ marginTop: 4 }}>{esc} escalated · {info} asked for missing info</div>
        </Card>
      </div>
      <div className="afn-kanban" style={{
        gridTemplateColumns: COLUMNS.map((col) => (apps.some((a) => col.statuses.includes(a.status)) ? "minmax(0,1fr)" : "minmax(0,0.55fr)")).join(" "),
      }}>
        {COLUMNS.map((col) => {
          const items = apps.filter((a) => col.statuses.includes(a.status));
          const list = col.id === "approved" ? items.slice(-6).reverse() : [...items].reverse();
          return (
            <div key={col.id} className="afn-kcol">
              <div className="afn-kcol-head">
                <span className="afn-row" style={{ gap: 6 }}><span className="afn-dot" style={{ background: col.color }} />{col.label}</span>
                <span className="afn-tag" style={{ background: "#fff" }}>{items.length}</span>
              </div>
              <AnimatePresence initial={false}>
                {list.map((a) => <AppCard key={a.application_id} a={a} focused={focus.applicationId === a.application_id} />)}
              </AnimatePresence>
              {col.id === "approved" && items.length > 6 ? <div className="afn-small afn-muted" style={{ textAlign: "center" }}>+ {items.length - 6} earlier</div> : null}
              {!items.length ? <div className="afn-small afn-muted" style={{ textAlign: "center", padding: 18 }}>None</div> : null}
            </div>
          );
        })}
      </div>
      <Card title="Time to decision per application" sub="Hours from receipt to decision. Escalations include the human review time."
        right={<div className="afn-row" style={{ gap: 6 }}><ProvenanceChip p="MEASURED" /><ProvenanceChip p="ASSUMED" note="Human SLA of 24 h for escalations; baseline 14 days." /></div>}>
        <div style={{ height: 260 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chart} margin={{ top: 18, right: 16, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="#EEF1F5" vertical={false} />
              <XAxis dataKey="id" tick={{ fontSize: 10.5, fill: palette.muted }} tickLine={false} interval={0} angle={-35} textAnchor="end" height={50} />
              <YAxis scale="sqrt" ticks={[0, 1, 6, 24, 48]} tickFormatter={(v: number) => `${v}h`} tick={{ fontSize: 11, fill: palette.muted }} width={44} tickLine={false} axisLine={false} domain={[0, 60]} />
              <ReferenceLine y={48} stroke={palette.red} strokeDasharray="5 4" label={{ value: "48 h target", position: "insideTopRight", fill: palette.red, fontSize: 11, fontWeight: 700 }} />
              <Tooltip formatter={(v: unknown) => [fmtHours(Number(v)), "Time to decision"]} contentStyle={{ borderRadius: 10, fontSize: 12.5 }} />
              <Bar dataKey="h" radius={[5, 5, 0, 0]} isAnimationActive={false}>
                {chart.map((c) => <Cell key={c.id} fill={c.status === "approved" ? palette.green : palette.amber} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className="afn-small afn-muted">Square-root scale so minutes and days fit together. Baseline: {fmtHours(BASELINE_HOURS)} per application (off the chart).</div>
      </Card>
    </>
  );
}
