import { Tooltip } from "@fluentui/react-components";
import { CheckmarkCircle16Filled, DismissCircle16Filled, DocumentText24Regular } from "@fluentui/react-icons";
import { motion } from "motion/react";
import type { ReactNode } from "react";
import type { DaySummary, Figure, LaneKpis, Report } from "../../contracts";
import { ProvenanceChip } from "../../shared/Chips";
import { fmtDate, fmtInt, fmtPct, fmtSignedPct, fmtUsd } from "../../shared/format";
import { palette } from "../../shared/theme";
import { Card, Empty, PageHead } from "../components/ui";
import { useAfn } from "../state/store";

function fmtFigure(f: Figure): string {
  if (f.unit === "USD") return fmtUsd(f.value, { cents: f.value < 10000 });
  if (f.unit === "%") return `${f.value.toFixed(2)}%`;
  if (f.unit === "count") return fmtInt(f.value);
  if (f.unit === "hours") return `${f.value} h`;
  return `${f.value} ${f.unit}`;
}

function renderText(text: string, figures: Map<string, Figure>, blocked: boolean): ReactNode[] {
  const parts = text.split(/(\{\{fig:[^}]+\}\})/g);
  return parts.map((p, i) => {
    const m = p.match(/^\{\{fig:([^}]+)\}\}$/);
    if (!m) return <span key={i}>{p}</span>;
    const f = figures.get(m[1]);
    if (!f) return <span key={i} className="afn-fig bad">[missing figure {m[1]}]</span>;
    return (
      <Tooltip key={i} withArrow relationship="description" content={
        <div style={{ fontSize: 12.5 }}>
          <div style={{ fontWeight: 800 }}>{f.label}</div>
          <div>Value: {fmtFigure(f)}</div>
          <div>Computed by: <code>{f.source}</code></div>
          <div style={{ color: blocked ? palette.red : palette.green, fontWeight: 700, marginTop: 2 }}>{blocked ? "Check failed" : "Verified against computed data"}</div>
        </div>
      }>
        <span className={`afn-fig ${blocked ? "bad" : ""}`} tabIndex={0}>{fmtFigure(f)}</span>
      </Tooltip>
    );
  });
}

