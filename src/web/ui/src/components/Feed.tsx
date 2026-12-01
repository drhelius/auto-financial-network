import { useLive } from "../api";
import type { FeedItem } from "../api";
import { Icon } from "./icons";
import { AgentDot, Chip, VerdictChip } from "./ui";
import { useWhy } from "./why";

const keep = (i: FeedItem) => (i.kind === "decision" ? i.verdict != null : i.kind !== "message" && i.kind !== "application");

export function Feed({ limit = 8 }: { limit?: number }) {
  const { feed } = useLive();
  const [, open] = useWhy();
  const items = feed.filter(keep).slice(-limit).reverse();
  return (
    <div className="feed">
      {items.length === 0 && <p className="muted pad">Waiting for the first decisions.</p>}
      {items.map((i) => (
        <div className={`feed-item sev-${i.severity}`} key={i.id}>
          <span className="row-time">{i.clock}</span>
          {i.agent ? <AgentDot agent={i.agent} /> : <Icon name={i.kind === "alert" ? "warn" : "bolt"} size={14}
            color={i.kind === "alert" ? "var(--red)" : "var(--ink-3)"} />}
          <span className="feed-text">{i.text}</span>
          {i.kind === "alert" ? <Chip tone="refused">Alert</Chip> : i.verdict && <VerdictChip verdict={i.verdict} short />}
          {i.decision_id && <button className="btn why" onClick={() => open(i.decision_id)}>Why?</button>}
        </div>
      ))}
    </div>
  );
}
