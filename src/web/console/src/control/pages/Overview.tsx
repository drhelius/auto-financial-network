import { AnimatePresence, motion } from "motion/react";
import { useMemo } from "react";
import { AgentCards } from "../components/AgentCards";
import { KenyaMap, MapLegend } from "../components/KenyaMap";
import { BOUNDS_KENYA } from "../components/kenya";
import { KpiTile } from "../components/Kpi";
import { TrendChart } from "../components/TrendChart";
import { Card, EventRow } from "../components/ui";
import { ProvenanceChip } from "../../shared/Chips";
import { fmtDate, fmtInt, fmtUsd, titleCase } from "../../shared/format";
import { NumberCounter } from "../../shared/NumberCounter";
import { outletStateColors, palette } from "../../shared/theme";
import { aggregateKpis, KPI_DEFS, kpiValue, netValue } from "../state/derive";
import { useAfn } from "../state/store";

function Hero() {
  const { bundle, snap, view, speed, tour } = useAfn();
  if (!bundle || !snap) return null;
  const k = snap.kpis;
  const ticker = snap.events.filter((e) => e.lane === "afn" && e.type !== "tick").slice(-6).reverse();
  const counts = snap.stateCounts;
  const suspendedBefore = bundle.frames[0]?.outlets.filter((o) => o[3] === "suspended").length ?? 0;
  const tickMs = view === "live" ? 1500 : tour.active ? 280 : 1000 / speed;
  return (
    <section className="afn-hero">
      <div className="afn-hero-grid">
        <div style={{ position: "relative", padding: "18px 10px 46px 18px", minHeight: 500 }}>
          <div style={{ position: "absolute", left: 24, top: 20, zIndex: 2 }}>
            <h2>The network</h2>
            <div style={{ fontSize: 15, color: "rgba(255,255,255,0.72)", marginTop: 4 }}>
              {bundle.outlets.length} outlets · {bundle.super_agents.length} super-agents · {bundle.vans.length} cash vans · {bundle.towns.length} towns
            </div>
          </div>
          <KenyaMap bundle={bundle} snap={snap} bounds={BOUNDS_KENYA} tickMs={tickMs} height={520} />
          <div style={{ position: "absolute", left: 24, bottom: 16, right: 16 }}><MapLegend /></div>
        </div>
        <div style={{ padding: "26px 28px 24px 8px", display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="afn-row" style={{ alignItems: "flex-end", gap: 14 }}>
            <div>
              <h2>{bundle.day.kind === "featured" ? `Featured day · ${titleCase(bundle.day.scenario)}` : `${titleCase(bundle.day.kind)} day · ${titleCase(bundle.day.scenario)}`}</h2>
              <div style={{ fontSize: 14, color: "rgba(255,255,255,0.65)", marginTop: 3 }}>{fmtDate(bundle.day.date, { weekday: "long", day: "numeric", month: "long" })} · day {bundle.day.day_index}</div>
            </div>
            <div className="afn-spacer" />
            <div style={{ fontSize: 54, fontWeight: 800, letterSpacing: "-0.04em", fontVariantNumeric: "tabular-nums", lineHeight: 0.9 }}>{snap.simTime}</div>
          </div>
          <div className="afn-row afn-wrap" style={{ gap: 8 }}>
            {(["ok", "low", "floatout", "watch", "suspended"] as const).map((s) => (
              <span key={s} className="afn-status" style={{ background: "rgba(255,255,255,0.07)", color: "#fff", fontWeight: 600 }}>
                <span className="afn-dot" style={{ background: outletStateColors[s], boxShadow: `0 0 8px ${outletStateColors[s]}` }} />
                <b style={{ fontVariantNumeric: "tabular-nums" }}>{counts[s]}</b> {s === "floatout" ? "float-out" : s}
                {s === "suspended" && suspendedBefore > 0 ? <span style={{ opacity: 0.6 }}>({suspendedBefore} before today)</span> : null}
              </span>
            ))}
          </div>
          <div className="afn-grid g-2" style={{ gap: 10 }}>
            <div className="afn-hero-stat">
              <div className="lbl">Transactions today</div>
              <div className="val"><NumberCounter value={k?.afn.transactions} format={fmtInt} /></div>
            </div>
            <div className="afn-hero-stat">
              <div className="lbl">Value moved</div>
              <div className="val"><NumberCounter value={k?.afn.transactions_value_usd} format={(v) => fmtUsd(v, { compact: true })} /></div>
            </div>
            <div className="afn-hero-stat">
              <div className="lbl">Float-outs avoided</div>
              <div className="val" style={{ color: k && k.baseline.floatouts < k.afn.floatouts ? palette.redBright : palette.greenBright }}>
                <NumberCounter value={k ? k.baseline.floatouts - k.afn.floatouts : null} format={fmtInt} />
              </div>
            </div>
            <div className="afn-hero-stat">
              <div className="lbl">Fraud loss avoided</div>
              <div className="val" style={{ color: k && k.baseline.fraud_loss_usd < k.afn.fraud_loss_usd ? palette.redBright : palette.greenBright }}>
                <NumberCounter value={k ? k.baseline.fraud_loss_usd - k.afn.fraud_loss_usd : null} format={(v) => fmtUsd(v)} />
              </div>
            </div>
          </div>
          <div className="afn-row" style={{ gap: 8 }}>
            <span style={{ fontSize: 11.5, letterSpacing: "0.1em", textTransform: "uppercase", color: "rgba(255,255,255,0.6)", fontWeight: 700 }}>Vs. baseline lane, same world</span>
            <div className="afn-spacer" />
            <ProvenanceChip p="SIMULATED" small />
          </div>
          <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
            <h2 style={{ fontSize: 11.5, marginBottom: 4 }}>Agent activity</h2>
            <div style={{ overflow: "hidden" }}>
              <AnimatePresence initial={false}>
                {ticker.map((e) => (
                  <motion.div key={e.seq} layout initial={{ opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.35 }}>
                    <EventRow ev={e} decisions={snap.decisions} dark />
                  </motion.div>
                ))}
              </AnimatePresence>
              {!ticker.length ? <div style={{ color: "rgba(255,255,255,0.5)", fontSize: 13, padding: "8px 0" }}>Quiet so far. Agents act only when a decision is needed.</div> : null}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

function ValueBanner() {
  const { days } = useAfn();
  const live = days.filter((d) => d.rollout === "live" && d.kpis && !(d.kind === "live" && d.status === "open"));
  const v = netValue(live);
  if (!live.length) return null;
  return (
    <motion.section className="afn-card" initial={{ opacity: 0 }} animate={{ opacity: 1 }}
      style={{ background: `linear-gradient(120deg, ${palette.navy}, #17405A 60%, ${palette.teal})`, color: "#fff", display: "flex", alignItems: "center", gap: 28, padding: "20px 26px" }}>
      <div>
        <div style={{ fontSize: 12, letterSpacing: "0.14em", textTransform: "uppercase", color: palette.tealBright, fontWeight: 800 }}>
          Net value since go-live · {live.length} days · {fmtDate(live[0].date, { day: "numeric", month: "short" })} to {fmtDate(live[live.length - 1].date, { day: "numeric", month: "short" })}
        </div>
        <div style={{ fontSize: 50, fontWeight: 800, letterSpacing: "-0.03em", lineHeight: 1.05 }}>
          <NumberCounter value={v.net} format={(x) => fmtUsd(x)} duration={1.4} />
        </div>
        <div style={{ fontSize: 13, color: "rgba(255,255,255,0.75)" }}>on a simulated 120-outlet network · not a forecast</div>
      </div>
      <div className="afn-spacer" />
      {[
        ["Lost fees avoided", v.fees, "+"],
        ["Fraud losses avoided", v.fraud, "+"],
        v.interventions <= 0 ? ["Intervention cost saved", -v.interventions, "+"] : ["Extra interventions", -v.interventions, ""],
        ["Model cost", -v.models, ""],
      ].map(([l, x, s]) => (
        <div key={l as string} style={{ minWidth: 150 }}>
          <div style={{ fontSize: 11.5, letterSpacing: "0.08em", textTransform: "uppercase", color: "rgba(255,255,255,0.65)", fontWeight: 700 }}>{l}</div>
          <div style={{ fontSize: 24, fontWeight: 800, color: (x as number) >= 0 ? palette.greenBright : "#FFB4AA" }}>
            {s}{fmtUsd(x as number)}
          </div>
        </div>
      ))}
      <ProvenanceChip p="SIMULATED" note="Model cost is MEASURED per day; intervention unit costs are ASSUMED." />
    </motion.section>
  );
}

function KpiRow() {
  const { view, snap, days } = useAfn();
  const { kpis, scope } = useMemo(() => {
    if (view === "trend") {
      const live = days.filter((d) => d.rollout === "live" && !(d.kind === "live" && d.status === "open"));
      return { kpis: aggregateKpis(live), scope: `${live.length} days since go-live` };
    }
    return { kpis: snap?.kpis ?? null, scope: `today to ${snap?.simTime ?? ""}` };
  }, [view, snap, days]);
  return (
    <div className="afn-grid g-4">
      {KPI_DEFS.map((d, i) => <KpiTile key={d.id} k={kpiValue(d, kpis)} scope={scope} index={i} />)}
    </div>
  );
}

function LatestDecisions() {
  const { snap } = useAfn();
  if (!snap) return null;
  const evs = snap.events.filter((e) => e.lane === "afn" && (e.agent || e.severity !== "info") && e.type !== "tick").slice(-9).reverse();
  return (
    <Card title="Latest decisions and actions" sub="Every action has a Why? with the full decision record.">
      <AnimatePresence initial={false}>
        {evs.map((e) => (
          <motion.div key={e.seq} layout initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            <EventRow ev={e} decisions={snap.decisions} />
          </motion.div>
        ))}
      </AnimatePresence>
      {!evs.length ? <div className="afn-empty">No decisions yet at this time of day.</div> : null}
    </Card>
  );
}

export function OverviewPage() {
  const { view } = useAfn();
  if (view === "trend") {
    return (
      <>
        <ValueBanner />
        <KpiRow />
        <TrendChart height={330} />
        <Hero />
        <AgentCards />
        <LatestDecisions />
      </>
    );
  }
  return (
    <>
      <Hero />
      <KpiRow />
      <AgentCards />
      <div className="afn-grid g-main-side">
        <TrendChart height={330} compact />
        <LatestDecisions />
      </div>
    </>
  );
}
