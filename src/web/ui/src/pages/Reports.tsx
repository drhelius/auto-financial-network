import { Fragment } from "react";
import { fmt, useLive, usePoll } from "../api";
import type { Report } from "../api";
import { Icon } from "../components/icons";
import { Page } from "../components/Page";
import { Chip, SectionTitle } from "../components/ui";

function sourceOf(s: string): string {
  return s.replace(/\./g, " › ").replace(/_/g, " ");
}

function Narrative({ r }: { r: Report }) {
  const parts = (r.narrative ?? "").split(/(\{\w+\})/);
  return (
    <p className="doc-text">
      {parts.map((p, i) => {
        const m = /^\{(\w+)\}$/.exec(p);
        if (!m) return <Fragment key={i}>{p}</Fragment>;
        const f = r.figures?.[m[1]];
        if (!f) return <span key={i} className="fig missing">{p}</span>;
        return <span key={i} className="fig" tabIndex={0}>{f.value}<em>Computed by code · {sourceOf(f.source)}</em></span>;
      })}
    </p>
  );
}

export function Reports() {
  const { frame } = useLive();
  const reports = usePoll<Report[]>(frame ? "/reports" : null, 2000) ?? [];
  const cbk = reports.find((r) => r.kind === "cbk" && r.narrative);
  const strs = reports.filter((r) => r.kind === "str");
  const drafts = reports.filter((r) => r.narrative);
  const verified = drafts.filter((r) => r.verified).length;
  return (
    <Page title="Is the regulator report right?" tone="good" agent="reporting" decisionsTitle="Latest reporting decisions"
      answer={drafts.length ? "Yes: every figure is computed by code, and a person submits the report"
        : "The daily return is drafted at the end of the day. The agent never types a number"}
      stats={[
        { label: "Drafts today", value: drafts.length, format: fmt.int, tone: "plain" },
        { label: "Verified by code", value: verified, format: fmt.int, tone: "with" },
        { label: "Figures typed by the model", value: 0, format: fmt.int, tone: "plain", sub: "Every number is a placeholder" },
      ]}>
      <section className="card hero hero-doc">
        <div className="doc">
          <div className="doc-head">
            <div>
              <div className="doc-kicker">Central Bank of Kenya</div>
              <h2>Daily agent-network return</h2>
              <div className="muted">Draft prepared by the Reporting agent</div>
            </div>
            {cbk?.verified && (
              <div className="stamp"><Icon name="check" size={18} />Verified by code<small>A person submits it</small></div>
            )}
          </div>
          {cbk ? <Narrative r={cbk} /> : (
            <div className="doc-skeleton"><i /><i /><i className="short" /><i /><i className="short" /></div>
          )}
          {cbk && <p className="muted doc-hint">Hover a highlighted figure to see where it comes from.</p>}
        </div>
        <div className="doc-side">
          <SectionTitle>Suspicious transaction reports</SectionTitle>
          {strs.length === 0 && <p className="muted">A report is drafted after a suspension is approved.</p>}
          {strs.map((r) => (
            <div key={r.id} className="str-row">
              <div><b>{r.case ?? r.id}</b><div className="muted">{r.figures?.outlets?.value ?? ""}</div></div>
              <Chip tone={r.verified ? "good" : "quiet"}>{r.verified ? "Draft · verified" : "Due"}</Chip>
            </div>
          ))}
        </div>
      </section>
    </Page>
  );
}
