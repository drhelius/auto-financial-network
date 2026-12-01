import type { CSSProperties } from "react";

const PATHS: Record<string, string> = {
  float: "M12 3s6 6.2 6 10.5a6 6 0 0 1-12 0C6 9.2 12 3 12 3z",
  fraud: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z M9 12l2 2 4-4",
  kyc: "M3 6h18v12H3z M7 11h4 M7 14h3 M14 10h4 M14 13h4",
  support: "M4 5h16v11H9l-5 4z M8 9h8 M8 12h5",
  reporting: "M7 3h8l4 4v14H7z M15 3v4h4 M10 12h6 M10 16h6",
  check: "M5 12.5l4.5 4.5L19 7.5",
  cross: "M6 6l12 12 M18 6L6 18",
  warn: "M12 4l9 16H3z M12 10v4 M12 17v.01",
  power: "M12 3v8 M6.3 6.8a8 8 0 1 0 11.4 0",
  sliders: "M4 7h10 M18 7h2 M4 17h2 M10 17h10 M14 5v4 M6 15v4",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M4 21c0-4 3.5-6 8-6s8 2 8 6",
  clock: "M12 7v5l3 2 M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  lock: "M6 11h12v9H6z M8 11V8a4 4 0 0 1 8 0v3",
  hand: "M8 12V6a1.5 1.5 0 0 1 3 0v5 M11 11V4.5a1.5 1.5 0 0 1 3 0V11 M14 11V6a1.5 1.5 0 0 1 3 0v8a6 6 0 0 1-6 6h-1a5 5 0 0 1-4-2l-3-4a1.5 1.5 0 0 1 2.3-1.9L8 14",
  question: "M9 9a3 3 0 1 1 4.5 2.6c-1 .6-1.5 1.2-1.5 2.4 M12 17v.01 M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  close: "M6 6l12 12 M18 6L6 18",
  link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1 M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  truck: "M3 7h11v9H3z M14 10h4l3 3v3h-7 M7 19a1.5 1.5 0 1 0 0-.01 M17 19a1.5 1.5 0 1 0 0-.01",
  send: "M4 12l16-8-6 16-3-7z",
  play: "M7 4l13 8-13 8z",
  pause: "M8 5v14 M16 5v14",
  stop: "M6 6h12v12H6z",
  bolt: "M13 3L5 14h6l-1 7 8-11h-6z",
  home: "M3 11l9-8 9 8 M5 10v10h5v-6h4v6h5V10",
  doc: "M7 3h8l4 4v14H7z M15 3v4h4",
  chart: "M4 20V4 M4 20h16 M8 15l4-5 3 3 5-7",
};

export function Icon({ name, size = 18, color = "currentColor", stroke = 1.8, style }:
{ name: string; size?: number; color?: string; stroke?: number; style?: CSSProperties }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={stroke}
      strokeLinecap="round" strokeLinejoin="round" style={style} aria-hidden="true">
      {(PATHS[name] ?? "").split(" M").map((d, i) => <path key={i} d={i ? `M${d}` : d} />)}
    </svg>
  );
}

export function Logo({ size = 34 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <defs>
        <linearGradient id="logo-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#2f5bea" /><stop offset="1" stopColor="#7b5cf5" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="8" fill="url(#logo-g)" />
      <path d="M16 16L16 6.5M16 16L24.5 21M16 16L7.5 21" stroke="#fff" strokeOpacity="0.45" strokeWidth="1.2" />
      <circle cx="16" cy="16" r="5" fill="#fff" />
      <circle cx="16" cy="6.5" r="2.4" fill="#fff" />
      <circle cx="24.5" cy="21" r="2.4" fill="#fff" />
      <circle cx="7.5" cy="21" r="2.4" fill="#fff" />
    </svg>
  );
}
