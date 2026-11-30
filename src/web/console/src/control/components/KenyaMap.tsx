import { motion } from "motion/react";
import { useId, useMemo, useState } from "react";
import type { DayBundle, Event as AfnEvent } from "../../contracts";
import { fmtPct } from "../../shared/format";
import { outletStateColors, palette } from "../../shared/theme";
import { outletFromText, type Snapshot } from "../state/derive";
import { KENYA, LAKE_TURKANA, LAKE_VICTORIA, pathOf, project, SCALE, type Bounds } from "./kenya";

interface Props {
  bundle: DayBundle;
  snap: Snapshot;
  bounds: Bounds;
  selected?: string | null;
  onSelect?: (outletId: string) => void;
  highlight?: Set<string>;
  showTrails?: boolean;
  arcWindow?: number;
  tickMs?: number;
  height?: number | string;
}

const STATE_LABEL: Record<string, string> = {
  ok: "OK", low: "Low float", floatout: "Float-out", watch: "Fraud watch", suspended: "Suspended", recovered: "Recovered",
};

function arcPath(x1: number, y1: number, x2: number, y2: number, bend = 0.25): string {
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
  const dx = x2 - x1, dy = y2 - y1;
  const cx = mx - dy * bend, cy = my + dx * bend - Math.hypot(dx, dy) * 0.15;
  return `M${x1.toFixed(1)},${y1.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}`;
}

