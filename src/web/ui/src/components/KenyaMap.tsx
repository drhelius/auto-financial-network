import { useMemo } from "react";
import { useLive } from "../api";
import type { Frame, World } from "../api";
import { KENYA, LAKE_TURKANA, LAKE_VICTORIA } from "../kenya";
import { STATUS, useSize } from "../util";

const B = { lon0: 34.15, lon1: 40.3, lat0: 1.1, lat1: -4.6 };
const K = 108;
const DW = (B.lon1 - B.lon0) * K;
const DH = (B.lat0 - B.lat1) * K;

const px = (lon: number, lat: number): [number, number] => [(lon - B.lon0) * K, (B.lat0 - lat) * K];
const path = (pts: [number, number][]) =>
  pts.map(([lon, lat], i) => { const [x, y] = px(lon, lat); return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`; }).join(" ") + " Z";

function relax(world: World, r: number): Record<string, [number, number]> {
  const pts = world.outlets.map((o) => px(o.lon, o.lat));
  const min = r * 2 + r * 0.35;
  for (let it = 0; it < 120; it++) {
    for (let i = 0; i < pts.length; i++) {
      for (let j = i + 1; j < pts.length; j++) {
        const dx = pts[j][0] - pts[i][0];
        const dy = pts[j][1] - pts[i][1];
        const d = Math.hypot(dx, dy) || 0.01;
        if (d < min) {
          const push = (min - d) / 2;
          const ux = dx / d;
          const uy = dy / d;
          pts[i] = [pts[i][0] - ux * push, pts[i][1] - uy * push];
          pts[j] = [pts[j][0] + ux * push, pts[j][1] + uy * push];
        }
      }
    }
  }
  const out: Record<string, [number, number]> = {};
  world.outlets.forEach((o, i) => { out[o.id] = pts[i]; });
  return out;
}

const LABEL: Record<string, [number, number]> = {
  NBO: [0, -1], MBA: [0, 1], KSM: [-0.6, -1], NKR: [0, -1], ELD: [0, -1], MCH: [0.4, 1.9], KTU: [0.7, -1], GRS: [0, -1],
};

export function MapLegend({ compact }: { compact?: boolean }) {
  return (
    <div className={`map-legend ${compact ? "compact" : ""}`}>
      {STATUS.map((s) => <span key={s.name}><i style={{ background: s.color }} />{s.name}</span>)}
    </div>
  );
}

export function KenyaMap({ lane = "afn", frame }: { lane?: string; frame?: Frame | null }) {
  const live = useLive();
  const world = live.world;
  const f = frame ?? live.frame;
  const [ref, { w, h }] = useSize<HTMLDivElement>();
  const s = w > 0 && h > 0 ? Math.min(w / DW, h / DH) : 1;
  const u = 1 / s;
  const R = 5.2 * u;
  const rKey = Math.round(R * 10);
  const pos = useMemo(() => (world && w > 0 ? relax(world, rKey / 10) : {}), [world, rKey, w]);
  const vbW = w / s;
  const vbH = h / s;
  const vbX = (DW - vbW) / 2;
  const vbY = (DH - vbH) / 2;
  const data = f?.lanes[lane];
  const tick = f?.tick ?? 0;

  let content = null;
  if (world && w > 0 && Object.keys(pos).length) {
    const towns = Object.fromEntries(world.towns.map((t) => [t.id, t]));
    const superTown = Object.fromEntries(world.supers.map((x) => [x.id, x.town]));
    const origin = (id: string): [number, number] | null => {
      const t = towns[superTown[id] ?? id];
      return t ? px(t.lon, t.lat) : null;
    };
    const moves = (data?.moves ?? []).filter((m) => m.start <= tick && m.eta > tick && pos[m.to]).slice(0, 60);
    content = (
      <>
        {moves.map((m, i) => {
          const a = origin(m.from);
          const b = pos[m.to];
          if (!a || !b) return null;
          const p = Math.min(1, Math.max(0, (tick - m.start) / Math.max(1, m.eta - m.start)));
          const color = m.kind === "van" ? "#7b5cf5" : "#2f5bea";
          return (
            <g key={`${m.from}-${m.to}-${m.start}-${i}`}>
              <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke={color} strokeOpacity="0.45" strokeWidth={1.2 * u}
                strokeDasharray={`${4 * u} ${4 * u}`} />
              <g style={{ transform: `translate(${a[0] + (b[0] - a[0]) * p}px, ${a[1] + (b[1] - a[1]) * p}px)`, transition: "transform 1.9s linear" }}>
                <circle r={4.6 * u} fill={color} stroke="#fff" strokeWidth={1.6 * u} />
              </g>
            </g>
          );
        })}
        {f?.outages.map((o) => {
          const t = towns[o.town];
          if (!t) return null;
          const [x, y] = px(t.lon, t.lat);
          return (
            <g key={o.town}>
              <circle cx={x} cy={y} r={34 * u} className="outage-ring" style={{ strokeWidth: 1.6 * u, strokeDasharray: `${5 * u} ${4 * u}` }} />
              <g transform={`translate(${x},${y + 46 * u})`}>
                <rect x={-46 * u} y={-11 * u} width={92 * u} height={22 * u} rx={11 * u} fill="#fff" stroke="#e0464e" strokeWidth={1.2 * u} />
                <text textAnchor="middle" y={4 * u} style={{ fontSize: 11.5 * u }} className="outage-label">Network outage</text>
              </g>
            </g>
          );
        })}
        {world.outlets.map((o, i) => {
          const p = pos[o.id];
          const st = data?.outlets[i]?.[2] ?? 0;
          return (
            <g key={o.id} transform={`translate(${p[0]},${p[1]})`}>
              {(st === 2 || st === 3) && <circle r={R + 3 * u} className={`pulse-ring s${st}`} style={{ strokeWidth: 1.6 * u }} />}
              {st === 5 && <circle r={R + 2.6 * u} fill="none" stroke="#2f5bea" strokeOpacity="0.4" strokeWidth={1.2 * u} />}
              <circle r={R} fill={STATUS[st]?.color ?? STATUS[0].color} stroke="#fff" strokeWidth={1.4 * u} style={{ transition: "fill .5s ease" }} />
            </g>
          );
        })}
        {world.towns.map((t) => {
          const [x, y] = px(t.lon, t.lat);
          const [dx, dy] = LABEL[t.id] ?? [0, -1];
          const ext = (t.outlets > 25 ? 58 : t.outlets > 12 ? 34 : 26) * u;
          return (
            <text key={t.id} x={x + dx * ext} y={y + dy * ext + (dy > 0 ? 8 * u : 0)} textAnchor="middle" className="map-town"
              style={{ fontSize: 13.5 * u, strokeWidth: 3.5 * u }}>{t.name}</text>
          );
        })}
      </>
    );
  }

  return (
    <div className="map-wrap" ref={ref}>
      {w > 0 && (
        <svg width={w} height={h} viewBox={`${vbX} ${vbY} ${vbW} ${vbH}`} className="map-svg">
          <defs>
            <clipPath id="map-clip"><rect x={vbX} y={vbY} width={vbW} height={vbH} rx={16 * u} /></clipPath>
            <radialGradient id="map-land" cx="45%" cy="40%" r="75%">
              <stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#f3f5fc" />
            </radialGradient>
          </defs>
          <g clipPath="url(#map-clip)">
            <rect x={vbX} y={vbY} width={vbW} height={vbH} fill="#e9eefb" />
            <path d={path(KENYA)} fill="url(#map-land)" stroke="#cfd6ee" strokeWidth={2 * u} strokeLinejoin="round" />
            <path d={path(LAKE_VICTORIA)} fill="#e9eefb" stroke="#cfd6ee" strokeWidth={1.2 * u} />
            <path d={path(LAKE_TURKANA)} fill="#e9eefb" stroke="#cfd6ee" strokeWidth={1.2 * u} />
            <text x={vbX + vbW - 14 * u} y={vbY + vbH * 0.6} textAnchor="end" className="map-sea" style={{ fontSize: 13 * u }}>Indian Ocean</text>
            {content}
          </g>
        </svg>
      )}
    </div>
  );
}
