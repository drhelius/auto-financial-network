import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AGENT_INFO, CHECKS_OK, get } from "../api";
import type { Check, Decision } from "../api";
import { CHECK_LABEL, CHECK_ORDER, TOOL_LABEL, plain, plainText, verdictOf } from "../util";
import { Icon } from "./icons";
import { AgentIcon, Chip, VerdictChip } from "./ui";
import { useWhy } from "./why";

const MONEY = new Set(["cash", "efloat", "capital", "amount_usd", "cost_usd"]);
const LABELS: Record<string, string> = {
  outlet: "Outlet", town: "Town", type: "Type", side: "Short of", cash: "Cash", efloat: "E-float", capital: "Capital",
  eta_floatout_min: "Runs out in", alert: "Alert", score: "Alert score", application: "Application",
  waiting_hours: "Waiting", conversation: "Conversation", channel: "Channel", language: "Language", message: "Message",
  report: "Report", kind: "Kind", clock: "Time",
};
const SKIP = new Set(["trigger", "reason", "context", "signals", "checks", "notes", "figures", "alert", "application",
  "conversation", "report", "outlets"]);

function value(k: string, v: unknown): string {
  if (typeof v === "number") {
    if (MONEY.has(k)) return `USD ${Math.round(v).toLocaleString("en-US")}`;
    if (k.endsWith("_min")) return `about ${Math.round(v)} min`;
    if (k === "waiting_hours") return v < 1 ? "just arrived" : `${v.toFixed(0)} h`;
    return String(v);
  }
  if (typeof v === "string") return k === "channel" || k === "language" || k === "side" ? plain(v) : v;
  return JSON.stringify(v);
}

function Saw({ d }: { d: Decision }) {
  const saw = d.saw;
  const scalars = Object.entries(saw).filter(([k, v]) => !SKIP.has(k) && v != null && typeof v !== "object");
  const signals: { outlet: string; what: string; at: string }[] = Array.isArray(saw.signals) ? saw.signals : [];
  const history: { outlet: string; what: string; days_ago: number }[] = Array.isArray(saw.history) ? saw.history : [];
  const checks: Record<string, string> | null = saw.checks && typeof saw.checks === "object" ? saw.checks : null;
  const notes: Record<string, string> = saw.notes ?? {};
  const figures = saw.figures ? Object.keys(saw.figures).length : 0;
  return (
    <div className="saw">
      <dl>
        {scalars.map(([k, v]) => <div key={k}><dt>{LABELS[k] ?? plain(k)}</dt><dd>{value(k, v)}</dd></div>)}
      </dl>
      {(saw.context as string[] | undefined)?.map((c) => <p key={c} className="note">{c}</p>)}
      {Array.isArray(saw.outlets) && <p className="note">{saw.outlets.length} outlets in the alert: {saw.outlets.join(", ")}</p>}
      {signals.length > 0 && (
        <ul className="signals">
          {signals.slice(0, 6).map((s, i) => <li key={i}><b>{s.outlet}</b> {plainText(s.what)} <span className="muted">{s.at}</span></li>)}
          {signals.length > 6 && <li className="muted">and {signals.length - 6} more signals</li>}
        </ul>
      )}
      {history.length > 0 && (
        <p className="note">Flagged before: {history.slice(0, 4).map((h) => `${h.outlet} ${h.what} ${h.days_ago === 0 ?
          "earlier today" : h.days_ago === 1 ? "yesterday" : `${h.days_ago} days ago`}`).join("; ")}
          {history.length > 4 ? `; and ${history.length - 4} more` : ""}</p>
      )}
      {checks && (
        <div className="check-chips">
          {Object.entries(checks).map(([k, v]) => (
            <Chip key={k} tone={CHECKS_OK.has(v) ? "good" : "warn"}>{CHECKS_OK.has(v) ? "✓" : "⚠"} {plain(k)}: {plain(v)}</Chip>
          ))}
        </div>
      )}
      {Object.values(notes).map((n) => <p key={n} className="note">{n}</p>)}
      {figures > 0 && <p className="note">{figures} figures computed by code.</p>}
    </div>
  );
}

function Options({ d }: { d: Decision }) {
  const chosen = d.choice?.option_id;
  return (
    <div className="options">
      {d.options.map((o) => (
        <div key={o.id} className={`option ${o.id === chosen ? "chosen" : ""} ${o.feasible ? "" : "infeasible"}`}>
          <b>{o.kind === "van" ? `Cash van${o.from ? ` from ${o.from}` : ""}` : o.kind === "transfer" ? "E-float transfer" : "Wait"}</b>
          <span>{o.amount_usd ? `USD ${Math.round(o.amount_usd)}` : "–"}</span>
          <span>{o.eta_min != null ? `${o.eta_min} min` : "–"}</span>
          <span>cost USD {Number(o.cost_usd).toFixed(2)}</span>
          <span className="option-flags">
            {o.id === chosen && <Chip tone="good">Chosen</Chip>}
            {o.kind !== "wait" && (o.lands_before ? <Chip tone="good">Lands in time</Chip> : <Chip tone="quiet">Too late</Chip>)}
            {!o.feasible && <Chip tone="refused">Not possible</Chip>}
          </span>
          {o.note && <em>{o.note}</em>}
        </div>
      ))}
    </div>
  );
}