export function KenyaMap({
  bundle, snap, bounds, selected, onSelect, highlight, showTrails = false, arcWindow = 1, tickMs = 1000, height = "100%",
}: Props) {
  const uid = useId().replace(/:/g, "");
  const [hover, setHover] = useState<string | null>(null);
  const W = (bounds.lon1 - bounds.lon0) * SCALE;
  const H = (bounds.lat0 - bounds.lat1) * SCALE;
  const r = Math.max(4.2, W * 0.0062);

  const geo = useMemo(() => ({
    kenya: pathOf(bounds, KENYA),
    turkana: pathOf(bounds, LAKE_TURKANA),
    victoria: pathOf(bounds, LAKE_VICTORIA),
  }), [bounds]);

  const pos = useMemo(() => {
    const m = new Map<string, [number, number]>();
    for (const o of bundle.outlets) m.set(o.outlet_id, project(bounds, o.lon, o.lat));
    for (const s of bundle.super_agents) m.set(s.super_agent_id, project(bounds, s.lon, s.lat));
    return m;
  }, [bundle.outlets, bundle.super_agents, bounds]);

  const outletSa = useMemo(() => new Map(bundle.outlets.map((o) => [o.outlet_id, o.super_agent_id])), [bundle.outlets]);

  // Movement arcs for recent transfers and van dispatches.
  const arcs = useMemo(() => {
    const out: { key: number; d: string; color: string; kind: string; to: [number, number] }[] = [];
    const recent = snap.events.filter((e) => e.lane === "afn" && e.tick > snap.tick - arcWindow - 0.5);
    for (const e of recent) {
      if (e.type !== "transfer" && e.type !== "van_dispatched") continue;
      const outlet = e.type === "transfer" ? (e.ref ?? outletFromText(e.text)) : outletFromText(e.text);
      if (!outlet) continue;
      const src = (typeof e.data.source === "string" && e.data.source) || outletSa.get(outlet);
      const a = src ? pos.get(src) : undefined;
      const b = pos.get(outlet);
      if (!a || !b) continue;
      out.push({
        key: e.seq,
        d: arcPath(a[0], a[1], b[0], b[1]),
        color: e.type === "transfer" ? palette.tealBright : palette.amber,
        kind: e.type,
        to: b,
      });
    }
    return out;
  }, [snap.events, snap.tick, arcWindow, pos, outletSa]);

  const marks = useMemo(() => {
    const out: { key: number; at: [number, number]; ev: AfnEvent }[] = [];
    for (const e of snap.events) {
      if (e.tick < snap.tick - 2) continue;
      if (e.type !== "hold" && e.type !== "fraud_alert" && e.type !== "gateway_denied") continue;
      const id = e.ref && pos.has(e.ref) ? e.ref : outletFromText(e.text);
      const at = id ? pos.get(id) : undefined;
      if (at) out.push({ key: e.seq, at, ev: e });
    }
    return out;
  }, [snap.events, snap.tick, pos]);

  const trails = useMemo(() => {
    if (!showTrails) return [];
    const byVan = new Map<string, [number, number][]>();
    for (const f of bundle.frames) {
      if (f.tick > snap.tick || f.tick < snap.tick - 10) continue;
      for (const [id, lat, lon] of f.vans) {
        const p = project(bounds, lon, lat);
        const arr = byVan.get(id) ?? [];
        const last = arr[arr.length - 1];
        if (!last || Math.hypot(last[0] - p[0], last[1] - p[1]) > 0.5) arr.push(p);
        byVan.set(id, arr);
      }
    }
    return [...byVan.entries()].filter(([, pts]) => pts.length > 1);
  }, [showTrails, bundle.frames, snap.tick, bounds]);

  const hovered = hover ? bundle.outlets.find((o) => o.outlet_id === hover) : null;
  const hoveredState = hover ? snap.outletState.get(hover) : null;
  const hp = hover ? pos.get(hover) : null;

  return (
    <div style={{ position: "relative", width: "100%", height }}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height="100%" preserveAspectRatio="xMidYMid meet" style={{ display: "block" }}>
        <defs>
          <filter id={`glow-${uid}`} x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation={r * 0.9} />
          </filter>
          <linearGradient id={`land-${uid}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#1F3858" />
            <stop offset="100%" stopColor="#182C46" />
          </linearGradient>
          <radialGradient id={`sa-${uid}`} cx="50%" cy="40%" r="60%">
            <stop offset="0%" stopColor="#7CF0E2" />
            <stop offset="100%" stopColor={palette.teal} />
          </radialGradient>
          <pattern id={`grid-${uid}`} width={SCALE / 2} height={SCALE / 2} patternUnits="userSpaceOnUse">
            <circle cx={1} cy={1} r={0.9} fill="rgba(255,255,255,0.07)" />
          </pattern>
        </defs>
        <rect x={0} y={0} width={W} height={H} fill={`url(#grid-${uid})`} />
        <path d={geo.kenya} fill={`url(#land-${uid})`} stroke="rgba(60,207,192,0.55)" strokeWidth={2.2} strokeLinejoin="round" />
        <path d={geo.kenya} fill="none" stroke="rgba(60,207,192,0.18)" strokeWidth={9} strokeLinejoin="round" />
        <path d={geo.turkana} fill="#0E1D30" stroke="rgba(120,170,220,0.35)" strokeWidth={1} />
        <path d={geo.victoria} fill="#0E1D30" stroke="rgba(120,170,220,0.35)" strokeWidth={1} />
        {(() => {
          const [x, y] = project(bounds, 40.4, -3.6);
          return x < W && y < H ? (
            <text x={x} y={y} fill="rgba(255,255,255,0.22)" fontSize={W * 0.017} fontStyle="italic" letterSpacing={3}>Indian Ocean</text>
          ) : null;
        })()}

        {/* outlet links to super-agents */}
        <g>
          {bundle.outlets.map((o) => {
            const a = pos.get(o.outlet_id)!;
            const b = pos.get(o.super_agent_id);
            if (!b) return null;
            const st = snap.outletState.get(o.outlet_id)?.state ?? "ok";
            const hot = st === "low" || st === "floatout";
            return (
              <line key={o.outlet_id} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]}
                stroke={hot ? "rgba(232,163,61,0.32)" : "rgba(60,207,192,0.10)"} strokeWidth={hot ? 1.3 : 0.9} />
            );
          })}
        </g>

        {/* town labels */}
        {bundle.towns.map((t) => {
          const [x, y] = project(bounds, t.lon, t.lat);
          if (x < 0 || y < 0 || x > W || y > H) return null;
          return (
            <text key={t.town_id} x={x + r * 3} y={y - r * 2.4} fill="rgba(255,255,255,0.62)" fontSize={Math.max(11, W * 0.016)}
              fontWeight={600} letterSpacing={1.2} style={{ textTransform: "uppercase", pointerEvents: "none" }}>
              {t.name}
            </text>
          );
        })}

        {/* van trails */}
        {trails.map(([id, pts]) => (
          <polyline key={id} points={pts.map((p) => p.join(",")).join(" ")} fill="none" stroke="rgba(232,163,61,0.7)"
            strokeWidth={2} strokeDasharray="5 5" strokeLinecap="round" />
        ))}

        {/* glow halos */}
        <g filter={`url(#glow-${uid})`} style={{ pointerEvents: "none" }}>
          {bundle.outlets.map((o) => {
            const st = snap.outletState.get(o.outlet_id)?.state ?? "ok";
            const [x, y] = pos.get(o.outlet_id)!;
            const big = st !== "ok";
            return (
              <circle key={o.outlet_id} cx={x} cy={y} r={big ? r * 2.3 : r * 1.5} fill={outletStateColors[st]}
                opacity={big ? 0.75 : 0.35} style={{ transition: "fill 0.5s, r 0.5s, opacity 0.5s" }} />
            );
          })}
        </g>

        {/* super-agents */}
        {bundle.super_agents.map((s) => {
          const [x, y] = pos.get(s.super_agent_id)!;
          const R = r * 2.2;
          const pts = [0, 1, 2, 3, 4, 5].map((i) => {
            const a = Math.PI / 6 + (i * Math.PI) / 3;
            return `${(x + R * Math.cos(a)).toFixed(1)},${(y + R * Math.sin(a)).toFixed(1)}`;
          }).join(" ");
          return (
            <g key={s.super_agent_id}>
              <polygon points={pts} fill={`url(#sa-${uid})`} stroke="#fff" strokeWidth={1.6} />
              <text x={x} y={y + R + Math.max(12, W * 0.018)} textAnchor="middle" fill="rgba(124,240,226,0.9)"
                fontSize={Math.max(10, W * 0.0135)} fontWeight={700} style={{ pointerEvents: "none" }}>
                {s.super_agent_id}
              </text>
            </g>
          );
        })}

        {/* outlets */}
        <g>
          {bundle.outlets.map((o) => {
            const st = snap.outletState.get(o.outlet_id)?.state ?? "ok";
            const [x, y] = pos.get(o.outlet_id)!;
            const isSel = selected === o.outlet_id;
            const isHi = highlight?.has(o.outlet_id);
            return (
              <g key={o.outlet_id} style={{ cursor: onSelect ? "pointer" : "default" }}
                onMouseEnter={() => setHover(o.outlet_id)} onMouseLeave={() => setHover(null)}
                onClick={() => onSelect?.(o.outlet_id)}>
                <circle cx={x} cy={y} r={r * 2.2} fill="transparent" />
                {st === "floatout" ? (
                  <circle cx={x} cy={y} r={r} fill="none" stroke={outletStateColors.floatout} strokeWidth={1.5} className="afn-map-ripple" />
                ) : null}
                <circle cx={x} cy={y} r={st === "ok" ? r * 0.8 : r} fill={outletStateColors[st]}
                  stroke={st === "suspended" ? palette.redBright : "rgba(255,255,255,0.85)"} strokeWidth={st === "suspended" ? 1.8 : 0.8}
                  style={{ transition: "fill 0.45s, r 0.45s" }} />
                {st === "suspended" ? (
                  <path d={`M${x - r * 0.6},${y - r * 0.6} L${x + r * 0.6},${y + r * 0.6} M${x + r * 0.6},${y - r * 0.6} L${x - r * 0.6},${y + r * 0.6}`}
                    stroke="#fff" strokeWidth={1.4} />
                ) : null}
                {isHi ? <circle cx={x} cy={y} r={r * 2} fill="none" stroke={palette.redBright} strokeWidth={1.6} strokeDasharray="3 2" /> : null}
                {isSel ? <circle cx={x} cy={y} r={r * 2.6} fill="none" stroke="#fff" strokeWidth={2} /> : null}
              </g>
            );
          })}
        </g>

        {/* arcs */}
        <g style={{ pointerEvents: "none" }}>
          {arcs.map((a) => (
            <g key={a.key}>
              <motion.path d={a.d} fill="none" stroke={a.color} strokeWidth={a.kind === "transfer" ? 3 : 2.4}
                strokeDasharray={a.kind === "transfer" ? undefined : "7 5"} strokeLinecap="round"
                initial={{ pathLength: 0, opacity: 0.2 }} animate={{ pathLength: 1, opacity: 0.95 }}
                transition={{ duration: 0.9, ease: "easeOut" }} />
              <circle r={r * 0.9} fill="#fff">
                <animateMotion dur="1.1s" repeatCount="1" fill="freeze" path={a.d} />
              </circle>
              <motion.circle cx={a.to[0]} cy={a.to[1]} r={r} fill="none" stroke={a.color} strokeWidth={2}
                initial={{ r: r, opacity: 0.9 }} animate={{ r: r * 4, opacity: 0 }} transition={{ duration: 1.2, delay: 0.8 }} />
            </g>
          ))}
        </g>

        {/* holds, alerts, denials */}
        <g style={{ pointerEvents: "none" }}>
          {marks.map((m) => {
            const color = m.ev.type === "hold" ? palette.amber : palette.redBright;
            const label = m.ev.type === "hold" ? "HOLD" : m.ev.type === "fraud_alert" ? "ALERT" : "DENIED";
            return (
              <g key={m.key}>
                <motion.circle cx={m.at[0]} cy={m.at[1]} r={r * 3} fill="none" stroke={color} strokeWidth={2}
                  strokeDasharray="4 3" initial={{ opacity: 0, scale: 0.4 }} animate={{ opacity: 1, scale: 1 }}
                  style={{ transformOrigin: `${m.at[0]}px ${m.at[1]}px` }} transition={{ duration: 0.5 }} />
                <motion.g initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}>
                  <rect x={m.at[0] + r * 3.2} y={m.at[1] - r * 4.6} rx={4} width={label.length * Math.max(7, W * 0.0105) + 12}
                    height={Math.max(16, W * 0.024)} fill={color} />
                  <text x={m.at[0] + r * 3.2 + 6} y={m.at[1] - r * 4.6 + Math.max(12, W * 0.017)} fill="#fff"
                    fontSize={Math.max(10, W * 0.014)} fontWeight={800} letterSpacing={1}>{label}</text>
                </motion.g>
              </g>
            );
          })}
        </g>

        {/* vans */}
        {snap.frame?.vans.map(([id, lat, lon, st]) => {
          const [x, y] = project(bounds, lon, lat);
          const s = r * 1.5;
          const active = st !== "idle";
          return (
            <motion.g key={id} initial={false} animate={{ x, y }} transition={{ duration: Math.min(1.2, (tickMs / 1000) * 0.9), ease: "linear" }}>
              <rect x={-s * 1.3} y={-s * 0.8} width={s * 2.6} height={s * 1.6} rx={s * 0.4}
                fill={active ? palette.amber : "#56657A"} stroke="#fff" strokeWidth={1.2} />
              <path d={`M${-s * 0.7},0 L${s * 0.5},0 M${s * 0.1},${-s * 0.35} L${s * 0.5},0 L${s * 0.1},${s * 0.35}`}
                stroke="#fff" strokeWidth={1.3} fill="none" strokeLinecap="round" />
            </motion.g>
          );
        })}
      </svg>
      {hovered && hp && hoveredState ? (
        <div className="afn-map-tip" style={{ left: `${(hp[0] / W) * 100}%`, top: `${(hp[1] / H) * 100}%` }}>
          <div style={{ fontWeight: 700 }}>{hovered.outlet_id} · {hovered.name}</div>
          <div style={{ opacity: 0.8 }}>{bundle.towns.find((t) => t.town_id === hovered.town_id)?.name} · {hovered.tier}</div>
          <div style={{ marginTop: 4, display: "flex", gap: 10 }}>
            <span>E-float {fmtPct(hoveredState.e, 0)}</span>
            <span>Cash {fmtPct(hoveredState.c, 0)}</span>
          </div>
          <div style={{ color: outletStateColors[hoveredState.state], fontWeight: 700, marginTop: 2 }}>{STATE_LABEL[hoveredState.state]}</div>
        </div>
      ) : null}
    </div>
  );
}

