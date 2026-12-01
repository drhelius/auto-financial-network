import { AGENT_INFO, usePoll } from "../api";
import type { Agent, Decision } from "../api";
import { verdictOf } from "../util";
import { AgentDot, SectionTitle, VerdictChip } from "./ui";
import { useWhy } from "./why";

export function DecisionList({ agent, title, filter, limit = 6 }: {
  agent: Agent; title?: string; filter?: (d: Decision) => boolean; limit?: number;
}) {
  const all = usePoll<Decision[]>(`/decisions?agent=${agent}&limit=60`, 2000);
  const [, open] = useWhy();
  const rows = (all ?? []).filter(filter ?? (() => true)).slice(0, limit);
  return (
    <section className="card list-card">
      <SectionTitle>{title ?? `Latest ${AGENT_INFO[agent].name} decisions`}</SectionTitle>
      {all && rows.length === 0 && <p className="muted pad">Nothing decided yet today.</p>}
      {rows.map((d) => (
        <div className="row" key={d.id}>
          <span className="row-time">{d.clock}</span>
          <AgentDot agent={d.agent} />
          <span className="row-text">{d.headline}</span>
          <VerdictChip verdict={verdictOf(d.actions)} />
          <button className="btn why" onClick={() => open(d.id)}>Why?</button>
        </div>
      ))}
    </section>
  );
}
