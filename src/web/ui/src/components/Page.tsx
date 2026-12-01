import type { ReactNode } from "react";
import { useLive } from "../api";
import { DecisionList } from "./DecisionList";
import { EmptyRun, Num } from "./ui";
import type { Agent, Decision } from "../api";
import { Icon } from "./icons";

export interface Stat {
  label: string; value: number | null | undefined; format: (n: number | null) => string; tone: "without" | "with" | "plain";
  sub?: ReactNode;
}

export function StatCard({ s }: { s: Stat }) {
  return (
    <div className={`stat ${s.tone}`}>
      <div className="stat-label">{s.label}</div>
      <div className="stat-value"><Num value={s.value} format={s.format} /></div>
      <div className="stat-sub">{s.sub ?? " "}</div>
    </div>
  );
}

export function Page({ title, answer, tone = "neutral", stats, children, agent, decisionsTitle, filter, list, needsRun = true }: {
  title: string; answer: ReactNode; tone?: "good" | "warn" | "neutral"; stats?: Stat[]; children: ReactNode;
  agent?: Agent; decisionsTitle?: string; filter?: (d: Decision) => boolean; list?: ReactNode; needsRun?: boolean;
}) {
  const { frame } = useLive();
  const idle = needsRun && !frame;
  return (
    <div className="page">
      <div className="page-head">
        <div className="page-title">
          <h1>{title}</h1>
          {!idle && (
            <p className={`answer ${tone}`}>
              <Icon name={tone === "warn" ? "warn" : "check"} size={20} />
              <span>{answer}</span>
            </p>
          )}
        </div>
        {!idle && stats && <div className="stats">{stats.map((s) => <StatCard key={s.label} s={s} />)}</div>}
      </div>
      {idle ? <EmptyRun /> : (
        <>
          {children}
          {list ?? (agent && <DecisionList agent={agent} title={decisionsTitle} filter={filter} />)}
        </>
      )}
    </div>
  );
}
