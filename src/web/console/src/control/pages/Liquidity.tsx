import { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid, ComposedChart, Legend, Line, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { simTime, type DecisionRecord } from "../../contracts";
import { AgentAvatar } from "../../shared/AgentAvatar";
import { ProvenanceChip, VerdictChip } from "../../shared/Chips";
import { fmtInt, fmtPct, fmtUsd, humanize } from "../../shared/format";
import { NumberCounter } from "../../shared/NumberCounter";
import { outletStateColors, palette } from "../../shared/theme";
import { KenyaMap, MapLegend } from "../components/KenyaMap";
import { BOUNDS_SOUTH } from "../components/kenya";
import { Card, PageHead, WhyButton } from "../components/ui";
import { LAST_TICK, outletFromText } from "../state/derive";
import { useAfn } from "../state/store";

const MIN_RESERVE = 10; // percent; baseline call-for-help threshold (ASSUMED)

function Stat({ label, value, fmt, color, prov }: { label: string; value: number | null; fmt: (v: number) => string; color?: string; prov: "SIMULATED" | "MEASURED" | "ASSUMED" }) {
  return (
    <div className="afn-card" style={{ padding: "14px 16px" }}>
      <div className="afn-row"><div className="afn-card-title" style={{ fontSize: 11 }}>{label}</div><div className="afn-spacer" /><ProvenanceChip p={prov} small /></div>
      <div className="afn-mid" style={{ marginTop: 6, color: color ?? palette.navy }}><NumberCounter value={value} format={fmt} /></div>
    </div>
  );
}

function optionRows(d: DecisionRecord) {
  const chosen = String(d.output.choice ?? d.output.option_id ?? d.output.option ?? "");
  return (d.options ?? []).map((o) => {
    const label = String(o.kind ?? o.option ?? o.option_id ?? "option");
    const eta = typeof o.eta_min === "number" ? o.eta_min : typeof o.eta_ticks === "number" ? o.eta_ticks * 15 : null;
    const isChosen = !!chosen && [o.option, o.option_id, o.kind].some((v) => v != null && String(v) === chosen);
    return {
      label, eta, cost: typeof o.cost_usd === "number" ? o.cost_usd : null,
      amount: typeof o.amount_usd === "number" ? o.amount_usd : null,
      source: typeof o.source === "string" ? o.source : null,
      feasible: o.feasible !== false, note: typeof o.note === "string" ? o.note : "", isChosen,
    };
  });
}

function DecisionCard({ d }: { d: DecisionRecord | null }) {
  if (!d) {
    return (
      <Card title="Decision">
        <div className="afn-empty">No liquidity decision for this outlet yet. Select an outlet with a recent action, or play the day.</div>
      </Card>
    );
  }
  const risk = d.tool_calls.find((t) => t.tool === "check_fraud_risk");
  const riskLevel = String(risk?.result.risk ?? (risk ? "checked" : "not checked"));
  const writes = d.tool_calls.filter((t) => t.verdict !== "read");
  const opts = optionRows(d);
  return (
    <Card title={`Decision · ${d.sim_time} · ${d.ref ?? ""}`} right={<WhyButton decision={d} />}>
      <div className="afn-row" style={{ gap: 10, alignItems: "flex-start" }}>
        <AgentAvatar agent="liquidity" size={34} />
        <div style={{ fontSize: 15, lineHeight: 1.45, color: palette.navy }}>{d.rationale}</div>
      </div>
      {opts.length ? (
        <>
          <div className="afn-section-label" style={{ marginTop: 14 }}>Options from the optimizer (code) · model chooses</div>
          <div className="afn-col" style={{ gap: 6 }}>
            {opts.map((o, i) => (
              <div key={i} className="afn-row" style={{
                gap: 10, padding: "8px 10px", borderRadius: 10, border: `1px solid ${o.isChosen ? palette.teal : palette.line}`,
                background: o.isChosen ? palette.tealSoft : o.feasible ? "#fff" : "#F6F7F9", opacity: o.feasible ? 1 : 0.7,
              }}>
                <b style={{ textTransform: "capitalize", color: palette.navy, minWidth: 70 }}>{o.label}</b>
                {o.source ? <span className="afn-tag">{o.source}</span> : null}
                {o.amount != null ? <span className="afn-small">{fmtUsd(o.amount)}</span> : null}
                <span className="afn-small afn-muted">ETA {o.eta != null ? `${o.eta} min` : "n/a"}</span>
                <span className="afn-small afn-muted">cost {o.cost != null ? fmtUsd(o.cost, { cents: true }) : "n/a"}</span>
                {!o.feasible ? <span className="afn-small" style={{ color: palette.red }}>infeasible{o.note ? `: ${o.note}` : ""}</span> : null}
                <div className="afn-spacer" />
                {o.isChosen ? <span className="afn-tag" style={{ background: palette.teal, color: "#fff" }}>chosen</span> : null}
              </div>
            ))}
          </div>
        </>
      ) : null}
      <div className="afn-section-label">Fraud-risk check (handoff to fraud)</div>
      <div className="afn-row" style={{ gap: 8 }}>
        <span className="afn-tag" style={riskLevel === "high" ? { background: palette.redSoft, color: palette.red } : riskLevel === "low" ? { background: palette.greenSoft, color: palette.green } : undefined}>
          risk: {riskLevel}
        </span>
        {risk?.result.watch ? <span className="afn-tag" style={{ background: palette.violetSoft, color: palette.violet }}>on fraud watch</span> : null}
      </div>
      <div className="afn-section-label">Gateway verdict</div>
      <div className="afn-col" style={{ gap: 6 }}>
        {writes.length ? writes.map((t, i) => (
          <div key={i} className="afn-row" style={{ gap: 8 }}>
            <code className="afn-mono" style={{ fontWeight: 700 }}>{t.tool}</code>
            <span className="afn-small afn-muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 260 }}>
              {Object.entries(t.args).filter(([k]) => k !== "outlet_id").map(([k, v]) => `${humanize(k)}: ${String(v)}`).join(" · ")}
            </span>
            <div className="afn-spacer" />
            <VerdictChip verdict={t.verdict} ruleId={t.rule_id} />
          </div>
        )) : <span className="afn-small afn-muted">No write tool called.</span>}
      </div>
    </Card>
  );
}

export function LiquidityPage() {
  const { bundle, snap, focus, view, speed, tour } = useAfn();
  const [sel, setSel] = useState<string | null>(null);
  const [selDecision, setSelDecision] = useState<string | null>(null);

  useEffect(() => {
    if (focus.outlet) setSel(focus.outlet);
    if (focus.decisionId) setSelDecision(focus.decisionId);
  }, [focus]);

  const liqDecisions = useMemo(
    () => (snap?.decisions.filter((d) => d.agent === "liquidity") ?? []).slice().sort((a, b) => a.tick - b.tick),
    [snap],
  );
  const lastIntervention = useMemo(() => {
    const acted = liqDecisions.filter((d) => d.tool_calls.some((t) => t.verdict === "executed" && t.tool !== "hold"));
    return acted.length ? acted[acted.length - 1] : liqDecisions[liqDecisions.length - 1] ?? null;
  }, [liqDecisions]);

  const atRisk = useMemo(() => {
    if (!bundle || !snap) return [];
    const score = new Map<string, number>();
    for (const f of bundle.frames) {
      if (f.tick > snap.tick) continue;
      for (const o of f.outlets) if (o[3] === "low" || o[3] === "floatout") score.set(o[0], (score.get(o[0]) ?? 0) + (o[3] === "floatout" ? 2 : 1));
    }
    for (const d of liqDecisions) if (d.ref) score.set(d.ref, (score.get(d.ref) ?? 0) + 3);
    return [...score.entries()].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([id]) => id);
  }, [bundle, snap, liqDecisions]);

  const selected = sel ?? lastIntervention?.ref ?? atRisk[0] ?? null;
  const decision = useMemo(() => {
    if (selDecision) {
      const d = liqDecisions.find((x) => x.decision_id === selDecision);
      if (d && d.ref === selected) return d;
    }
    const ds = liqDecisions.filter((d) => d.ref === selected);
    return ds.length ? ds[ds.length - 1] : null;
  }, [liqDecisions, selDecision, selected]);

  const outlet = bundle?.outlets.find((o) => o.outlet_id === selected) ?? null;

  const chart = useMemo(() => {
    if (!bundle || !snap || !selected) return null;
    const series = bundle.frames.filter((f) => f.tick <= snap.tick).map((f) => {
      const o = f.outlets.find((x) => x[0] === selected);
      return { tick: f.tick, e: o ? o[1] * 100 : null, c: o ? o[2] * 100 : null };
    });
    const minE = Math.min(...series.map((s) => s.e ?? 100));
    const minC = Math.min(...series.map((s) => s.c ?? 100));
    const ro = decision?.input_summary.risk_outlet as { forecast?: unknown; shortage?: string } | undefined;
    const side: "e" | "c" = ro?.shortage === "cash" ? "c" : ro?.shortage === "efloat" ? "e" : minC < minE ? "c" : "e";
    const dt = decision?.tick ?? null;
    let forecast: Map<number, number> | null = null;
    let forecastProv: "SIMULATED" | "ASSUMED" = "ASSUMED";
    if (dt != null) {
      const raw = decision?.input_summary.forecast ?? ro?.forecast;
      const fc = Array.isArray(raw) ? raw.filter((v): v is number => typeof v === "number") : [];
      const cap = side === "c" ? outlet?.cash_capacity_usd : outlet?.efloat_capacity_usd;
      if (fc.length && cap) {
        forecast = new Map(fc.map((v, i) => [dt + 1 + i, Math.max(0, (v / cap) * 100)]));
        forecastProv = "SIMULATED";
      } else {
        const pts = series.filter((s) => s.tick <= dt && s.tick > dt - 5).map((s) => s[side] ?? 0);
        if (pts.length >= 2) {
          const slope = Math.min(-0.4, (pts[pts.length - 1] - pts[0]) / (pts.length - 1));
          const start = pts[pts.length - 1];
          forecast = new Map(Array.from({ length: 17 }, (_, i) => [dt + i, Math.max(0, start + slope * i)]));
        }
      }
    }
    const lastTick = Math.min(LAST_TICK, Math.max(snap.tick, dt != null ? dt + 16 : 0));
    const data = Array.from({ length: lastTick + 1 }, (_, t) => {
      const s = series.find((x) => x.tick === t);
      const v = s ? s[side] : null;
      return {
        t: simTime(t),
        actual: v != null && (dt == null || t <= dt) ? v : null,
        after: v != null && dt != null && t >= dt ? v : null,
        forecast: forecast?.get(t) ?? null,
      };
    });
    return { data, side, dt, forecastProv };
  }, [bundle, snap, selected, decision, outlet]);

  if (!bundle || !snap) return null;
  const k = snap.kpis;
  const evs = snap.events.filter((e) => e.agent === "liquidity" && e.lane === "afn");
  const holds = evs.filter((e) => e.type === "hold").length;
  const highlight = new Set(snap.cases.flatMap((c) => c.outlets));
  const tickMs = view === "live" ? 1500 : tour.active ? 280 : 1000 / speed;

  return (
    <>
      <PageHead title="Liquidity" question="What does the agent do? It forecasts shortages and moves e-float or cash before outlets run dry."
        right={<span className="afn-small afn-muted">Model chooses · code computes · gateway limits</span>} />
      <div className="afn-grid" style={{ gridTemplateColumns: "repeat(6, minmax(0,1fr))", gap: 14 }}>
        <Stat label="Float-outs avoided" value={k ? k.baseline.floatouts - k.afn.floatouts : null} fmt={fmtInt} color={palette.green} prov="SIMULATED" />
        <Stat label="Float-out rate AFN" value={k?.afn.floatout_rate ?? null} fmt={(v) => fmtPct(v, 1)} color={palette.teal} prov="SIMULATED" />
        <Stat label="E-float transfers" value={evs.filter((e) => e.type === "transfer").length} fmt={fmtInt} prov="MEASURED" />
        <Stat label="Van dispatches" value={evs.filter((e) => e.type === "van_dispatched").length} fmt={fmtInt} prov="MEASURED" />
        <Stat label="Holds for fraud risk" value={holds} fmt={fmtInt} color={holds ? palette.amber : undefined} prov="MEASURED" />
        <Stat label="Lost fees avoided" value={k ? k.baseline.lost_fees_usd - k.afn.lost_fees_usd : null} fmt={(v) => fmtUsd(v)} color={palette.green} prov="SIMULATED" />
      </div>
      <div className="afn-grid g-main-side">
        <div className="afn-map-panel" style={{ minHeight: 560 }}>
          <div style={{ position: "absolute", left: 20, top: 16, zIndex: 2, color: "#fff" }}>
            <div style={{ fontSize: 12, letterSpacing: "0.14em", textTransform: "uppercase", fontWeight: 800, color: palette.tealBright }}>Float map · {snap.simTime}</div>
            <div style={{ fontSize: 13, color: "rgba(255,255,255,0.7)" }}>Click an outlet to see its balance and the agent's decision.</div>
          </div>
          <div style={{ padding: "50px 12px 44px" }}>
            <KenyaMap bundle={bundle} snap={snap} bounds={BOUNDS_SOUTH} selected={selected} onSelect={(id) => { setSel(id); setSelDecision(null); }}
              highlight={highlight} showTrails arcWindow={2} tickMs={tickMs} height={540} />
          </div>
          <div style={{ position: "absolute", left: 20, bottom: 14, right: 20 }}><MapLegend /></div>
        </div>
        <Card title="Outlets under pressure today" sub="Ranked by time spent low or out of float, plus agent actions." style={{ display: "flex", flexDirection: "column" }}>
          <div className="afn-scroll" style={{ maxHeight: 470 }}>
            {atRisk.map((id) => {
              const st = snap.outletState.get(id);
              const o = bundle.outlets.find((x) => x.outlet_id === id);
              const acts = liqDecisions.filter((d) => d.ref === id).length;
              return (
                <button key={id} className={`afn-list-btn ${selected === id ? "sel" : ""}`} onClick={() => { setSel(id); setSelDecision(null); }}>
                  <span className="afn-dot" style={{ width: 10, height: 10, background: st ? outletStateColors[st.state] : palette.baseline }} />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="afn-row" style={{ gap: 6 }}>
                      <b style={{ color: palette.navy }}>{id}</b>
                      <span className="afn-small afn-muted" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                        {o?.name} · {bundle.towns.find((t) => t.town_id === o?.town_id)?.name}
                      </span>
                    </div>
                    <div className="afn-row" style={{ gap: 6, marginTop: 4 }}>
                      <span className="afn-small afn-muted" style={{ width: 44 }}>e-float</span>
                      <div className="afn-kpi-bar" style={{ flex: 1, height: 5 }}><div style={{ width: `${(st?.e ?? 0) * 100}%`, background: palette.teal }} /></div>
                      <span className="afn-small afn-muted" style={{ width: 30 }}>cash</span>
                      <div className="afn-kpi-bar" style={{ flex: 1, height: 5 }}><div style={{ width: `${(st?.c ?? 0) * 100}%`, background: palette.amber }} /></div>
                    </div>
                  </div>
                  {acts ? <span className="afn-tag" style={{ background: palette.tealSoft, color: palette.teal }}>{acts} action{acts > 1 ? "s" : ""}</span> : null}
                </button>
              );
            })}
            {!atRisk.length ? <div className="afn-empty">No outlet under pressure yet.</div> : null}
          </div>
          {liqDecisions.length ? (
            <>
              <div className="afn-section-label">Decisions today</div>
              <div className="afn-row afn-wrap" style={{ gap: 4 }}>
                {liqDecisions.map((d) => (
                  <button key={d.decision_id} className="afn-why" style={d.decision_id === decision?.decision_id ? { background: palette.teal, color: "#fff" } : undefined}
                    onClick={() => { setSel(d.ref ?? outletFromText(d.rationale)); setSelDecision(d.decision_id); }}>
                    {d.sim_time}
                  </button>
                ))}
              </div>
            </>
          ) : null}
        </Card>
      </div>
      <div className="afn-grid g-main-side">
        <Card title={outlet ? `${outlet.outlet_id} · ${outlet.name} · ${chart?.side === "c" ? "cash" : "e-float"} balance` : "Outlet balance"}
          sub="Actual, forecast at decision time and after the intervention (percent of capacity)."
          right={chart?.dt != null ? <ProvenanceChip p={chart.forecastProv} note={chart.forecastProv === "ASSUMED" ? "Forecast line approximated in the UI from the recent trend (no forecast in the decision record)." : "Forecast from the core forecaster at decision time."} /> : <ProvenanceChip p="SIMULATED" />}>
          {chart ? (
            <div style={{ height: 300 }}>
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={chart.data} margin={{ top: 14, right: 16, left: 0, bottom: 0 }}>
                  <CartesianGrid stroke="#EEF1F5" vertical={false} />
                  <XAxis dataKey="t" tick={{ fontSize: 11, fill: palette.muted }} interval={7} tickLine={false} />
                  <YAxis domain={[0, 100]} tickFormatter={(v: number) => `${v}%`} tick={{ fontSize: 11, fill: palette.muted }} width={42} tickLine={false} axisLine={false} />
                  <ReferenceArea y1={0} y2={MIN_RESERVE} fill={palette.red} fillOpacity={0.06} />
                  <ReferenceLine y={MIN_RESERVE} stroke={palette.red} strokeDasharray="4 3" label={{ value: "Minimum reserve 10% (ASSUMED)", position: "insideTopRight", fill: palette.red, fontSize: 11 }} />
                  {chart.dt != null ? <ReferenceLine x={simTime(chart.dt)} stroke={palette.navy} label={{ value: "Agent decides", position: "top", fill: palette.navy, fontSize: 11, fontWeight: 700 }} /> : null}
                  <Tooltip formatter={(v: unknown, n: unknown) => [`${Number(v).toFixed(0)}%`, String(n)]} contentStyle={{ borderRadius: 10, fontSize: 12.5 }} />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Line name="Actual" dataKey="actual" stroke={palette.navy} strokeWidth={2.5} dot={false} isAnimationActive={false} connectNulls />
                  <Line name="Forecast without action" dataKey="forecast" stroke={palette.amber} strokeWidth={2.5} strokeDasharray="6 4" dot={false} isAnimationActive={false} connectNulls />
                  <Line name={decision?.tool_calls.some((t) => t.verdict === "executed" && t.tool !== "hold") ? "After intervention" : "After the decision"} dataKey="after" stroke={palette.green} strokeWidth={3} dot={false} isAnimationActive={false} connectNulls />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          ) : <div className="afn-empty">Select an outlet.</div>}
        </Card>
        <DecisionCard d={decision} />
      </div>
    </>
  );
}
