import { useEffect, useMemo, useState } from "react";
import { fmt, post, useLive, usePoll, usePollRefresh } from "../api";
import type { Decision, FraudCase } from "../api";
import { Icon } from "../components/icons";
import { Page } from "../components/Page";
import { Chip } from "../components/ui";
import { fmtChange, pctChange, clockOfTick, plainText } from "../util";

function RingGraph({ c, kept, names }: { c: FraudCase; kept: Set<string>; names: Record<string, string> }) {
  const S = 460;
  const cx = S / 2;
  const cy = S / 2;
  const R = 158;
  const pos: Record<string, [number, number]> = {};
  c.outlets.forEach((o, i) => {
    const a = -Math.PI / 2 + (i / c.outlets.length) * Math.PI * 2;
    pos[o] = [cx + R * Math.cos(a), cy + R * Math.sin(a)];
  });
  const bens = [...new Set((c.flows ?? []).map((f) => f.to).filter((t) => !pos[t]))];
  bens.forEach((b, i) => { pos[b] = [cx + (i - (bens.length - 1) / 2) * 96, cy]; });
  const agg = (b: string) => b === "BEN-AGG";
  const edges = [...new Map((c.flows ?? []).map((f) => [`${f.from}>${f.to}`, f])).values()];
  const count = (o: string) => (c.signals ?? []).filter((s) => s.outlet === o).length;
  return (
    <svg viewBox={`0 0 ${S} ${S}`} className="ring-svg">
      <defs>
        <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" fill="#e35ba8" />
        </marker>
        <marker id="arr-g" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" fill="#a8aec6" />
        </marker>
      </defs>
      <circle cx={cx} cy={cy} r={R} fill="none" stroke="#eceff8" strokeDasharray="3 6" />
      {edges.map((e) => {
        if (!pos[e.from] || !pos[e.to]) return null;
        const [x1, y1] = pos[e.from];
        const [x2, y2] = pos[e.to];
        const d = Math.hypot(x2 - x1, y2 - y1) || 1;
        const gap = (g: number) => [(x2 - x1) / d * g, (y2 - y1) / d * g];
        const [sx, sy] = gap(32);
        const [ex, ey] = gap(d - 28);
        return (
          <line key={`${e.from}>${e.to}`} x1={x1 + sx} y1={y1 + sy} x2={x1 + ex} y2={y1 + ey} stroke="#e35ba8"
            strokeWidth="2" strokeOpacity={agg(e.to) ? 0.5 : 0.75} markerEnd={agg(e.to) ? "url(#arr-g)" : "url(#arr)"}
            strokeDasharray={agg(e.to) ? "5 4" : undefined} style={{ stroke: agg(e.to) ? "#a8aec6" : "#e35ba8" }} />
        );
      })}
      {bens.map((b) => (
        <g key={b} transform={`translate(${pos[b][0]},${pos[b][1]})`}>
          <rect x="-15" y="-15" width="30" height="30" rx="4" transform="rotate(45)" fill="#fff" stroke={agg(b) ? "#a8aec6" : "#e35ba8"} strokeWidth="2.4" />
          <text y="36" textAnchor="middle" className="ring-label">{agg(b) ? "Registered aggregator" : `Beneficiary ${b.replace("BEN-", "")}`}</text>
        </g>
      ))}
      {c.outlets.map((o) => {
        const inCase = kept.has(o);
        const [x, y] = pos[o];
        return (
          <g key={o} transform={`translate(${x},${y})`} className="ring-node">
            <circle r="30" fill={inCase ? "#fde8f3" : "#f1f2f7"} stroke={inCase ? "#e35ba8" : "#b8bdd2"} strokeWidth="2.4" />
            <text y="5" textAnchor="middle" className={`ring-id ${inCase ? "" : "off"}`}>{o.replace("OUT-", "")}</text>
            {!inCase && <line x1="-22" y1="22" x2="22" y2="-22" stroke="#8a90a8" strokeWidth="2.4" />}
            <text y="48" textAnchor="middle" className="ring-label">{names[o] ?? ""}</text>
            {inCase && count(o) > 0 && (
              <g transform="translate(22,-22)"><circle r="10" fill="#e35ba8" /><text y="4" textAnchor="middle" className="ring-count">{count(o)}</text></g>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function CaseCard({ c, dec, operator, onDecided }: { c: FraudCase; dec: Decision | null; operator: boolean; onDecided: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const ap = c.approval;
  const removed: { outlet: string; reason: string }[] = dec?.choice?.removed ?? [];
  const counters: string[] = dec?.choice?.counter_arguments ?? [];
  const keptN = ap ? (ap.args.outlet_ids as string[]).length : c.outlets.length - removed.length;
  const decide = async (decision: "approve" | "reject") => {
    setBusy(true);
    setErr("");
    try { await post(`/approvals/${ap!.id}`, { decision, note: "" }); onDecided(); } catch (e) { setErr(String(e)); }
    setBusy(false);
  };
  return (
    <div className="case-card">
      <h3>{c.id} · {plainText(c.summary)}</h3>
      <h5>Evidence</h5>
      <ul className="evidence">
        {(c.signals ?? []).slice(0, 5).map((s) => <li key={s.id}><b>{s.outlet}</b> {s.text}<span className="muted"> · {s.clock}</span></li>)}
        {c.signals.length > 5 && <li className="muted">and {c.signals.length - 5} more signals</li>}
      </ul>
      <h5>The challenger's view</h5>
      {removed.length === 0 && counters.length === 0 && <p className="muted">The challenger found no innocent explanation.</p>}
      {removed.map((r) => <p key={r.outlet} className="challenge"><b>Cleared {r.outlet}:</b> {r.reason}</p>)}
      {counters.map((a) => <p key={a} className="challenge muted">{a}</p>)}
      <h5>Recommendation</h5>
      <p className="recommend">Suspend <b>{keptN} outlets</b>{removed.length > 0 && <>, keep {removed.length} open</>}.</p>
      {ap?.status === "pending" && (
        <div className="decide">
          {operator ? (
            <div className="decide-btns">
              <button className="btn primary big" disabled={busy} onClick={() => decide("approve")}>Approve suspension</button>
              <button className="btn ghost big" disabled={busy} onClick={() => decide("reject")}>Reject</button>
            </div>
          ) : <Chip tone="pending">Waiting for a compliance officer</Chip>}
          <p className="decide-note"><Icon name="user" size={14} /> A compliance officer decides (FRD-3.2). The agent can only recommend.</p>
          {err && <p className="muted">{err}</p>}
        </div>
      )}
      {ap && ap.status !== "pending" && (
        <div className={`decided ${ap.status}`}>
          <Icon name={ap.status === "approved" ? "check" : "cross"} size={20} />
          <span>
            {ap.status === "approved" ? "Suspension approved" : "Suspension rejected"} by <b>{ap.decided_by}</b>
            {ap.decided_tick != null && <> at {clockOfTick(ap.decided_tick)}</>}
            {ap.decided_kind === "person" ? " (a compliance officer)" : ""}
          </span>
        </div>
      )}
      {!ap && <p className="muted">No suspension has been requested for this case.</p>}
    </div>
  );
}

export function Fraud() {
  const { frame, world, me } = useLive();
  const [cases, reload] = usePollRefresh<FraudCase[]>(frame ? "/cases" : null, 2000);
  const [sel, setSel] = useState<string | null>(null);
  const list = cases ?? [];
  useEffect(() => {
    if (list.length && (!sel || !list.find((c) => c.id === sel))) {
      setSel((list.find((c) => c.approval?.status === "pending") ?? list[0]).id);
    }
  }, [list, sel]);
  const c = list.find((x) => x.id === sel) ?? null;
  const decId = c?.approval?.decision_id ?? null;
  const dec = usePoll<Decision>(decId ? `/decisions/${decId}` : null, 4000, [decId]);
  const names = useMemo(() => Object.fromEntries((world?.outlets ?? []).map((o) => [o.id, o.name])), [world]);
  const b = frame?.lanes.baseline;
  const a = frame?.lanes.afn;
  const change = pctChange(b?.fraud_loss, a?.fraud_loss);
  const pending = frame?.approvals.filter((x) => x.agent === "fraud").length ?? 0;
  const kept = useMemo(() => {
    if (!c) return new Set<string>();
    if (c.approval) return new Set<string>(c.approval.args.outlet_ids as string[]);
    const rem = new Set<string>((c.removed ?? []).map((r) => (typeof r === "string" ? r : r.outlet)));
    return new Set<string>(c.outlets.filter((o) => !rem.has(o)));
  }, [c]);
  const answer = pending > 0
    ? `A person decides: ${pending} suspension${pending > 1 ? "s are" : " is"} waiting for a compliance officer`
    : c?.approval ? "A compliance officer decided, and every suspension is explained" : "The agent can only recommend. People decide.";
  return (
    <Page title="Who decides a suspension, and is it explained?" answer={answer} tone={pending > 0 ? "warn" : "good"}
      agent="fraud" decisionsTitle="Latest fraud decisions"
      stats={[
        { label: "Fraud losses · without AFN", value: b?.fraud_loss, format: fmt.usd, tone: "without" },
        { label: "Fraud losses · with AFN", value: a?.fraud_loss, format: fmt.usd, tone: "with",
          sub: change == null ? "target −35%" : `${fmtChange(change)} · target −35%` },
        { label: "Outlets suspended", value: frame?.suspended.length, format: fmt.int, tone: "plain",
          sub: `${frame?.watch.length ?? 0} on watch` },
      ]}>
      <section className="card hero hero-fraud">
        {list.length === 0 ? (
          <div className="hero-empty">
            <Icon name="fraud" size={40} color="var(--pink)" />
            <h3>No fraud case yet</h3>
            <p className="muted">When the signals add up, the agent opens a case and a person decides.</p>
          </div>
        ) : (
          <>
            <div className="case-tabs">
              {list.map((x) => (
                <button key={x.id} className={`case-tab ${x.id === sel ? "active" : ""}`} onClick={() => setSel(x.id)}>
                  {x.id}
                  {x.approval?.status === "pending" ? <i className="dot amber" /> : x.approval ? <i className="dot green" /> : null}
                </button>
              ))}
            </div>
            {c && (
              <div className="fraud-grid">
                <div className="ring-wrap">
                  <RingGraph c={c} kept={kept} names={names} />
                  <div className="ring-legend">
                    <span><i className="lg pink" />In the case</span>
                    <span><i className="lg grey" />Cleared by the challenger</span>
                    <span><i className="lg diamond" />Beneficiary account</span>
                  </div>
                </div>
                <CaseCard c={c} dec={dec} operator={me?.role === "operator"} onDecided={reload} />
              </div>
            )}
          </>
        )}
      </section>
    </Page>
  );
}
