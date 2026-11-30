import {
  CheckmarkCircle16Filled, DismissCircle16Filled, Info16Regular, Lightbulb16Regular, Warning16Filled,
} from "@fluentui/react-icons";
import type { CSSProperties, ReactNode } from "react";
import type { DecisionRecord, Event as AfnEvent } from "../../contracts";
import { AgentAvatar } from "../../shared/AgentAvatar";
import { palette } from "../../shared/theme";
import { decisionForEvent } from "../state/derive";
import { useAfn } from "../state/store";

export function Card({
  title, sub, right, children, style, className = "", flush = false,
}: {
  title?: ReactNode; sub?: ReactNode; right?: ReactNode; children?: ReactNode; style?: CSSProperties; className?: string;
  flush?: boolean;
}) {
  return (
    <section className={`afn-card ${flush ? "flush" : ""} ${className}`} style={style}>
      {title || right ? (
        <div className="afn-card-head" style={flush ? { padding: "16px 20px 0" } : undefined}>
          <div style={{ minWidth: 0 }}>
            {title ? <div className="afn-card-title">{title}</div> : null}
            {sub ? <div className="afn-card-sub">{sub}</div> : null}
          </div>
          <div className="afn-spacer" />
          {right}
        </div>
      ) : null}
      {children}
    </section>
  );
}

export function PageHead({ title, question, right }: { title: string; question: string; right?: ReactNode }) {
  return (
    <div className="afn-page-head">
      <div>
        <h1 className="afn-h1">{title}</h1>
        <p>{question}</p>
      </div>
      <div className="afn-spacer" />
      {right}
    </div>
  );
}

export function Empty({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="afn-empty">
      {icon ?? <Info16Regular />}
      <div>{children}</div>
    </div>
  );
}

export function WhyButton({ decision, dark = false }: { decision: DecisionRecord | null | undefined; dark?: boolean }) {
  const { openDecision } = useAfn();
  if (!decision) return null;
  return (
    <button className={`afn-why ${dark ? "dark" : ""}`} onClick={() => openDecision(decision)} title="Open the decision record">
      <Lightbulb16Regular /> Why?
    </button>
  );
}

export function MetBadge({ met, label }: { met: boolean | null; label?: string }) {
  if (met == null) return <span className="afn-met na">{label ?? "n/a"}</span>;
  return (
    <span className={`afn-met ${met ? "yes" : "no"}`}>
      {met ? <CheckmarkCircle16Filled /> : <DismissCircle16Filled />}
      {label ?? (met ? "Target met" : "Target missed")}
    </span>
  );
}

export const SEVERITY_COLOR: Record<string, string> = {
  info: palette.teal, warn: palette.amber, alert: palette.red, success: palette.green,
};

export function SeverityIcon({ s }: { s: string }) {
  const c = SEVERITY_COLOR[s] ?? palette.muted;
  if (s === "alert") return <DismissCircle16Filled style={{ color: c }} />;
  if (s === "warn") return <Warning16Filled style={{ color: c }} />;
  if (s === "success") return <CheckmarkCircle16Filled style={{ color: c }} />;
  return <Info16Regular style={{ color: c }} />;
}

/** One event row with the agent avatar, time, text and a "Why?" when a decision record exists. */
export function EventRow({ ev, decisions, dark = false }: { ev: AfnEvent; decisions: DecisionRecord[]; dark?: boolean }) {
  const d = decisionForEvent(ev, decisions);
  const denied = ev.type === "gateway_denied";
  return (
    <div className={dark ? "afn-ticker-item" : "afn-feed-item"}>
      <span className="afn-feed-time" style={dark ? { color: "rgba(255,255,255,0.55)" } : undefined}>{ev.sim_time}</span>
      {ev.agent ? <AgentAvatar agent={ev.agent} size={26} /> : (
        <span style={{ width: 26, height: 26, display: "inline-flex", alignItems: "center", justifyContent: "center" }}>
          <SeverityIcon s={ev.severity} />
        </span>
      )}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: 13.5, lineHeight: 1.35, color: denied ? (dark ? "#FF9B90" : palette.red) : undefined, fontWeight: denied ? 700 : 500 }}>
          {ev.text}
        </div>
        {typeof ev.data.rule_id === "string" ? (
          <span className="afn-tag" style={{ marginTop: 4, background: dark ? "rgba(255,111,97,0.2)" : palette.redSoft, color: dark ? "#FF9B90" : palette.red }}>
            {ev.data.rule_id}
          </span>
        ) : null}
        {ev.lane === "baseline" ? <span className="afn-tag" style={{ marginTop: 4 }}>baseline lane</span> : null}
      </div>
      <WhyButton decision={d} dark={dark} />
    </div>
  );
}

export function Bar({ value, max, color, height = 8 }: { value: number; max: number; color: string; height?: number }) {
  const w = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  return (
    <div className="afn-kpi-bar" style={{ height }}>
      <div style={{ width: `${w}%`, background: color }} />
    </div>
  );
}
