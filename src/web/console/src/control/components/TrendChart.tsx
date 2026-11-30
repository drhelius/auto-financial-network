import { useMemo, useState } from "react";
import {
  Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceArea, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip,
  XAxis, YAxis,
} from "recharts";
import type { DaySummary, LaneKpis } from "../../contracts";
import { ProvenanceChip } from "../../shared/Chips";
import { fmtDate, fmtHours, fmtInt, fmtPct, fmtUsd } from "../../shared/format";
import { palette } from "../../shared/theme";
import { useAfn } from "../state/store";
import { Card } from "./ui";

interface Metric {
  id: string;
  label: string;
  pick: (k: LaneKpis) => number | null;
  fmt: (v: number) => string;
  axis: (v: number) => string;
}

const METRICS: Metric[] = [
  { id: "fo", label: "Float-out rate", pick: (k) => k.floatout_rate, fmt: (v) => fmtPct(v, 2), axis: (v) => fmtPct(v, 0) },
  { id: "loss", label: "Fraud losses", pick: (k) => k.fraud_loss_usd, fmt: (v) => fmtUsd(v), axis: (v) => fmtUsd(v, { compact: true }) },
  { id: "fees", label: "Lost fees", pick: (k) => k.lost_fees_usd, fmt: (v) => fmtUsd(v), axis: (v) => fmtUsd(v) },
  { id: "cc", label: "Contacts to centre", pick: (k) => k.contacts_to_contact_centre, fmt: fmtInt, axis: fmtInt },
  { id: "onb", label: "Onboarding median", pick: (k) => k.onboarding_median_hours, fmt: fmtHours, axis: (v) => `${Math.round(v)}h` },
];

export function TrendChart({ height = 300, compact = false }: { height?: number; compact?: boolean }) {
  const { days, date, selectDate, mode, bundle } = useAfn();
  const [mid, setMid] = useState("fo");
  const metric = METRICS.find((m) => m.id === mid)!;
  const data = useMemo(() => days.filter((d) => d.kpis).map((d: DaySummary) => ({
    date: d.date,
    label: fmtDate(d.date, { day: "numeric", month: "short" }),
    baseline: metric.pick(d.kpis!.baseline),
    afn: metric.pick(d.kpis!.afn),
    kind: d.kind,
    rollout: d.rollout,
  })), [days, metric]);
  const shadow = data.filter((d) => d.rollout === "shadow");
  const goLive = data.find((d) => d.rollout === "live");
  const featured = data.filter((d) => d.kind === "featured");
  const sel = data.find((d) => d.date === date);

  return (
    <Card
      title={compact ? "60-day trend" : `${days.length}-day trend · baseline vs AFN`}
      sub={compact ? undefined : "Same seeded world in both lanes: the grey line is today's operations (counterfactual), teal is AFN."}
      right={
        <div className="afn-row" style={{ gap: 8 }}>
          <div className="afn-seg">
            {METRICS.map((m) => (
              <button key={m.id} className={m.id === mid ? "on" : ""} onClick={() => setMid(m.id)} style={{ padding: "5px 10px", fontSize: 12 }}>
                {m.label}
              </button>
            ))}
          </div>
          <ProvenanceChip p="SIMULATED" />
        </div>
      }
    >
      {data.length ? (
        <div style={{ height }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={{ top: 22, right: 18, left: 4, bottom: 0 }}
              onClick={(e: unknown) => {
                const lbl = (e as { activeLabel?: string } | null)?.activeLabel;
                const hit = data.find((d) => d.label === lbl);
                if (hit && (mode !== "fixtures" || hit.date === bundle?.day.date)) selectDate(hit.date);
              }}>
              <defs>
                <linearGradient id="afn-area" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={palette.teal} stopOpacity={0.28} />
                  <stop offset="100%" stopColor={palette.teal} stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#EEF1F5" vertical={false} />
              <XAxis dataKey="label" tick={{ fontSize: 11, fill: palette.muted }} interval="preserveStartEnd" minTickGap={24} tickLine={false} axisLine={{ stroke: palette.line }} />
              <YAxis tickFormatter={metric.axis} tick={{ fontSize: 11, fill: palette.muted }} width={56} tickLine={false} axisLine={false} />
              {shadow.length ? (
                <ReferenceArea x1={shadow[0].label} x2={shadow[shadow.length - 1].label} fill={palette.violet} fillOpacity={0.08}
                  label={{ value: "Shadow (L0): logged, not executed", position: "insideTop", fill: palette.violet, fontSize: 11, fontWeight: 700 }} />
              ) : null}
              {goLive ? (
                <ReferenceLine x={goLive.label} stroke={palette.teal} strokeWidth={2} strokeDasharray="4 3"
                  label={{ value: "Go-live", position: "top", fill: palette.teal, fontSize: 12, fontWeight: 800 }} />
              ) : null}
              {sel ? <ReferenceLine x={sel.label} stroke={palette.navy} strokeOpacity={0.35} /> : null}
              <Tooltip
                formatter={(v: unknown, name: unknown) => [metric.fmt(Number(v)), name === "afn" ? "AFN" : "Baseline (counterfactual)"]}
                labelFormatter={(l: unknown, p: readonly { payload?: { date?: string; kind?: string; rollout?: string } }[]) => {
                  const d = p?.[0]?.payload;
                  return d?.date ? `${fmtDate(d.date)} · ${d.kind}${d.kind === "history" ? ` · AFN ${d.rollout}` : ""}` : String(l);
                }}
                contentStyle={{ borderRadius: 10, border: `1px solid ${palette.line}`, fontSize: 12.5 }}
              />
              <Legend formatter={(v: string) => (v === "afn" ? "AFN" : "Baseline: today's operations (counterfactual)")} wrapperStyle={{ fontSize: 12 }} />
              <Area type="monotone" dataKey="afn" stroke="none" fill="url(#afn-area)" legendType="none" isAnimationActive={false} tooltipType="none" />
              <Line type="monotone" dataKey="baseline" stroke={palette.baseline} strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive />
              <Line type="monotone" dataKey="afn" stroke={palette.teal} strokeWidth={3} dot={false} isAnimationActive />
              {featured.map((f) => (
                <ReferenceDot key={f.date} x={f.label} y={f.afn ?? 0} r={6} fill={palette.teal} stroke="#fff" strokeWidth={2}
                  label={{ value: "★ featured", position: f === data[data.length - 1] ? "left" : "top", fill: palette.navy, fontSize: 11, fontWeight: 700 }} />
              ))}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <div className="afn-empty">No day summaries yet.</div>
      )}
    </Card>
  );
}
