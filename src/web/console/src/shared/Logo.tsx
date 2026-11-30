import { palette } from "./theme";

const NODES = [0, 1, 2, 3, 4].map((i) => {
  const a = -Math.PI / 2 + (i * 2 * Math.PI) / 5;
  return { x: 20 + 13 * Math.cos(a), y: 21 + 13 * Math.sin(a) };
});
const NODE_COLORS = [palette.teal, palette.red, "#5B5FC7", palette.amber, palette.tealBright];

/** AFN mark: five agents around one policy gateway, linked as a network. */
export function AfnMark({ size = 40, dark = false }: { size?: number; dark?: boolean }) {
  const ring = dark ? "rgba(255,255,255,0.35)" : "rgba(19,35,58,0.25)";
  return (
    <svg width={size} height={size} viewBox="0 0 40 42" role="img" aria-label="AFN">
      <defs>
        <radialGradient id="afn-core" cx="50%" cy="40%" r="60%">
          <stop offset="0%" stopColor="#5BE0D2" />
          <stop offset="100%" stopColor={palette.teal} />
        </radialGradient>
      </defs>
      <polygon
        points={NODES.map((n) => `${n.x},${n.y}`).join(" ")}
        fill="none"
        stroke={ring}
        strokeWidth={1.4}
        strokeLinejoin="round"
      />
      {NODES.map((n, i) => (
        <line key={`l${i}`} x1={20} y1={21} x2={n.x} y2={n.y} stroke={dark ? "rgba(255,255,255,0.55)" : palette.navy} strokeWidth={1.6} />
      ))}
      <circle cx={20} cy={21} r={6.2} fill="url(#afn-core)" stroke={dark ? palette.navy : "#fff"} strokeWidth={1.6} />
      <path d="M17.4 21.3 l1.9 1.9 l3.6 -3.8" fill="none" stroke="#fff" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" />
      {NODES.map((n, i) => (
        <circle key={`n${i}`} cx={n.x} cy={n.y} r={3.3} fill={NODE_COLORS[i]} stroke={dark ? palette.navy : "#fff"} strokeWidth={1.4} />
      ))}
    </svg>
  );
}

export function AfnLogo({ dark = false, compact = false }: { dark?: boolean; compact?: boolean }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
      <AfnMark size={compact ? 32 : 40} dark={dark} />
      <div style={{ lineHeight: 1.1 }}>
        <div style={{ fontWeight: 800, fontSize: compact ? 15 : 17, letterSpacing: "-0.01em", color: dark ? "#fff" : palette.navy }}>
          Autonomous Financial Network
        </div>
        <div style={{ fontSize: 11.5, fontWeight: 600, letterSpacing: "0.14em", textTransform: "uppercase", color: dark ? palette.tealBright : palette.teal }}>
          Predict. Act. Govern.
        </div>
      </div>
    </div>
  );
}
