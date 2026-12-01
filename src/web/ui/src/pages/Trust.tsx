import { useEffect, useState } from "react";
import { AGENTS, AGENT_INFO, fmt, get, useLive, usePoll } from "../api";
import type { AuditEntry, Evidence, TrustData } from "../api";
import { Icon } from "../components/icons";
import { Page } from "../components/Page";
import { AgentDot, Chip, SectionTitle } from "../components/ui";
import { CHECK_LABEL, CHECK_ORDER, TOOL_LABEL, plain } from "../util";

const RULE_LABEL: Record<string, string> = {
  AUTONOMY_LEVEL: "A person must approve at this autonomy level", OPTION_MISMATCH: "Not one of the options priced by code",
  AMOUNT_NOT_PRICED: "Amount was not priced by code", KILL_SWITCH: "The kill switch is on",
  DUPLICATE: "Already done once", SCOPE: "Outside the agent's own scope", LIMIT: "Over a hard limit",
};
const LEVELS = ["Shadow", "Approve each", "Recommend", "Act within limits", "Autonomous drafts"];

interface Verify { entries: number; ok: boolean; broken_at: number | null; head: string }

function Funnel() {
  const { frame } = useLive();
  const trust = usePoll<TrustData>("/trust", 3000);
  const g = frame?.gateway;
  const total = g ? g.executed + g.pending + g.refused + g.shadow : 0;
  const rows = [
    { name: "Requests checked", n: total, cls: "all" },
    { name: "Carried out", n: g?.executed ?? 0, cls: "executed" },
    { name: "Held for a person", n: g?.pending ?? 0, cls: "pending" },
    { name: "Refused by a rule", n: g?.refused ?? 0, cls: "refused" },
    { name: "Logged, not executed (shadow)", n: g?.shadow ?? 0, cls: "shadow" },
  ];
  const rules = Object.entries(trust?.rules ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 3);
  return (
    <div className="funnel">
      {rows.map((r) => (
        <div className="funnel-row" key={r.name}>
          <span className="funnel-name">{r.name}</span>
          <span className="funnel-track"><i className={r.cls} style={{ width: `${total ? Math.max(r.n ? 1.5 : 0, (r.n / total) * 100) : 0}%` }} /></span>
          <b className="funnel-n">{fmt.int(r.n)}</b>
        </div>
      ))}
      {rules.length > 0 && (
        <div className="rule-list">
          <span className="muted">Rules that held or stopped actions</span>
          {rules.map(([rule, n]) => (
            <span key={rule} className="rule"><b>{n}</b> {RULE_LABEL[rule] ?? plain(rule)}</span>
          ))}
        </div>
      )}
    </div>
  );
}

function Pipeline() {
  return (
    <div className="pipeline">
      {CHECK_ORDER.map((c, i) => (
        <div className="pipe-step" key={c}>
          <span className="pipe-n">{i + 1}</span>
          <b>{CHECK_LABEL[c]}</b>
        </div>
      ))}
    </div>
  );
}

function Chain({ verify, onVerify, busy }: { verify: Verify | null; onVerify: () => void; busy: boolean }) {
  const entries = usePoll<AuditEntry[]>("/audit?limit=5", 3000) ?? [];
  const blocks = [...entries].reverse();
  return (
    <section className="card pad-card">
      <SectionTitle right={<button className="btn" onClick={onVerify} disabled={busy}>{busy ? "Checking…" : "Verify the chain"}</button>}>
        Audit chain
      </SectionTitle>
      <div className="chain">
        {blocks.length === 0 && <p className="muted">No entry yet.</p>}
        {blocks.map((e, i) => (
          <div className="chain-item" key={e.seq}>
            <div className="block">
              <b>#{e.seq}</b>
              <span>{TOOL_LABEL[e.tool] ?? plain(e.tool)}</span>
              <span className={`mini ${e.verdict}`}>{e.verdict}</span>
              <code>{e.hash.slice(0, 8)}</code>
            </div>
            {i < blocks.length - 1 && <span className="link"><Icon name="link" size={14} /></span>}
          </div>
        ))}
      </div>
      {verify && (
        <p className={`verify ${verify.ok ? "ok" : "bad"}`}>
          <Icon name={verify.ok ? "check" : "cross"} size={18} />
          {verify.ok ? `${fmt.int(verify.entries)} entries verified. Each one is sealed to the one before.` : `The chain breaks at entry #${verify.broken_at}.`}
        </p>
      )}
    </section>
  );
}

function Controls() {
  const { state } = useLive();
  const c = state?.controls;
  const ceilings = { float: 3, fraud: 2, kyc: 3, support: 3, reporting: 4 } as const;
  return (
    <section className="card pad-card">
      <SectionTitle right={<Chip tone={c?.kill_switch ? "refused" : "good"}>{c?.kill_switch ? "Kill switch ON" : "Kill switch off"}</Chip>}>
        Who is allowed to do what
      </SectionTitle>
      <div className="ladder">
        <div className="ladder-head"><span />{[0, 1, 2, 3, 4].map((l) => <span key={l} title={LEVELS[l]}>L{l}</span>)}</div>
        {AGENTS.map((a) => (
          <div className="ladder-row" key={a}>
            <span className="ladder-name"><AgentDot agent={a} />{AGENT_INFO[a].name}</span>
            {[0, 1, 2, 3, 4].map((l) => {
              const cur = c?.levels[a];
              return <i key={l} className={`rung ${l === cur ? "on" : ""} ${l > ceilings[a] ? "above" : ""}`}
                style={l === cur ? { background: AGENT_INFO[a].color } : undefined} />;
            })}
          </div>
        ))}
        <div className="ladder-legend muted">L0 Shadow · L1 Approve each · L2 Recommend · L3 Act within limits · L4 Autonomous drafts</div>
      </div>
    </section>
  );
}

