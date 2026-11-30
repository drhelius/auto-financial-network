import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { AGENT_NAMES, BRIEF_LEVEL, type AgentName } from "../../contracts";
import { AgentAvatar } from "../../shared/AgentAvatar";
import { AGENT_META, LEVEL_TEXT } from "../../shared/agents";
import { fmtUsd } from "../../shared/format";
import { agentColors, palette } from "../../shared/theme";
import { agentStats } from "../state/derive";
import { useAfn } from "../state/store";
import { WhyButton } from "./ui";

export function AgentCards() {
  const { snap, control, pendingApprovals, mode } = useAfn();
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(1200);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);

  const handoffs = useMemo(() => {
    if (!snap) return { recent: [] as { key: number; from: AgentName; to: AgentName }[], totals: new Map<string, number>() };
    const totals = new Map<string, number>();
    const recent: { key: number; from: AgentName; to: AgentName }[] = [];
    for (const e of snap.events) {
      const f = e.data.handoff_from as AgentName | undefined;
      const t = e.data.handoff_to as AgentName | undefined;
      if (!f || !t || !AGENT_NAMES.includes(f) || !AGENT_NAMES.includes(t)) continue;
      const k = `${f}>${t}`;
      totals.set(k, (totals.get(k) ?? 0) + 1);
      if (e.tick >= snap.tick - 2) recent.push({ key: e.seq, from: f, to: t });
    }
    return { recent: recent.slice(-4), totals };
  }, [snap]);

  if (!snap) return null;
  const gap = 18;
  const cw = (w - gap * 4) / 5;
  const cx = (a: AgentName) => AGENT_NAMES.indexOf(a) * (cw + gap) + cw / 2;
  const arc = (f: AgentName, t: AgentName, lift: number) => {
    const x1 = cx(f), x2 = cx(t);
    const dir = x2 > x1 ? 1 : -1;
    const y = 64;
    return `M${x1 + dir * 18},${y} C${x1 + dir * 30},${y - lift} ${x2 - dir * 30},${y - lift} ${x2 - dir * 18},${y}`;
  };

  return (
    <div ref={ref} className="afn-agents" style={{ paddingTop: 64 }}>
      <svg className="afn-handoff-layer" style={{ top: 0, height: 70 }} width={w} height={70}>
        <defs>
          {AGENT_NAMES.map((a) => (
            <marker key={a} id={`arrow-${a}`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" fill={agentColors[a]} />
            </marker>
          ))}
        </defs>
        {[...handoffs.totals.entries()].map(([k, n]) => {
          const [f, t] = k.split(">") as [AgentName, AgentName];
          const lift = 20 + Math.abs(AGENT_NAMES.indexOf(t) - AGENT_NAMES.indexOf(f)) * 9;
          const mx = (cx(f) + cx(t)) / 2;
          return (
            <g key={k} opacity={0.5}>
              <path d={arc(f, t, lift)} fill="none" stroke={agentColors[f]} strokeWidth={1.4} strokeDasharray="3 4" markerEnd={`url(#arrow-${f})`} />
              <g transform={`translate(${mx}, ${64 - lift * 0.75})`}>
                <rect x={-13} y={-9} width={26} height={16} rx={8} fill="#fff" stroke={agentColors[f]} strokeWidth={1} />
                <text textAnchor="middle" y={3} fontSize={10.5} fontWeight={800} fill={agentColors[f]}>{n}</text>
              </g>
            </g>
          );
        })}
        <AnimatePresence>
          {handoffs.recent.map((h) => {
            const lift = 26 + Math.abs(AGENT_NAMES.indexOf(h.to) - AGENT_NAMES.indexOf(h.from)) * 9;
            return (
              <motion.path key={h.key} d={arc(h.from, h.to, lift)} fill="none" stroke={agentColors[h.from]} strokeWidth={3.2}
                strokeLinecap="round" markerEnd={`url(#arrow-${h.from})`}
                initial={{ pathLength: 0, opacity: 1 }} animate={{ pathLength: 1, opacity: 1 }} exit={{ opacity: 0 }}
                transition={{ duration: 0.8, ease: "easeOut" }} />
            );
          })}
        </AnimatePresence>
      </svg>
      <div className="afn-row afn-small afn-muted" style={{ position: "absolute", top: 0, left: 0, gap: 6, fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase", fontSize: 11.5 }}>
        Five agents · handoffs today
      </div>
      <div className="afn-grid g-5" style={{ gap }}>
        {AGENT_NAMES.map((a, i) => {
          const st = agentStats(snap, a);
          const meta = AGENT_META[a];
          const level = control?.autonomy?.[a] ?? BRIEF_LEVEL[a];
          const pend = mode === "api"
            ? pendingApprovals.filter((p) => p.agent === a).length
            : snap.approvals.filter((p) => p.agent === a && p.status === "pending").length;
          let status: { text: string; color: string } = { text: "Monitoring", color: palette.green };
          if (control?.kill_switch) status = { text: "Blocked by kill switch", color: palette.red };
          else if (st.activeNow) status = { text: "Acting now", color: agentColors[a] };
          else if (pend) status = { text: `Awaiting approval (${pend})`, color: palette.amber };
          return (
            <motion.section key={a} className="afn-card afn-agent-card" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.06 }} style={{ borderTop: `4px solid ${agentColors[a]}` }}>
              <div className="afn-row" style={{ gap: 10 }}>
                <AgentAvatar agent={a} size={40} active={st.activeNow} />
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 800, color: palette.navy, fontSize: 15, lineHeight: 1.15 }}>{meta.label}</div>
                  <div className="afn-small afn-muted">{LEVEL_TEXT[level] ?? meta.levelLabel}{level === 0 ? " (shadow)" : ""}</div>
                </div>
              </div>
              <span className="afn-agent-status" style={{ color: status.color }}>
                <span className="afn-dot" style={{ background: status.color, boxShadow: st.activeNow ? `0 0 0 4px ${status.color}33` : undefined }} />
                {status.text}
              </span>
              <div className="afn-agent-counts">
                <div><b>{st.decisions}</b><span>decisions</span></div>
                <div><b style={{ color: palette.green }}>{st.executed}</b><span>executed</span></div>
                <div><b style={{ color: st.denied ? palette.red : undefined }}>{st.denied}</b><span>denied</span></div>
              </div>
              <div style={{ fontSize: 13, minHeight: 36, lineHeight: 1.35, color: palette.ink }}>
                <AnimatePresence mode="wait">
                  <motion.div key={st.last?.seq ?? "none"} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
                    {st.last ? <><b className="afn-muted" style={{ fontWeight: 700 }}>{st.last.sim_time}</b> {st.last.text}</> : <span className="afn-muted">{meta.role}</span>}
                  </motion.div>
                </AnimatePresence>
              </div>
              <div className="afn-row" style={{ marginTop: "auto" }}>
                <span className="afn-small afn-muted">model cost {fmtUsd(st.cost, { cents: true })}</span>
                <div className="afn-spacer" />
                <WhyButton decision={st.lastDecision} />
              </div>
            </motion.section>
          );
        })}
      </div>
    </div>
  );
}