function ReportDoc({ r, i }: { r: Report; i: number }) {
  const figures = new Map(r.figures.map((f) => [f.figure_id, f]));
  const blocked = r.status === "blocked";
  const allOk = r.verified_count === r.total_count && !blocked;
  return (
    <motion.article className="afn-paper" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.12 }}>
      <div className="afn-draft-ribbon" style={blocked ? { background: palette.red } : undefined}>{blocked ? "BLOCKED" : "DRAFT · NOT SUBMITTED"}</div>
      <div className="afn-small afn-muted" style={{ fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase", paddingRight: 190 }}>
        {r.kind === "str" ? "Suspicious transaction report" : "Regulatory return"} · {r.report_id} · {fmtDate(r.date)}
      </div>
      <h3 style={{ marginTop: 6 }}>{r.title}</h3>
      <div className="afn-row" style={{ gap: 8, margin: "10px 0 4px" }}>
        <span className="afn-met" style={allOk ? { background: palette.greenSoft, color: palette.green } : { background: palette.redSoft, color: palette.red }}>
          {allOk ? <CheckmarkCircle16Filled /> : <DismissCircle16Filled />}
          {allOk ? "All figures verified" : "Figure check failed"} {r.verified_count}/{r.total_count}
        </span>
        {r.case_id ? <span className="afn-tag">case {r.case_id}</span> : null}
        {r.citations.map((c) => <span key={c} className="afn-tag afn-policy">{c}</span>)}
      </div>
      {r.sections.map((s, j) => (
        <div key={j}>
          <h4>{s.heading}</h4>
          <p>{renderText(s.text, figures, blocked)}</p>
        </div>
      ))}
      <div className="afn-section-label">Figures (computed by code, checked before saving)</div>
      <table className="afn-table">
        <thead><tr><th>Figure</th><th className="num">Value</th><th>Source</th><th /></tr></thead>
        <tbody>
          {r.figures.map((f) => (
            <tr key={f.figure_id}>
              <td>{f.label}</td>
              <td className="num"><b>{fmtFigure(f)}</b></td>
              <td><code className="afn-mono" style={{ color: palette.muted }}>{f.source}</code></td>
              <td>{blocked ? <DismissCircle16Filled style={{ color: palette.red }} /> : <CheckmarkCircle16Filled style={{ color: palette.green }} />}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </motion.article>
  );
}

function PeriodOverPeriod() {
  const { days, bundle } = useAfn();
  if (!bundle?.day.kpis) return null;
  const cur = bundle.day;
  const prevDate = new Date(`${cur.date}T12:00:00Z`);
  prevDate.setUTCDate(prevDate.getUTCDate() - 7);
  const prevIso = prevDate.toISOString().slice(0, 10);
  const prev: DaySummary | undefined = days.find((d) => d.date === prevIso);
  const rows: { label: string; pick: (k: LaneKpis) => number; fmt: (v: number) => string }[] = [
    { label: "Transactions", pick: (k) => k.transactions, fmt: fmtInt },
    { label: "Float-out rate", pick: (k) => k.floatout_rate, fmt: (v) => fmtPct(v, 2) },
    { label: "Fraud losses", pick: (k) => k.fraud_loss_usd, fmt: (v) => fmtUsd(v) },
    { label: "Contacts to contact centre", pick: (k) => k.contacts_to_contact_centre, fmt: fmtInt },
    { label: "Lost fees", pick: (k) => k.lost_fees_usd, fmt: (v) => fmtUsd(v) },
  ];
  return (
    <Card title="Period over period" sub={prev ? `${fmtDate(cur.date)} vs ${fmtDate(prev.date)} (same weekday), AFN lane. Computed by code.` : "No comparable day a week earlier."}
      right={<ProvenanceChip p="SIMULATED" />}>
      {prev?.kpis ? (
        <table className="afn-table">
          <thead><tr><th>Metric</th><th className="num">This day</th><th className="num">Week before</th><th className="num">Change</th></tr></thead>
          <tbody>
            {rows.map((r) => {
              const a = r.pick(cur.kpis!.afn), b = r.pick(prev.kpis!.afn);
              const ch = b ? ((a - b) / b) * 100 : null;
              const good = r.label === "Transactions" ? (ch ?? 0) >= 0 : (ch ?? 0) <= 0;
              return (
                <tr key={r.label}>
                  <td>{r.label}</td>
                  <td className="num"><b>{r.fmt(a)}</b></td>
                  <td className="num">{r.fmt(b)}</td>
                  <td className="num" style={{ color: ch == null ? palette.muted : good ? palette.green : palette.red, fontWeight: 700 }}>{fmtSignedPct(ch)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : <Empty>Not enough history.</Empty>}
      {prev ? <div className="afn-small afn-muted" style={{ marginTop: 8 }}>Week-before day: AFN {prev.rollout}{prev.rollout !== "live" ? " (not comparable for AFN effect)" : ""}.</div> : null}
    </Card>
  );
}

export function ReportsPage() {
  const { snap } = useAfn();
  if (!snap) return null;
  const reports = snap.reports;
  return (
    <>
      <PageHead title="Reports" question="Can we trust the numbers? The model writes the words; every number is computed by code and verified." />
      {reports.length ? (
        <div className="afn-grid" style={{ gridTemplateColumns: reports.length > 1 ? "minmax(0,1.15fr) minmax(0,1fr)" : "minmax(0,1fr)" }}>
          {reports.map((r, i) => <ReportDoc key={r.report_id} r={r} i={i} />)}
        </div>
      ) : (
        <Card><Empty icon={<DocumentText24Regular />}>No report drafted yet at {snap.simTime}. The reporting agent drafts the daily return and any STR in the afternoon.</Empty></Card>
      )}
      <div className="afn-grid g-main-side">
        <PeriodOverPeriod />
        <Card title="How a figure is verified">
          <ol style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7, fontSize: 14 }}>
            <li>Code computes every figure from the day's data and gives it an id.</li>
            <li>The model writes the narrative with placeholders like <code>{"{{fig:loss}}"}</code>, never digits.</li>
            <li>Before saving, every placeholder and citation is checked; any mismatch blocks the draft.</li>
            <li>Drafts are never submitted automatically; a person signs off.</li>
          </ol>
        </Card>
      </div>
    </>
  );
}