function Cost() {
  const { frame } = useLive();
  const evals = usePoll<{ available: boolean }>("/evals", 15000);
  const cost = frame?.model_cost ?? 0;
  const decisions = frame ? Object.values(frame.agents).reduce((s, a) => s + (a.model_decisions ?? 0), 0) : 0;
  const saved = frame ? frame.lanes.baseline.failed - frame.lanes.afn.failed : 0;
  const usd = (n: number) => (n === 0 ? "$0" : `$${n.toFixed(n < 1 ? 4 : 2)}`);
  return (
    <section className="card pad-card">
      <SectionTitle>What the models cost</SectionTitle>
      <div className="cost-grid">
        <div><span className="cost-n">{usd(cost)}</span><span className="muted">model cost today</span></div>
        <div><span className="cost-n">{decisions ? usd(cost / decisions) : "–"}</span><span className="muted">per model decision</span></div>
        <div><span className="cost-n">{saved > 0 ? usd(cost / saved) : "–"}</span><span className="muted">per customer served who would have been turned away</span></div>
      </div>
      {cost === 0 && <p className="muted note-line">No model has been called in this environment, so the agents run on rules.</p>}
      {evals && !evals.available && <p className="muted note-line">Model evaluation results: not run yet, so no quality score is claimed.</p>}
    </section>
  );
}

function Fairness() {
  const ev = usePoll<Evidence>("/evidence", 15000);
  const groups: { dim: string; items: { key: string; label: string; served: number | null }[] }[] = [];
  if (ev?.available && ev.days) {
    const live = ev.days.filter((d) => d.phase === "live");
    const rate = (key: string) => {
      let att = 0;
      let fail = 0;
      live.forEach((d) => { const f = d.lanes.afn?.fair?.[key]; if (f) { att += f.attempted; fail += f.failed; } });
      return att ? 1 - fail / att : null;
    };
    groups.push({ dim: "Gender of the outlet owner", items: [{ key: "gender:F", label: "Women" }, { key: "gender:M", label: "Men" }].map((i) => ({ ...i, served: rate(i.key) })) });
    groups.push({ dim: "Where the outlet is", items: [{ key: "region:rural", label: "Rural" }, { key: "region:urban", label: "Urban" }].map((i) => ({ ...i, served: rate(i.key) })) });
  }
  return (
    <section className="card pad-card">
      <SectionTitle>Is service fair?</SectionTitle>
      {groups.length === 0 && <p className="muted">Fairness is measured over the 61-day twin run, which is not available yet.</p>}
      {groups.map((g) => {
        const vals = g.items.map((i) => i.served).filter((v): v is number => v != null);
        const best = Math.max(...vals);
        const ratio = vals.length === 2 ? Math.min(...vals) / best : null;
        return (
          <div className="fair" key={g.dim}>
            <div className="fair-head"><b>{g.dim}</b>
              {ratio != null && <Chip tone={ratio >= 0.8 ? "good" : "refused"}>{ratio.toFixed(2)} of the best group {ratio >= 0.8 ? "· passes" : "· fails"} the four-fifths rule</Chip>}
            </div>
            {g.items.map((i) => (
              <div className="fair-row" key={i.key}>
                <span>{i.label}</span>
                <span className="fair-track"><i style={{ width: `${(i.served ?? 0) * 100}%` }} /><u style={{ left: `${best * 80}%` }} /></span>
                <b>{fmt.pct(i.served, 1)} served</b>
              </div>
            ))}
          </div>
        );
      })}
      <p className="muted note-line">The line marks four fifths of the best group. In the twin, owner gender is random, so this tests the machinery, not real behaviour.</p>
    </section>
  );
}

export function Trust() {
  const { frame } = useLive();
  const [verify, setVerify] = useState<Verify | null>(null);
  const [busy, setBusy] = useState(false);
  const run = () => {
    setBusy(true);
    get<Verify>("/audit/verify").then(setVerify).catch(() => setVerify(null)).finally(() => setBusy(false));
  };
  useEffect(run, []);
  const g = frame?.gateway;
  const total = g ? g.executed + g.pending + g.refused + g.shadow : 0;
  const answer = verify == null ? "Every action goes through the same seven checks"
    : verify.ok ? `Yes: every action passes seven checks, and ${fmt.int(verify.entries)} audit entries verify`
      : "The audit chain does not verify. Stop and investigate";
  return (
    <Page title="Can we trust every action?" answer={answer} tone={verify && !verify.ok ? "warn" : "good"} needsRun={false}
      stats={[
        { label: "Actions checked today", value: total, format: fmt.int, tone: "plain" },
        { label: "Held or refused", value: g ? g.pending + g.refused : 0, format: fmt.int, tone: "with",
          sub: g ? `${g.refused} refused · ${g.pending} held for a person` : undefined },
        { label: "Audit entries sealed", value: verify?.entries, format: fmt.int, tone: "plain" },
      ]}>
      <section className="card hero hero-trust">
        <SectionTitle>Every request an agent makes goes through the Policy Gateway</SectionTitle>
        {frame ? <Funnel /> : <p className="muted pad">Start a day to see the gateway at work.</p>}
        <Pipeline />
      </section>
      <div className="grid-2">
        <Chain verify={verify} onVerify={run} busy={busy} />
        <Controls />
        <Cost />
        <Fairness />
      </div>
    </Page>
  );
}