export function MapLegend({ dark = true }: { dark?: boolean }) {
  const items: [string, string][] = [
    ["OK", outletStateColors.ok], ["Low float", outletStateColors.low], ["Float-out", outletStateColors.floatout],
    ["Recovered", outletStateColors.recovered], ["Fraud watch", outletStateColors.watch], ["Suspended", outletStateColors.suspended],
  ];
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 14px", fontSize: 12, color: dark ? "rgba(255,255,255,0.75)" : palette.muted }}>
      {items.map(([l, c]) => (
        <span key={l} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span style={{ width: 9, height: 9, borderRadius: "50%", background: c, boxShadow: `0 0 8px ${c}` }} />
          {l}
        </span>
      ))}
      <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
        <span style={{ width: 11, height: 11, background: `linear-gradient(145deg,#7CF0E2,${palette.teal})`, clipPath: "polygon(25% 5%,75% 5%,100% 50%,75% 95%,25% 95%,0 50%)" }} />
        Super-agent
      </span>
      <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
        <span style={{ width: 14, height: 9, borderRadius: 2, background: palette.amber }} /> Cash van
      </span>
      <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
        <span style={{ width: 16, height: 3, borderRadius: 2, background: palette.tealBright }} /> E-float transfer
      </span>
    </div>
  );
}
