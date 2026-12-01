import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { AGENT_INFO } from "../api";
import type { Agent } from "../api";
import { useLive } from "../api";
import { useCountUp, VERDICT_LABEL } from "../util";
import { Icon, Logo } from "./icons";

export function Chip({ tone, children, title }: { tone?: string; children: ReactNode; title?: string }) {
  return <span className={`chip ${tone ?? ""}`} title={title}>{children}</span>;
}

const SHORT: Record<string, string> = { pending: "Waiting" };

export function VerdictChip({ verdict, short }: { verdict: string | null; short?: boolean }) {
  if (!verdict) return <Chip tone="quiet">No action needed</Chip>;
  return <Chip tone={verdict}>{(short && SHORT[verdict]) || VERDICT_LABEL[verdict] || verdict}</Chip>;
}

export function Num({ value, format }: { value: number | null | undefined; format: (n: number | null) => string }) {
  const v = useCountUp(value);
  return <>{format(v)}</>;
}

export function AgentDot({ agent, size = 10 }: { agent: Agent | null; size?: number }) {
  const color = agent ? AGENT_INFO[agent].color : "var(--ink-3)";
  return <span className="agent-dot" style={{ background: color, width: size, height: size }} />;
}

export function AgentIcon({ agent, size = 34 }: { agent: Agent; size?: number }) {
  const color = AGENT_INFO[agent].color;
  return (
    <span className="agent-icon" style={{ width: size, height: size, background: `color-mix(in srgb, ${color} 14%, white)`, color }}>
      <Icon name={agent} size={Math.round(size * 0.56)} />
    </span>
  );
}

export function EmptyRun({ title }: { title?: string }) {
  const { me } = useLive();
  return (
    <div className="empty card">
      <Logo size={56} />
      <h2>{title ?? "No day is running yet"}</h2>
      <p>The network is quiet. A simulated payday has not started.</p>
      {me?.role === "operator"
        ? <Link className="btn primary" to="/studio">Start a day in the Studio</Link>
        : <p className="muted">The presenter will start a day shortly.</p>}
    </div>
  );
}

export function SectionTitle({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return <div className="section-title"><h3>{children}</h3>{right}</div>;
}
