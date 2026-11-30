import {
  Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, MessageBar, MessageBarBody, Textarea, Tooltip,
} from "@fluentui/react-components";
import { Checkmark20Regular, Dismiss20Regular, Gavel24Regular, ShieldError24Regular } from "@fluentui/react-icons";
import { motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { Area, AreaChart, CartesianGrid, Legend, ReferenceLine, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { simTime, type Approval, type Case } from "../../contracts";
import { errorText } from "../../shared/api";
import { AgentAvatar } from "../../shared/AgentAvatar";
import { Pill, ProvenanceChip } from "../../shared/Chips";
import { fmtUsd, humanize } from "../../shared/format";
import { palette } from "../../shared/theme";
import { RingGraph, RingLegend } from "../components/RingGraph";
import { Card, Empty, EventRow, PageHead, WhyButton } from "../components/ui";
import { outletsById, tickOfSimTime } from "../state/derive";
import { useAfn } from "../state/store";

const STATUS_STYLE: Record<string, [string, string]> = {
  open: [palette.navy, "#EEF1F5"],
  recommended: ["#8A5A0B", palette.amberSoft],
  approved: [palette.green, palette.greenSoft],
  rejected: [palette.red, palette.redSoft],
  monitor: [palette.violet, palette.violetSoft],
  closed: [palette.muted, "#EEF1F5"],
};

function ConfidenceMeter({ v }: { v: number | null }) {
  if (v == null) return <span className="afn-muted">n/a</span>;
  const color = v >= 0.8 ? palette.green : v >= 0.6 ? palette.amber : palette.red;
  return (
    <div className="afn-row" style={{ gap: 8 }}>
      <div style={{ width: 120, height: 10, background: "#EEF1F5", borderRadius: 5, position: "relative" }}>
        <motion.div initial={{ width: 0 }} animate={{ width: `${v * 100}%` }} transition={{ duration: 0.8 }} style={{ position: "absolute", inset: 0, right: "auto", background: color, borderRadius: 5 }} />
        <div title="Simulated officer threshold 0.8" style={{ position: "absolute", left: "80%", top: -3, bottom: -3, width: 2, background: palette.navy }} />
      </div>
      <b style={{ color, fontSize: 18 }}>{Math.round(v * 100)}%</b>
    </div>
  );
}

function ApprovalCard({ a, c }: { a: Approval | null; c: Case }) {
  const { mode, me, pendingApprovals, decideApproval } = useAfn();
  const [dlg, setDlg] = useState<"approve" | "reject" | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<Approval | null>(null);
  useEffect(() => { setDone(null); setErr(null); }, [a?.approval_id]);
  if (!a) {
    return (
      <Card title="Approval record">
        <Empty icon={<Gavel24Regular />}>No suspension requested yet. The fraud agent can only <code>request_suspension_approval</code>; it never suspends.</Empty>
      </Card>
    );
  }
  const shown = done ?? a;
  const livePending = mode === "api" && pendingApprovals.some((p) => p.approval_id === a.approval_id);
  const canDecide = livePending && me?.role === "operator" && !done;
  const why = mode !== "api"
    ? "Sample data: the recorded decision is shown. Approve or reject live against the deployed backend."
    : me?.role !== "operator" ? "Only operators can decide (your role is viewer)."
      : !livePending ? "This approval is not pending in the system (already decided, or a past state while replaying)." : "";
  const [fg, bg] = shown.status === "approved" ? [palette.green, palette.greenSoft] : shown.status === "rejected" ? [palette.red, palette.redSoft] : ["#8A5A0B", palette.amberSoft];
  const submit = async () => {
    if (!dlg) return;
    setBusy(true); setErr(null);
    try {
      const res = await decideApproval(a.approval_id, { decision: dlg, note: note.trim() || undefined });
      setDone(res);
      setDlg(null);
      setNote("");
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title={`Approval record · ${a.approval_id}`} right={<Pill color={fg} bg={bg} style={{ fontSize: 12, textTransform: "uppercase", letterSpacing: "0.06em" }}>{shown.status}</Pill>}
      style={shown.status === "pending" ? { boxShadow: `0 0 0 2px ${palette.amber}, 0 10px 28px rgba(232,163,61,0.25)` } : undefined}>
      <dl className="afn-kv" style={{ fontSize: 13.5 }}>
        <dt>Action</dt><dd><code className="afn-mono">{a.tool}</code> · {Array.isArray(a.args.outlet_ids) ? `${(a.args.outlet_ids as string[]).length} outlets` : ""}</dd>
        <dt>Requested</dt><dd>{a.requested_sim_time} by the fraud agent</dd>
        <dt>Reason</dt><dd>{a.reason}</dd>
        <dt>Evidence</dt><dd>{a.evidence.join(", ") || "-"}</dd>
        <dt>Policy</dt><dd className="afn-row afn-wrap" style={{ gap: 4 }}>{a.policy_refs.map((p) => <span key={p} className="afn-tag afn-policy">{p}</span>)}</dd>
        <dt>Decided</dt>
        <dd>
          {shown.status === "pending" ? <b style={{ color: "#8A5A0B" }}>Waiting for a human</b> : (
            <>
              <b>{shown.decided_by}</b> at {shown.decided_sim_time}{" "}
              {shown.actor_kind ? <span className="afn-tag" style={shown.actor_kind === "simulated-officer" ? { background: palette.violetSoft, color: palette.violet } : { background: palette.greenSoft, color: palette.green }}>
                {shown.actor_kind === "simulated-officer" ? "simulated officer (labelled)" : shown.actor_kind}
              </span> : null}
            </>
          )}
        </dd>
        {shown.note ? <><dt>Note</dt><dd>{shown.note}</dd></> : null}
      </dl>
      {shown.status === "pending" ? (
        <div className="afn-row" style={{ marginTop: 16, gap: 10 }}>
          <Tooltip content={why || "Approve the suspension (recorded with your identity in the audit chain)"} relationship="description" withArrow>
            <span><Button appearance="primary" icon={<Checkmark20Regular />} disabled={!canDecide} onClick={() => setDlg("approve")}
              style={canDecide ? { background: palette.green } : undefined}>Approve suspension</Button></span>
          </Tooltip>
          <Tooltip content={why || "Reject: outlets stay active and the case is marked monitor"} relationship="description" withArrow>
            <span><Button icon={<Dismiss20Regular />} disabled={!canDecide} onClick={() => setDlg("reject")}>Reject</Button></span>
          </Tooltip>
          {!canDecide ? <span className="afn-small afn-muted" style={{ flex: 1 }}>{why}</span> : null}
        </div>
      ) : null}
      {done ? <MessageBar intent="success" style={{ marginTop: 12 }}><MessageBarBody>Decision recorded: {done.status} by {done.decided_by}. Written to the audit chain.</MessageBarBody></MessageBar> : null}
      <Dialog open={!!dlg} onOpenChange={(_, d) => { if (!d.open) setDlg(null); }}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{dlg === "approve" ? "Approve suspension" : "Reject suspension"} · {c.case_id}</DialogTitle>
            <DialogContent>
              <p style={{ marginTop: 0 }}>
                {dlg === "approve"
                  ? `Suspend ${c.outlets.length} outlet(s): ${c.outlets.join(", ")}. `
                  : "The outlets stay active; the case is kept under monitoring. "}
                Your name, the time and this note are written to the tamper-evident audit chain.
              </p>
              <Textarea value={note} onChange={(_, d) => setNote(d.value.slice(0, 500))} placeholder="Note for the record (optional)" style={{ width: "100%" }} resize="vertical" />
              {err ? <MessageBar intent="error" style={{ marginTop: 10 }}><MessageBarBody>{err}</MessageBarBody></MessageBar> : null}
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setDlg(null)} disabled={busy}>Cancel</Button>
              <Button appearance="primary" onClick={submit} disabled={busy} style={dlg === "approve" ? { background: palette.green } : { background: palette.red }}>
                {busy ? "Recording..." : dlg === "approve" ? "Confirm approval" : "Confirm rejection"}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </Card>
  );
}

export function FraudPage() {
  const { bundle, snap, focus } = useAfn();
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => { if (focus.caseId) setSel(focus.caseId); }, [focus]);
  const outlets = useMemo(() => outletsById(bundle?.outlets ?? []), [bundle]);

  const lossData = useMemo(() => {
    if (!bundle || !snap) return [];
    return bundle.frames.filter((f) => f.tick <= snap.tick).map((f) => ({
      t: f.sim_time, baseline: f.kpis_cum.baseline.fraud_loss_usd, afn: f.kpis_cum.afn.fraud_loss_usd,
    }));
  }, [bundle, snap]);

  if (!bundle || !snap) return null;
  const cases = snap.cases;
  const richest = cases.reduce<(typeof cases)[number] | null>((best, x) => (!best || x.outlets.length > best.outlets.length ? x : best), null);
  const c = cases.find((x) => x.case_id === sel) ?? richest;
  const approval = c?.approval_id ? snap.approvals.find((a) => a.approval_id === c.approval_id) ?? null : null;
  const fullApproval = c?.approval_id ? bundle.approvals.find((a) => a.approval_id === c.approval_id) : undefined;
  const reqTick = fullApproval?.tick ?? (c ? c.opened_tick + 6 : 0);
  const reveal = c ? Math.max(0.25, Math.min(1, (snap.tick - c.opened_tick + 1) / Math.max(1, reqTick - c.opened_tick + 1))) : 0;
  const inv = c ? snap.decisions.find((d) => d.agent === "fraud" && d.role === "investigator" && d.ref === c.case_id) : undefined;
  const chal = c ? snap.decisions.find((d) => d.agent === "fraud" && d.role === "challenger" && d.ref === c.case_id) : undefined;
  const alerts = snap.events.filter((e) => e.agent === "fraud" || e.type === "suspension" || e.type === "approval_decided" || e.type === "officer_off_shift").slice(-8).reverse();
  const suspTick = snap.events.find((e) => e.type === "suspension")?.tick;
  const k = snap.kpis;

  return (
    <>
      <PageHead title="Fraud" question="Who decides a suspension, and is it explainable? The agent investigates and recommends; compliance decides."
        right={<div className="afn-row afn-wrap" style={{ gap: 8, justifyContent: "flex-end" }}>
          {cases.map((x) => {
            const [fg, bg] = STATUS_STYLE[x.status] ?? STATUS_STYLE.open;
            return (
              <button key={x.case_id} className="afn-chip-btn" onClick={() => setSel(x.case_id)}
                style={x.case_id === c?.case_id ? { borderColor: palette.navy, boxShadow: `inset 0 0 0 1px ${palette.navy}` } : undefined}>
                <ShieldError24Regular style={{ width: 18, height: 18, color: palette.red }} /> {x.case_id}
                <Pill color={fg} bg={bg}>{x.status}</Pill>
              </button>
            );
          })}
        </div>} />
      {!c ? (
        <div className="afn-grid g-main-side">
          <Card title="Cases"><Empty icon={<ShieldError24Regular />}>No fraud case yet at {snap.simTime}. Deterministic signals raise alerts; the investigator opens a case when outlets are linked.</Empty></Card>
          <Card title="Fraud activity">{alerts.length ? alerts.map((e) => <EventRow key={e.seq} ev={e} decisions={snap.decisions} />) : <Empty>Quiet.</Empty>}</Card>
        </div>
      ) : (
        <>
          <div className="afn-grid g-4">
            <Card title="Recommendation">
              <div className="afn-mid" style={{ color: c.recommendation === "suspend" ? palette.red : palette.navy, textTransform: "capitalize" }}>
                {c.recommendation ?? "Investigating..."}
              </div>
              <div className="afn-small afn-muted" style={{ marginTop: 4 }}>{c.outlets.length} outlets · opened {simTime(c.opened_tick)}</div>
            </Card>
            <Card title="Confidence" right={<ProvenanceChip p="MEASURED" small />}>
              <ConfidenceMeter v={c.status === "open" ? null : c.confidence} />
              <div className="afn-small afn-muted" style={{ marginTop: 6 }}>Simulated officer (on shift until 21:00) approves only ≥ 80% with ≥ 2 evidence items; the rest wait for you.</div>
            </Card>
            <Card title="Loss in this case" right={<ProvenanceChip p="SIMULATED" small />}>
              <div className="afn-mid">{fmtUsd(c.loss_usd)}</div>
              <div className="afn-small afn-muted" style={{ marginTop: 4 }}>before suspension</div>
            </Card>
            <Card title="Fraud losses today" right={<ProvenanceChip p="SIMULATED" small />}>
              <div className="afn-row" style={{ alignItems: "baseline", gap: 8 }}>
                <div className="afn-mid" style={{ color: palette.teal }}>{fmtUsd(k?.afn.fraud_loss_usd)}</div>
                <span className="afn-small afn-muted">vs {fmtUsd(k?.baseline.fraud_loss_usd)} baseline</span>
              </div>
            </Card>
          </div>
          <div className="afn-grid g-main-side">
            <div className="afn-map-panel" style={{ minHeight: 470, display: "flex", flexDirection: "column" }}>
              <div className="afn-row" style={{ padding: "16px 20px 0", color: "#fff" }}>
                <div>
                  <div style={{ fontSize: 12, letterSpacing: "0.14em", textTransform: "uppercase", fontWeight: 800, color: palette.redBright }}>Ring graph · {c.case_id}</div>
                  <div style={{ fontSize: 13, color: "rgba(255,255,255,0.7)" }}>Links light up as the investigator finds them.</div>
                </div>
                <div className="afn-spacer" />
                <RingLegend />
              </div>
              <div style={{ flex: 1, padding: 8 }}>
                <RingGraph c={c} reveal={reveal} outlets={outlets} date={bundle.day.date} />
              </div>
            </div>
            <Card title="Evidence and policy" sub="Evidence is collected by tools; policy references are checked against the library.">
              <div className="afn-col" style={{ gap: 8 }}>
                {c.evidence.map((e, i) => (
                  <motion.div key={e.evidence_id} initial={{ opacity: 0, x: 10 }} animate={{ opacity: i / Math.max(1, c.evidence.length) <= reveal ? 1 : 0.3, x: 0 }}
                    style={{ border: `1px solid ${palette.line}`, borderRadius: 12, padding: "10px 12px" }}>
                    <div className="afn-row" style={{ gap: 6 }}>
                      <span className="afn-tag" style={{ background: palette.redSoft, color: palette.red }}>{e.evidence_id}</span>
                      <b style={{ color: palette.navy, fontSize: 13 }}>{humanize(e.kind)}</b>
                    </div>
                    <div style={{ fontSize: 13.5, marginTop: 4 }}>{e.text}</div>
                  </motion.div>
                ))}
              </div>
              <div className="afn-section-label">Policy references</div>
              <div className="afn-row afn-wrap" style={{ gap: 6 }}>{c.policy_refs.map((p) => <span key={p} className="afn-tag afn-policy">{p}</span>)}</div>
            </Card>
          </div>
          <div className="afn-grid g-2">
            <Card title="Investigator" right={<WhyButton decision={inv} />}>
              <div className="afn-row" style={{ gap: 12, alignItems: "flex-start" }}>
                <AgentAvatar agent="fraud" size={38} />
                <div>
                  <div style={{ fontSize: 15.5, lineHeight: 1.5, color: palette.navy }}>{c.investigator_summary || "Investigating..."}</div>
                  {inv ? <div className="afn-small afn-muted" style={{ marginTop: 6 }}>{inv.model} · {inv.tool_calls.length} tool calls · {inv.sim_time}</div> : null}
                </div>
              </div>
            </Card>
            <Card title="Challenger (second opinion)" right={<WhyButton decision={chal} />}>
              <div className="afn-row" style={{ gap: 12, alignItems: "flex-start" }}>
                <span style={{ filter: "grayscale(0.3)" }}><AgentAvatar agent="fraud" size={38} /></span>
                <div>
                  <div style={{ fontSize: 15.5, lineHeight: 1.5, color: palette.navy }}>{c.status === "open" ? "Waiting for the investigator's recommendation." : c.challenger_summary}</div>
                  {chal ? <div className="afn-small afn-muted" style={{ marginTop: 6 }}>{chal.model} · tries to explain the evidence innocently · {chal.sim_time}</div> : null}
                </div>
              </div>
            </Card>
          </div>
          <div className="afn-grid g-2">
            <ApprovalCard a={approval} c={c} />
            <Card title="Fraud losses through the day" sub="Cumulative, baseline vs AFN lane." right={<ProvenanceChip p="SIMULATED" />}>
              <div style={{ height: 250 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={lossData} margin={{ top: 10, right: 16, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="loss-b" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={palette.red} stopOpacity={0.22} /><stop offset="100%" stopColor={palette.red} stopOpacity={0} /></linearGradient>
                      <linearGradient id="loss-a" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={palette.teal} stopOpacity={0.3} /><stop offset="100%" stopColor={palette.teal} stopOpacity={0} /></linearGradient>
                    </defs>
                    <CartesianGrid stroke="#EEF1F5" vertical={false} />
                    <XAxis dataKey="t" tick={{ fontSize: 11, fill: palette.muted }} interval={7} tickLine={false} />
                    <YAxis tickFormatter={(v: number) => fmtUsd(v, { compact: true })} tick={{ fontSize: 11, fill: palette.muted }} width={56} tickLine={false} axisLine={false} />
                    {suspTick != null ? <ReferenceLine x={simTime(suspTick)} stroke={palette.green} strokeDasharray="4 3" label={{ value: "Ring suspended", position: "insideTopLeft", fill: palette.green, fontSize: 11, fontWeight: 700 }} /> : null}
                    {fullApproval && tickOfSimTime(fullApproval.requested_sim_time) != null && fullApproval.tick <= snap.tick ? (
                      <ReferenceLine x={fullApproval.requested_sim_time} stroke={palette.amber} strokeDasharray="2 3" />
                    ) : null}
                    <RTooltip formatter={(v: unknown, n: unknown) => [fmtUsd(Number(v)), n === "afn" ? "AFN" : "Baseline"]} contentStyle={{ borderRadius: 10, fontSize: 12.5 }} />
                    <Legend formatter={(v: string) => (v === "afn" ? "AFN" : "Baseline")} wrapperStyle={{ fontSize: 12 }} />
                    <Area type="monotone" dataKey="baseline" stroke={palette.red} strokeWidth={2} fill="url(#loss-b)" isAnimationActive={false} />
                    <Area type="monotone" dataKey="afn" stroke={palette.teal} strokeWidth={2.5} fill="url(#loss-a)" isAnimationActive={false} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>
        </>
      )}
    </>
  );
}
