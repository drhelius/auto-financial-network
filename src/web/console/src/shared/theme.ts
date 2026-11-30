import { createLightTheme, type BrandVariants, type Theme } from "@fluentui/react-components";

/** AFN palette (from the AFN proposal): navy headings and hero, teal primary, amber risk, red fraud, green recovered. */
export const palette = {
  navy: "#13233A",
  navySoft: "#1E3352",
  navyDeep: "#0B1726",
  teal: "#0F7B7B",
  tealBright: "#3CCFC0",
  tealSoft: "#E3F2F1",
  amber: "#E8A33D",
  amberSoft: "#FDF3E1",
  red: "#C8463B",
  redBright: "#FF6F61",
  redSoft: "#FBE9E7",
  green: "#1E8A5A",
  greenBright: "#4ED69A",
  greenSoft: "#E4F4EC",
  violet: "#7A5FD0",
  violetBright: "#B79CFF",
  violetSoft: "#EFEAFB",
  ink: "#1B2430",
  muted: "#5B6675",
  line: "#E3E7ED",
  canvas: "#F6F8FA",
  card: "#FFFFFF",
  baseline: "#8A94A6",
  afn: "#0F7B7B",
} as const;

export const agentColors: Record<string, string> = {
  liquidity: "#0F7B7B",
  fraud: "#C8463B",
  kyc: "#5B5FC7",
  support: "#E8A33D",
  reporting: "#13233A",
};

/** Outlet state colours for the dark hero map (bright variants glow on navy). */
export const outletStateColors = {
  ok: palette.tealBright,
  low: palette.amber,
  floatout: palette.redBright,
  watch: palette.violetBright,
  suspended: "#7D8799",
  recovered: palette.greenBright,
} as const;

export const verdictColors: Record<string, { fg: string; bg: string }> = {
  executed: { fg: palette.green, bg: palette.greenSoft },
  denied: { fg: palette.red, bg: palette.redSoft },
  pending_approval: { fg: "#9A6412", bg: palette.amberSoft },
  shadow: { fg: palette.violet, bg: palette.violetSoft },
  read: { fg: palette.muted, bg: "#EEF1F5" },
};

export const provenanceColors: Record<string, { fg: string; bg: string; hint: string }> = {
  SIMULATED: {
    fg: "#0D5656", bg: palette.tealSoft,
    hint: "Produced by the digital twin on a synthetic network (same seeded world for both lanes).",
  },
  MEASURED: {
    fg: "#1B5E3F", bg: palette.greenSoft,
    hint: "Measured from agent decisions, timings and costs recorded by the system.",
  },
  ASSUMED: {
    fg: "#8A5A0B", bg: palette.amberSoft,
    hint: "Explicit assumption (parameter or approximation), documented in the design.",
  },
};

const brand: BrandVariants = {
  10: "#021010",
  20: "#062020",
  30: "#082D2D",
  40: "#0A3A3A",
  50: "#0B4848",
  60: "#0D5656",
  70: "#0E6565",
  80: "#0F7B7B",
  90: "#2A8C8B",
  100: "#459D9C",
  110: "#60AEAD",
  120: "#7BBFBE",
  130: "#96CFCE",
  140: "#B1E0DF",
  150: "#CCEFEE",
  160: "#E3F2F1",
};

export const afnTheme: Theme = {
  ...createLightTheme(brand),
  fontFamilyBase: "'Segoe UI Variable', 'Segoe UI', system-ui, -apple-system, sans-serif",
  colorNeutralBackground2: palette.canvas,
};