function Choice({ d }: { d: Decision }) {
  const c = d.choice ?? {};
  if (d.agent === "fraud" && c.recommendation) {
    const removed: { outlet: string; reason: string }[] = c.removed ?? [];
    return (
      <div className="choice">
        <p>Recommendation: <b>{plain(String(c.recommendation))}</b> {c.keep?.length ?? 0} outlets.</p>
        {removed.map((r) => <p key={r.outlet} className="note">The challenger cleared {r.outlet}: {r.reason}</p>)}
        {(c.counter_arguments as string[] | undefined)?.map((a) => <p key={a} className="note">Counter-argument: {a}</p>)}
      </div>
    );
  }
  if (d.agent === "kyc" && c.action) return <p className="choice">Decision: <b>{plain(String(c.action))}</b>{c.refer_to_fraud ? " and share with Fraud" : ""}.</p>;
  if (d.agent === "support" && c.intent) return <p className="choice">The owner wants: <b>{plain(String(c.intent))}</b>, in <b>{plain(String(c.language))}</b>.</p>;
  if (d.agent === "float" && c.kind) return <p className="choice">Chosen: <b>{c.what ?? plain(String(c.kind))}</b></p>;
  return null;
}

function Gateway({ d }: { d: Decision }) {
  const stepsWithChecks = d.steps.filter((s) => s.checks && s.checks.length);
  if (!stepsWithChecks.length) return <p className="muted">No action needed the gateway.</p>;
  return (
    <div className="gate-steps">
      {stepsWithChecks.map((s, i) => {
        const byName = new Map<string, Check>(s.checks!.map((c) => [c.check, c]));
        const extra = s.checks!.filter((c) => !CHECK_ORDER.includes(c.check));
        const rows = CHECK_ORDER.map((n) => byName.get(n) ?? (n === "limits" ? extra[0] : undefined) ?? { check: n, ok: true, skipped: true } as Check & { skipped?: boolean });
        return (
          <div key={i} className="gate">
            <div className="gate-tool">{TOOL_LABEL[s.tool ?? s.step] ?? (s.step === "gateway" && d.actions[0] ? TOOL_LABEL[d.actions[0].tool] : null) ?? plain(s.step)}</div>
            {rows.map((c) => {
              const skipped = "skipped" in c;
              return (
                <div key={c.check} className={`gate-row ${skipped ? "skip" : c.ok ? "ok" : "fail"}`}>
                  <span className="gate-mark">{skipped ? "·" : c.ok ? "✓" : "✗"}</span>
                  <b>{CHECK_LABEL[c.check] ?? plain(c.check)}</b>
                  {c.rule && <Chip tone="refused">{c.rule}</Chip>}
                  <span className="muted">{skipped ? "not reached" : c.detail ?? ""}</span>
                </div>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

export function WhyDrawer() {
  const [id, open] = useWhy();
  const [d, setD] = useState<Decision | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setD(null);
    setFailed(false);
    if (!id) return;
    let live = true;
    get<Decision>(`/decisions/${encodeURIComponent(id)}`).then((x) => live && setD(x)).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [id]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") open(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (!id) return null;
  const model = d?.usage?.[0];
  const seqs = (d?.actions ?? []).map((a) => a.audit_seq).filter(Boolean);
  return (
    <div className="drawer-wrap">
      <div className="drawer-scrim" onClick={() => open(null)} />
      <aside className="drawer" role="dialog" aria-label="Why did the agent do this?">
        <div className="drawer-head">
          <div>
            <div className="drawer-kicker">Why did the agent do this?</div>
            <h2>{d ? d.headline : failed ? "This decision is no longer available" : "Loading…"}</h2>
          </div>
          <button className="btn ghost close" onClick={() => open(null)} aria-label="Close"><Icon name="close" size={18} /></button>
        </div>
        {d && (
          <ol className="story">
            <li>
              <h4>What the agent saw</h4>
              <div className="who"><AgentIcon agent={d.agent} size={26} /><span>{AGENT_INFO[d.agent].name} agent · {d.clock}</span></div>
              <Saw d={d} />
            </li>
            {d.options.length > 0 && (
              <li>
                <h4>Options priced by code</h4>
                <Options d={d} />
              </li>
            )}
            <li>
              <h4>What the agent chose and why</h4>
              {d.brain === "foundry" && model
                ? <Chip tone="info">Model {model.model} · {model.tokens_in + model.tokens_out} tokens · {Math.round(model.latency_ms)} ms · USD {model.cost_usd.toFixed(4)}</Chip>
                : <Chip tone="warn">{d.fallback_reason ? `Rules fallback: ${d.fallback_reason}` : "Rules, no model"}</Chip>}
              <Choice d={d} />
              {d.reason && <p className="reason">{plainText(d.reason)}</p>}
            </li>
            <li>
              <h4>Gateway checks</h4>
              <Gateway d={d} />
            </li>
            <li>
              <h4>Result</h4>
              {d.actions.length === 0 && <p className="muted">No action was needed.</p>}
              {d.actions.map((a, i) => (
                <div key={i} className="action">
                  <div><b>{TOOL_LABEL[a.tool] ?? plain(a.tool)}</b> <VerdictChip verdict={a.verdict} /></div>
                  <p className="muted">{a.message}{a.rule ? ` (${a.rule})` : ""}</p>
                  {a.by && <p className="note">Decided by {a.by}</p>}
                </div>
              ))}
              {verdictOf(d.actions) === "pending" && <p className="note">Waiting for a compliance officer.</p>}
            </li>
            <li>
              <h4>Audit entry</h4>
              {seqs.length === 0 ? <p className="muted">Nothing was recorded because nothing was done.</p> : (
                <p>Recorded in the tamper-evident chain as {seqs.map((s) => `#${s}`).join(", ")}. <Link to="/trust" onClick={() => open(null)}>See the chain</Link></p>
              )}
            </li>
          </ol>
        )}
        {d && (
          <div className="trail">
            <span className="muted">Workflow</span>
            {d.steps.map((s, i) => <span key={i} className={`trail-step ${s.ok ? "" : "bad"}`}>{plain(s.step)}</span>)}
          </div>
        )}
      </aside>
    </div>
  );
}
