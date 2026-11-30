import { Tooltip } from "@fluentui/react-components";
import type { CSSProperties, ReactNode } from "react";
import type { Provenance } from "../contracts";
import { provenanceColors, verdictColors } from "./theme";

const pill: CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: 4,
  borderRadius: 999,
  fontWeight: 700,
  whiteSpace: "nowrap",
  lineHeight: 1,
};

/** Every number carries its provenance (SIMULATED / MEASURED / ASSUMED). */
export function ProvenanceChip({ p, note, small = false }: { p: Provenance; note?: string; small?: boolean }) {
  const c = provenanceColors[p];
  return (
    <Tooltip content={note ? `${c.hint} ${note}` : c.hint} relationship="description" withArrow>
      <span
        tabIndex={0}
        style={{
          ...pill,
          color: c.fg,
          background: c.bg,
          border: `1px solid ${c.fg}22`,
          fontSize: small ? 9 : 10,
          letterSpacing: "0.08em",
          padding: small ? "3px 6px" : "4px 8px",
          cursor: "help",
        }}
      >
        {p}
      </span>
    </Tooltip>
  );
}

export function VerdictChip({ verdict, ruleId }: { verdict: string; ruleId?: string | null }) {
  const c = verdictColors[verdict] ?? verdictColors.read;
  const label = verdict === "pending_approval" ? "pending approval" : verdict;
  return (
    <span
      style={{
        ...pill,
        color: c.fg,
        background: c.bg,
        border: `1px solid ${c.fg}33`,
        fontSize: 11,
        padding: "4px 8px",
        textTransform: "uppercase",
        letterSpacing: "0.04em",
      }}
    >
      {label}
      {ruleId ? <span style={{ fontWeight: 600, opacity: 0.85, textTransform: "none" }}>· {ruleId}</span> : null}
    </span>
  );
}

export function Pill({
  children, color, bg, title, style,
}: { children: ReactNode; color: string; bg: string; title?: string; style?: CSSProperties }) {
  return (
    <span title={title} style={{ ...pill, color, background: bg, fontSize: 11, padding: "4px 8px", fontWeight: 600, ...style }}>
      {children}
    </span>
  );
}
