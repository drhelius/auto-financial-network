import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, type SimulationLinkDatum, type SimulationNodeDatum } from "d3-force";
import { motion } from "motion/react";
import { useMemo } from "react";
import type { Case, Outlet } from "../../contracts";
import { palette } from "../../shared/theme";

interface N extends SimulationNodeDatum { id: string; kind: "outlet" | "beneficiary" | "device" }
interface L extends SimulationLinkDatum<N> { kind: string; i: number }

const EDGE_COLORS: Record<string, string> = {
  shared_beneficiary: palette.redBright,
  circular_flow: palette.amber,
  same_device: palette.violetBright,
  onboarding_link: "#7FB3FF",
  sim_swap: "#FF9BD0",
};

const W = 640, H = 420;

/** Ring graph laid out with d3-force; edges light up as the investigation progresses (reveal 0-1). */
export function RingGraph({ c, reveal, outlets, date }: { c: Case; reveal: number; outlets: Map<string, Outlet>; date: string }) {
  const layout = useMemo(() => {
    const ids = new Set<string>(c.outlets);
    for (const [a, b] of c.edges) { ids.add(a); ids.add(b); }
    const nodes: N[] = [...ids].map((id) => ({
      id, kind: id.startsWith("OUT-") ? "outlet" : id.startsWith("BEN") ? "beneficiary" : "device",
    }));
    const links: L[] = c.edges.map(([s, t, kind], i) => ({ source: s, target: t, kind, i }));
    const sim = forceSimulation<N>(nodes)
      .force("link", forceLink<N, L>(links).id((d) => d.id).distance((l) => (l.kind === "shared_beneficiary" ? 150 : 110)).strength(0.6))
      .force("charge", forceManyBody().strength(-520))
      .force("center", forceCenter(0, 0))
      .force("collide", forceCollide(34))
      .stop();
    for (let i = 0; i < 400; i++) sim.tick();
    const xs = nodes.map((n) => n.x ?? 0), ys = nodes.map((n) => n.y ?? 0);
    const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    const s = Math.min((W - 120) / Math.max(1, maxX - minX), (H - 110) / Math.max(1, maxY - minY), 1.6);
    const pos = new Map(nodes.map((n) => [n.id, {
      x: W / 2 + ((n.x ?? 0) - (minX + maxX) / 2) * s,
      y: H / 2 + 6 + ((n.y ?? 0) - (minY + maxY) / 2) * s,
    }]));
    return { nodes, links, pos };
  }, [c]);

  // Edge reveal order: strongest signal first.
  const order = ["sim_swap", "structuring", "shared_beneficiary", "circular_flow", "same_device", "onboarding_link"];
  const sorted = [...layout.links].sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind) || a.i - b.i);
  const shown = new Set(sorted.slice(0, Math.ceil(sorted.length * reveal)).map((l) => l.i));
  const visibleNodes = new Set<string>();
  for (const l of layout.links) if (shown.has(l.i)) {
    visibleNodes.add(typeof l.source === "object" ? (l.source as N).id : String(l.source));
    visibleNodes.add(typeof l.target === "object" ? (l.target as N).id : String(l.target));
  }
  if (reveal > 0 && c.outlets.length) visibleNodes.add(c.outlets[0]);
  const simSwap = new Set(c.evidence.filter((e) => e.kind === "sim_swap").flatMap((e) => e.outlets));
  const suspended = c.status === "approved" && c.recommendation === "suspend";
  const cutoff = new Date(`${date}T00:00:00Z`).getTime() - 30 * 86400000;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" height="100%" style={{ display: "block" }}>
      <defs>
        <filter id="ring-glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="6" /></filter>
        <marker id="ring-arrow" viewBox="0 0 10 10" refX="22" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" fill={palette.amber} />
        </marker>
      </defs>
      {layout.links.map((l) => {
        const s = layout.pos.get(typeof l.source === "object" ? (l.source as N).id : String(l.source))!;
        const t = layout.pos.get(typeof l.target === "object" ? (l.target as N).id : String(l.target))!;
        const on = shown.has(l.i);
        const color = EDGE_COLORS[l.kind] ?? "#9FB3C8";
        const curved = l.kind === "circular_flow";
        const d = curved
          ? `M${s.x},${s.y} Q${(s.x + t.x) / 2 + (t.y - s.y) * 0.25},${(s.y + t.y) / 2 - (t.x - s.x) * 0.25} ${t.x},${t.y}`
          : `M${s.x},${s.y} L${t.x},${t.y}`;
        return (
          <g key={l.i}>
            <path d={d} fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth={2} />
            {on ? (
              <>
                <motion.path d={d} fill="none" stroke={color} strokeWidth={7} opacity={0.35} filter="url(#ring-glow)"
                  initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.9 }} />
                <motion.path d={d} fill="none" stroke={color} strokeWidth={2.4} strokeDasharray={curved ? "6 5" : undefined}
                  markerEnd={curved ? "url(#ring-arrow)" : undefined}
                  className={curved ? "afn-flow" : undefined}
                  initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.9 }} />
              </>
            ) : null}
          </g>
        );
      })}
      {layout.nodes.map((n) => {
        const p = layout.pos.get(n.id)!;
        const vis = visibleNodes.has(n.id);
        const o = outlets.get(n.id);
        const isNew = o ? new Date(`${o.onboarded_on}T00:00:00Z`).getTime() >= cutoff : false;
        if (n.kind === "beneficiary") {
          return (
            <motion.g key={n.id} initial={false} animate={{ opacity: vis ? 1 : 0.15, scale: vis ? 1 : 0.7 }} style={{ transformOrigin: `${p.x}px ${p.y}px` }}>
              <circle cx={p.x} cy={p.y} r={34} fill={palette.redBright} opacity={0.18} filter="url(#ring-glow)" />
              <rect x={p.x - 20} y={p.y - 20} width={40} height={40} rx={6} transform={`rotate(45 ${p.x} ${p.y})`} fill={palette.red} stroke="#fff" strokeWidth={2} />
              <text x={p.x} y={p.y + 4} textAnchor="middle" fill="#fff" fontSize={11} fontWeight={800}>{n.id}</text>
              <text x={p.x} y={p.y + 42} textAnchor="middle" fill="rgba(255,255,255,0.75)" fontSize={11}>shared beneficiary</text>
            </motion.g>
          );
        }
        return (
          <motion.g key={n.id} initial={false} animate={{ opacity: vis ? 1 : 0.15 }}>
            {vis ? <circle cx={p.x} cy={p.y} r={26} fill={suspended ? "#7D8799" : palette.violetBright} opacity={0.25} filter="url(#ring-glow)" /> : null}
            <circle cx={p.x} cy={p.y} r={19} fill={suspended ? "#56657A" : "#2A3F5F"} stroke={suspended ? palette.redBright : palette.violetBright} strokeWidth={2.2} />
            {suspended ? <path d={`M${p.x - 7},${p.y - 7} L${p.x + 7},${p.y + 7} M${p.x + 7},${p.y - 7} L${p.x - 7},${p.y + 7}`} stroke={palette.redBright} strokeWidth={2.4} /> : null}
            <text x={p.x} y={p.y + 34} textAnchor="middle" fill="#fff" fontSize={12} fontWeight={700}>{n.id}</text>
            {simSwap.has(n.id) && vis ? (
              <g>
                <rect x={p.x + 10} y={p.y - 30} width={50} height={17} rx={8} fill="#FF9BD0" />
                <text x={p.x + 35} y={p.y - 18} textAnchor="middle" fontSize={10} fontWeight={800} fill={palette.navy}>SIM swap</text>
              </g>
            ) : null}
            {isNew && vis ? (
              <g>
                <rect x={p.x - 60} y={p.y - 30} width={44} height={17} rx={8} fill="#7FB3FF" />
                <text x={p.x - 38} y={p.y - 18} textAnchor="middle" fontSize={10} fontWeight={800} fill={palette.navy}>new</text>
              </g>
            ) : null}
          </motion.g>
        );
      })}
    </svg>
  );
}

export function RingLegend() {
  return (
    <div className="afn-row afn-wrap" style={{ gap: "6px 14px", fontSize: 12, color: "rgba(255,255,255,0.75)" }}>
      {[["Shared beneficiary", EDGE_COLORS.shared_beneficiary], ["Circular flow", EDGE_COLORS.circular_flow], ["Same device", EDGE_COLORS.same_device]].map(([l, c]) => (
        <span key={l} className="afn-row" style={{ gap: 6 }}><span style={{ width: 18, height: 3, background: c, borderRadius: 2 }} />{l}</span>
      ))}
    </div>
  );
}
