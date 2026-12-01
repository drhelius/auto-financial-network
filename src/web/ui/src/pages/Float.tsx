import { useMemo } from "react";
import { fmt, useLive } from "../api";
import type { Frame } from "../api";
import { KenyaMap, MapLegend } from "../components/KenyaMap";
import { Legend, LineChart } from "../components/LineChart";
import { Page } from "../components/Page";
import { Chip, SectionTitle } from "../components/ui";
import { fmtChange, hourOf, pctChange, STATUS } from "../util";

function hourly(frames: Frame[], lane: string): { labels: string[]; values: number[] } {
  const last = new Map<number, number>();
  frames.forEach((f) => last.set(hourOf(f.clock), f.lanes[lane]?.failed ?? 0));
  const hours = [...last.keys()].sort((a, b) => a - b);
  let prev = 0;
  const values = hours.map((h) => { const v = (last.get(h) ?? 0) - prev; prev = last.get(h) ?? 0; return v; });
  return { labels: hours.map((h) => `${String(h).padStart(2, "0")}h`), values };
}

function Pressure() {
  const { frame, world } = useLive();
  const rows = useMemo(() => {
    if (!frame || !world) return [];
    return frame.lanes.afn.outlets
      .map((o, i) => ({ o, w: world.outlets[i], low: Math.min(o[0], o[1]) }))
      .filter((r) => r.o[2] !== 4)
      .sort((a, b) => a.low - b.low)
      .slice(0, 8);
  }, [frame, world]);
  const townName = (id: string) => world?.towns.find((t) => t.id === id)?.name ?? id;
  return (
    <div className="pressure">
      <SectionTitle>Outlets under pressure</SectionTitle>
      {rows.map(({ o, w }) => (
        <div className="pressure-row" key={w.id}>
          <div className="pressure-name"><b>{w.name}</b><span className="muted">{townName(w.town)}</span></div>
          <div className="bars">
            <div className="bar-line"><span>Cash</span><i><u className={o[0] < 0.2 ? "low" : ""} style={{ width: `${o[0] * 100}%` }} /></i></div>
            <div className="bar-line"><span>E-float</span><i><u className={o[1] < 0.2 ? "low" : ""} style={{ width: `${o[1] * 100}%` }} /></i></div>
          </div>
          <Chip tone={o[2] === 2 ? "refused" : o[2] === 5 ? "info" : o[2] === 1 || (o[2] === 0 && Math.min(o[0], o[1]) < 0.25) ? "warn" : "quiet"}>
            {o[2] === 0 && Math.min(o[0], o[1]) < 0.25 ? "Running low" : STATUS[o[2]].name}
          </Chip>
        </div>
      ))}
    </div>
  );
}

export function Float() {
  const { frame, frames } = useLive();
  const b = frame?.lanes.baseline;
  const a = frame?.lanes.afn;
  const change = pctChange(b?.failed, a?.failed, 30);
  const without = useMemo(() => hourly(frames, "baseline"), [frames]);
  const withAfn = useMemo(() => hourly(frames, "afn"), [frames]);
  const answer = change == null ? "Too early to compare: the day has only just begun"
    : change < 0 ? `Yes: ${Math.round(-change * 100)}% fewer customers turned away than without AFN`
      : "Not yet: more customers have been turned away than without AFN so far";
  return (
    <Page title="Does every outlet have cash when customers arrive?" answer={answer}
      tone={change == null ? "neutral" : change < 0 ? "good" : "warn"} agent="float" decisionsTitle="Latest refills and checks"
      filter={(d) => d.choice?.kind !== "wait"}
      stats={[
        { label: "Customers turned away · without AFN", value: b?.failed, format: fmt.int, tone: "without" },
        { label: "Customers turned away · with AFN", value: a?.failed, format: fmt.int, tone: "with",
          sub: change == null ? "target −50%" : <>{fmtChange(change)} · target −50%</> },
        { label: "Refills sent", value: a ? a.transfers + a.vans : null, format: fmt.int, tone: "plain",
          sub: a ? `${a.vans} van visits · ${a.transfers} transfers` : undefined },
      ]}>
      <section className="card hero hero-float">
        <div className="hero-map">
          <KenyaMap />
          <MapLegend compact />
        </div>
        <div className="hero-side">
          <div className="chart-block">
            <SectionTitle right={<Legend items={[{ name: "Without AFN", kind: "without" }, { name: "With AFN", kind: "with" }]} />}>
              Customers turned away per hour
            </SectionTitle>
            <LineChart labels={withAfn.labels}
              series={[{ name: "Without AFN", kind: "without", values: without.values },
                { name: "With AFN", kind: "with", values: withAfn.values }]} />
          </div>
          <Pressure />
        </div>
      </section>
    </Page>
  );
}
