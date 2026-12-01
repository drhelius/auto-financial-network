import { fmt, useLive, usePoll, CHECKS_OK } from "../api";
import type { Application } from "../api";
import { Icon } from "../components/icons";
import { Page } from "../components/Page";
import { Chip, SectionTitle } from "../components/ui";
import { fmtChange, pctChange, plain } from "../util";

const CHECK_NAMES: [string, string][] = [
  ["identity", "Identity"], ["documents", "Documents"], ["sanctions", "Sanctions"], ["duplicate", "Duplicate"], ["consent", "Consent"],
];

function outcome(a: Application): { tone: string; text: string } {
  if (a.checks.duplicate === "match") return { tone: "refused", text: "Shared with Fraud" };
  const spent = a.decided_h != null ? a.decided_h - a.arrived_h : null;
  if (a.status === "approved") return { tone: "good", text: `Approved in ${fmt.hours(spent)}` };
  if (a.status === "waiting_info") return { tone: "warn", text: "Asked for a document" };
  if (a.status === "escalated") return { tone: "info", text: "Sent to a reviewer" };
  if (a.status === "rejected") return { tone: "refused", text: "Rejected by a reviewer" };
  return { tone: "quiet", text: "Being checked" };
}

function AppCard({ a, town }: { a: Application; town: string }) {
  const out = outcome(a);
  const attention = CHECK_NAMES.filter(([k]) => !CHECKS_OK.has(a.checks[k]));
  const notes = Object.values(a.notes);
  const last = a.history[a.history.length - 1];
  return (
    <div className="app-card">
      <div className="app-top">
        <div><b>{a.id}</b><span className="muted"> · {town}</span></div>
        <Chip tone={out.tone}>{out.text}</Chip>
      </div>
      <div className="check-chips">
        {CHECK_NAMES.map(([k, label]) => {
          const ok = CHECKS_OK.has(a.checks[k]);
          return <Chip key={k} tone={ok ? "good" : "warn"} title={plain(a.checks[k] ?? "")}>{ok ? "✓" : "⚠"} {label}{ok ? "" : `: ${plain(a.checks[k] ?? "").toLowerCase()}`}</Chip>;
        })}
      </div>
      <p className="app-note">{attention.length ? (notes[0] ?? "Needs attention.") : "Every check passed."}</p>
      <p className="muted app-hist">{a.history.length} steps{last ? ` · ${last.what}` : ""}</p>
    </div>
  );
}

export function Kyc() {
  const { frame, world } = useLive();
  const apps = usePoll<Application[]>(frame ? "/applications" : null, 2000);
  const b = frame?.lanes.baseline;
  const a = frame?.lanes.afn;
  const change = pctChange(b?.kyc_median_h, a?.kyc_median_h);
  const today = (apps ?? []).filter((x) => x.day === frame?.n);
  const shown = (today.length ? today : apps ?? []).slice(0, 6);
  const town = (id: string) => world?.towns.find((t) => t.id === id)?.name ?? id;
  const ok = a?.kyc_median_h != null && a.kyc_median_h <= 48;
  const answer = a?.kyc_median_h == null ? "No outlet has been onboarded yet today"
    : ok ? `Within a day: median ${fmt.hours(a.kyc_median_h)} instead of ${fmt.hours(b?.kyc_median_h)}` : `Median ${fmt.hours(a.kyc_median_h)}, above the 48 h target`;
  return (
    <Page title="How fast is a new outlet onboarded?" answer={answer} tone={ok || a?.kyc_median_h == null ? "good" : "warn"}
      agent="kyc" decisionsTitle="Latest KYC decisions"
      stats={[
        { label: "Median onboarding · without AFN", value: b?.kyc_median_h, format: fmt.hours, tone: "without" },
        { label: "Median onboarding · with AFN", value: a?.kyc_median_h, format: fmt.hours, tone: "with",
          sub: `${change == null ? "" : `${fmtChange(change)} · `}target within 48 h` },
        { label: "Applications today", value: today.length || a?.kyc_received, format: fmt.int, tone: "plain",
          sub: `${a?.kyc_approved ?? 0} approved` },
      ]}>
      <section className="card hero hero-kyc">
        <SectionTitle>Today's applications</SectionTitle>
        {shown.length === 0 && (
          <div className="hero-empty"><Icon name="kyc" size={40} color="var(--violet)" /><h3>No application yet</h3>
            <p className="muted">New outlets appear here as they apply.</p></div>
        )}
        <div className="app-grid">{shown.map((x) => <AppCard key={x.id} a={x} town={town(x.town)} />)}</div>
      </section>
    </Page>
  );
}
