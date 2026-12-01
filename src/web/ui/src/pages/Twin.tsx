import { useState } from "react";
import { fmt, usePoll } from "../api";
import type { Evidence } from "../api";
import { Icon } from "../components/icons";
import { Legend, LineChart } from "../components/LineChart";
import type { Band, Series } from "../components/LineChart";
import { Page } from "../components/Page";
import { Chip, SectionTitle } from "../components/ui";
import { dayLabel, fmtChange, pctChange } from "../util";

const usdShort = (n: number) => (n >= 1000 ? `$${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : `$${Math.round(n)}`);

const METRICS = [
  { key: "failed", label: "Customers turned away", fmt: (n: number) => fmt.int(n) },
  { key: "fraud_loss", label: "Fraud losses", fmt: usdShort },
  { key: "contacts", label: "Contacts reaching staff", fmt: (n: number) => fmt.int(n) },
  { key: "kyc_median_h", label: "Onboarding time", fmt: (n: number) => fmt.hours(n) },
] as const;

function Empty() {
  return (
    <section className="card hero hero-empty-card">
      <Icon name="chart" size={44} color="var(--azure)" />
      <h3>The twin has not run yet</h3>
      <p className="muted">The 61-day evidence run has not been recorded on this system.</p>
    </section>
  );
}

export function Twin() {
  const ev = usePoll<Evidence>("/evidence", 10000);
  const [mk, setMk] = useState<(typeof METRICS)[number]["key"]>("failed");
  const metric = METRICS.find((m) => m.key === mk) ?? METRICS[0];
  const days = ev?.days ?? [];
  let body = <Empty />;
  let answer = "The recorded evidence run is not available.";
  let tone: "good" | "warn" = "warn";

  if (ev?.available && days.length > 0 && ev.kpis && ev.calendar) {
    const cal = ev.calendar;
    const lanes = ev.lanes ?? ["baseline", "afn"];
    const val = (lane: string, d: (typeof days)[number]): number | null => {
      const l = d.lanes[lane];
      if (!l) return null;
      const v = (l as unknown as Record<string, number | null>)[mk];
      return v == null ? null : v;
    };
    const series: Series[] = [
      { name: "Without AFN", kind: "without", values: days.map((d) => val("baseline", d)) },
      ...(lanes.includes("rules") ? [{ name: "Rules only", kind: "rules" as const, values: days.map((d) => val("rules", d)) }] : []),
      { name: "With AFN", kind: "with", values: days.map((d) => val("afn", d)) },
    ];
    const bands: Band[] = [
      { from: 0, to: cal.shadow_from - 1.5, label: "Agents off", fill: "rgba(138,144,168,0.08)" },
      { from: cal.shadow_from - 1.5, to: cal.live_from - 1.5, label: "Shadow", fill: "rgba(123,92,245,0.09)" },
      { from: cal.live_from - 1.5, to: days.length - 1, label: "Live", fill: "rgba(47,91,234,0.07)" },
    ];
    const b = ev.kpis.baseline;
    const a = ev.kpis.afn;
    const rows = [
      { name: "Customers turned away", target: "−50%", change: pctChange(b.float_out_rate, a.float_out_rate), goal: -0.5,
        detail: `${fmt.pct(b.float_out_rate, 2)} to ${fmt.pct(a.float_out_rate, 2)} of transactions` },
      { name: "Fraud losses", target: "−35%", change: pctChange(b.fraud_loss, a.fraud_loss), goal: -0.35,
        detail: `${fmt.usd(b.fraud_loss)} to ${fmt.usd(a.fraud_loss)}` },
      { name: "Contacts reaching staff", target: "−40%", change: pctChange(b.contacts, a.contacts), goal: -0.4,
        detail: `${fmt.int(b.contacts)} to ${fmt.int(a.contacts)}` },
      { name: "Onboarding time", target: "within 48 h", change: null, goal: 0,
        detail: `median ${fmt.hours(a.kyc_median_h)} (was ${fmt.hours(b.kyc_median_h)}) · 9 in 10 within ${fmt.hours(a.kyc_p90_h)}` },
    ];
    const met = (r: (typeof rows)[number]) =>
      (r.name === "Onboarding time" ? (a.kyc_median_h ?? 1e9) <= 48 : r.change != null && r.change <= r.goal);
    const t = pctChange(b.float_out_rate, a.float_out_rate);
    const f = pctChange(b.fraud_loss, a.fraud_loss);
    answer = `Yes: over ${a.days} live days, customers turned away fell ${t == null ? "–" : Math.round(-t * 100)}% and fraud losses ${f == null ? "–" : Math.round(-f * 100)}%, in a simulation`;
    tone = "good";
    const step = Math.ceil(days.length / 10);
    body = (
      <div className="twin-grid">
        <section className="card hero hero-chart">
          <div className="tabs">
            {METRICS.map((m) => (
              <button key={m.key} className={`tab ${m.key === mk ? "active" : ""}`} onClick={() => setMk(m.key)}>{m.label}</button>
            ))}
            <span className="tabs-fill" />
            <Legend items={series.map((s) => ({ name: s.name, kind: s.kind }))} />
          </div>
          <div className="twin-chart">
            <LineChart series={series} bands={bands} labels={days.map((d) => dayLabel(d.date).replace(/^\w+ /, ""))}
              yFormat={metric.fmt} tickEvery={step} fillArea />
          </div>
          <p className="muted twin-foot">{days.length} simulated days, same customers in every line. Each point is one day.</p>
        </section>
        <div className="twin-side">
          <section className="card pad-card">
            <SectionTitle>Do we meet the four targets?</SectionTitle>
            {rows.map((r) => (
              <div className="score-row" key={r.name}>
                <div>
                  <b>{r.name}</b>
                  <div className="muted">Target {r.target} · {r.detail}</div>
                </div>
                <div className="score-right">
                  {r.change != null && <span className="score-change">{fmtChange(r.change)}</span>}
                  <Chip tone={met(r) ? "good" : "refused"}>{met(r) ? "Met" : "Missed"}</Chip>
                </div>
              </div>
            ))}
            <p className="muted score-foot">Measured over the live days only.</p>
          </section>
          <section className="honest">
            <h4><Icon name="warn" size={16} /> What a twin cannot tell you</h4>
            <ul>
              <li>Its parameters are assumed, not measured in the field.</li>
              <li>Every customer and outlet is synthetic.</li>
              <li>Real fraudsters adapt; the simulated ones do not.</li>
              <li>Only a pilot with real outlets shows the real effect.</li>
            </ul>
          </section>
        </div>
      </div>
    );
  }
  return <Page title="How do we know it works?" answer={answer} tone={tone} needsRun={false}>{body}</Page>;
}
