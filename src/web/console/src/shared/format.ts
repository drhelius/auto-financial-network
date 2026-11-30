const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const usd2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const int = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

/** USD with sensible precision: cents below 10 dollars, whole dollars above. */
export function fmtUsd(v: number | null | undefined, opts: { cents?: boolean; compact?: boolean } = {}): string {
  if (v == null || Number.isNaN(v)) return "n/a";
  if (opts.compact && Math.abs(v) >= 10_000) {
    return "$" + new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(v);
  }
  if (opts.cents || Math.abs(v) < 10) {
    if (Math.abs(v) > 0 && Math.abs(v) < 0.01) return "$" + v.toFixed(4);
    return usd2.format(v);
  }
  return usd0.format(v);
}

export function fmtInt(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return "n/a";
  return int.format(v);
}

/** Fraction (0-1) to percent string. */
export function fmtPct(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return "n/a";
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtSignedPct(v: number | null | undefined, digits = 0): string {
  if (v == null || Number.isNaN(v)) return "n/a";
  const s = v.toFixed(digits);
  return `${v > 0 ? "+" : ""}${s}%`;
}

export function fmtHours(h: number | null | undefined): string {
  if (h == null || Number.isNaN(h)) return "n/a";
  if (h >= 48) return `${(h / 24).toFixed(h >= 240 ? 0 : 1)} d`;
  if (h < 1) return `${Math.round(h * 60)} min`;
  return `${h.toFixed(1)} h`;
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms == null || Number.isNaN(ms)) return "n/a";
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

export function fmtDate(d: string, opts: Intl.DateTimeFormatOptions = { weekday: "short", day: "numeric", month: "short" }): string {
  const dt = new Date(`${d}T12:00:00Z`);
  return dt.toLocaleDateString("en-GB", { ...opts, timeZone: "UTC" });
}

export function titleCase(s: string): string {
  return s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function humanize(s: string): string {
  const t = s.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}
