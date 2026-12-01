import { useId, useState } from "react";
import { useSize } from "../util";

export interface Series { name: string; values: (number | null)[]; kind: "without" | "with" | "rules" }
export interface Band { from: number; to: number; label: string; fill: string }

const PAD = { l: 44, r: 16, t: 16, b: 28 };

function niceMax(v: number): number {
  if (v <= 0) return 1;
  if (v <= 10) return Math.max(4, Math.ceil(v / 4) * 4);
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
}

export function LineChart({ series, labels, bands = [], yFormat = (n) => String(Math.round(n)), tickEvery = 1,
  fillArea = false }: {
  series: Series[]; labels: string[]; bands?: Band[]; yFormat?: (n: number) => string; tickEvery?: number;
  fillArea?: boolean;
}) {
  const [ref, { w, h }] = useSize<HTMLDivElement>();
  const gid = useId().replace(/:/g, "");
  const [hover, setHover] = useState<number | null>(null);
  const n = labels.length;
  const all = series.flatMap((s) => s.values).filter((v): v is number => v != null);
  const max = niceMax(Math.max(0, ...all) * 1.05);
  const iw = Math.max(10, w - PAD.l - PAD.r);
  const ih = Math.max(10, h - PAD.t - PAD.b);
  const x = (i: number) => PAD.l + (n <= 1 ? 0 : (i / (n - 1)) * iw);
  const y = (v: number) => PAD.t + ih - (v / max) * ih;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((p) => p * max);
  const line = (s: Series) => {
    let d = "";
    s.values.forEach((v, i) => { if (v != null) d += `${d ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; });
    return d;
  };
  const stroke = (s: Series) => (s.kind === "with" ? `url(#${gid}-g)` : s.kind === "rules" ? "#12a594" : "#a8aec6");
  const move = (e: React.MouseEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left - PAD.l) / iw) * (n - 1));
    setHover(Math.max(0, Math.min(n - 1, i)));
  };

  return (
    <div className="chart" ref={ref}>
      {w > 0 && (
        <svg width={w} height={h} onMouseMove={move} onMouseLeave={() => setHover(null)}>
          <defs>
            <linearGradient id={`${gid}-g`} gradientUnits="userSpaceOnUse" x1={PAD.l} x2={PAD.l + iw} y1="0" y2="0">
              <stop offset="0" stopColor="#2f5bea" /><stop offset="1" stopColor="#7b5cf5" />
            </linearGradient>
            <linearGradient id={`${gid}-a`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#5f7cee" stopOpacity="0.22" /><stop offset="1" stopColor="#7b5cf5" stopOpacity="0" />
            </linearGradient>
          </defs>
          {bands.map((b) => (
            <g key={b.label}>
              <rect x={x(b.from)} y={PAD.t} width={Math.max(0, x(b.to) - x(b.from))} height={ih} fill={b.fill} />
              <text x={(x(b.from) + x(b.to)) / 2} y={PAD.t + 14} textAnchor="middle" className="chart-band">{b.label}</text>
            </g>
          ))}
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.l} x2={PAD.l + iw} y1={y(t)} y2={y(t)} stroke="#e8ebf5" />
              <text x={PAD.l - 8} y={y(t) + 4} textAnchor="end" className="chart-tick">{yFormat(t)}</text>
            </g>
          ))}
          {labels.map((l, i) => (i % tickEvery === 0 ? (
            <text key={i} x={x(i)} y={h - 8} textAnchor="middle" className="chart-tick">{l}</text>
          ) : null))}
          {fillArea && series.filter((s) => s.kind === "with").map((s) => (
            <path key="area" d={`${line(s)}L${x(n - 1)},${y(0)}L${x(0)},${y(0)}Z`} fill={`url(#${gid}-a)`} />
          ))}
          {series.map((s) => (
            <path key={s.name} d={line(s)} fill="none" stroke={stroke(s)} strokeWidth={s.kind === "with" ? 3 : 2}
              strokeDasharray={s.kind === "rules" ? "6 5" : undefined} strokeLinecap="round" strokeLinejoin="round" />
          ))}
          {hover != null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={PAD.t + ih} stroke="#cfd4e8" />
              {series.map((s) => s.values[hover] != null && (
                <circle key={s.name} cx={x(hover)} cy={y(s.values[hover] as number)} r="4" fill="#fff"
                  stroke={s.kind === "with" ? "#5f7cee" : s.kind === "rules" ? "#12a594" : "#a8aec6"} strokeWidth="2" />
              ))}
            </g>
          )}
        </svg>
      )}
      {hover != null && w > 0 && (
        <div className="chart-tip" style={{ left: Math.min(w - 170, Math.max(4, x(hover) + 12)), top: PAD.t }}>
          <b>{labels[hover]}</b>
          {series.map((s) => (
            <div key={s.name}><i className={`sw ${s.kind}`} />{s.name}
              <span>{s.values[hover] == null ? "–" : yFormat(s.values[hover] as number)}</span></div>
          ))}
        </div>
      )}
    </div>
  );
}

export function Legend({ items }: { items: { name: string; kind: "without" | "with" | "rules" }[] }) {
  return <div className="legend">{items.map((i) => <span key={i.name}><i className={`sw ${i.kind}`} />{i.name}</span>)}</div>;
}
