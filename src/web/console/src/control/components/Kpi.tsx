import { motion } from "motion/react";
import { ProvenanceChip } from "../../shared/Chips";
import { fmtHours, fmtInt, fmtPct, fmtSignedPct, fmtUsd } from "../../shared/format";
import { NumberCounter } from "../../shared/NumberCounter";
import { palette } from "../../shared/theme";
import type { KpiDef, KpiValue } from "../state/derive";
import { MetBadge } from "./ui";

export function fmtKpi(def: KpiDef, v: number | null | undefined): string {
  if (v == null) return "n/a";
  switch (def.unit) {
    case "pct": return fmtPct(v, 1);
    case "usd": return fmtUsd(v);
    case "hours": return fmtHours(v);
    default: return fmtInt(v);
  }
}

export function KpiTile({ k, scope, index = 0 }: { k: KpiValue; scope: string; index?: number }) {
  const { def } = k;
  const max = Math.max(k.baseline ?? 0, k.afn ?? 0, def.absTarget ?? 0) || 1;
  const deltaColor = k.met == null ? palette.muted : k.met ? palette.green : palette.red;
  return (
    <motion.section className="afn-card afn-kpi" initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5, delay: index * 0.07 }}>
      <div className="afn-row" style={{ marginBottom: 6 }}>
        <div className="afn-card-title">{def.label}</div>
        <div className="afn-spacer" />
        <ProvenanceChip p={def.provenance} note={def.id === "onboarding" ? "Baseline of 14 days is ASSUMED; escalations include a 24 h human SLA (ASSUMED)." : undefined} />
      </div>
      <div className="afn-row" style={{ alignItems: "baseline", gap: 10 }}>
        <div className="afn-big" style={{ color: palette.teal, whiteSpace: "nowrap" }}>
          <NumberCounter value={k.afn} format={(v) => fmtKpi(def, v)} />
        </div>
        <div className="afn-small afn-muted">with AFN · {scope}</div>
      </div>
      <div style={{ marginTop: 12, display: "grid", gridTemplateColumns: "70px 1fr 70px", gap: "6px 8px", alignItems: "center", fontSize: 12.5 }}>
        <span className="afn-muted" style={{ fontWeight: 700 }}>Baseline</span>
        <div className="afn-kpi-bar"><div style={{ width: `${((k.baseline ?? 0) / max) * 100}%`, background: palette.baseline }} /></div>
        <span style={{ textAlign: "right", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{fmtKpi(def, k.baseline)}</span>
        <span style={{ fontWeight: 700, color: palette.teal }}>AFN</span>
        <div className="afn-kpi-bar"><div style={{ width: `${((k.afn ?? 0) / max) * 100}%`, background: palette.teal }} /></div>
        <span style={{ textAlign: "right", fontWeight: 700, color: palette.teal, fontVariantNumeric: "tabular-nums" }}>{fmtKpi(def, k.afn)}</span>
      </div>
      <div className="afn-row" style={{ marginTop: 12, gap: 10 }}>
        {def.absTarget == null ? (
          <span style={{ fontSize: 20, fontWeight: 800, color: deltaColor, fontVariantNumeric: "tabular-nums" }}>
            {fmtSignedPct(k.deltaPct)}
          </span>
        ) : (
          <span style={{ fontSize: 20, fontWeight: 800, color: deltaColor, whiteSpace: "nowrap" }}>
            {k.baseline != null && k.afn != null && k.afn > 0 ? `${Math.round(k.baseline / k.afn)}x faster` : "n/a"}
          </span>
        )}
        <span className="afn-small afn-muted">target {def.target}</span>
        <div className="afn-spacer" />
        <MetBadge met={k.met} />
      </div>
    </motion.section>
  );
}
