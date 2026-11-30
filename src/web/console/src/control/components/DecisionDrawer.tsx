import {
  Button, DrawerBody, DrawerHeader, DrawerHeaderTitle, OverlayDrawer, Tooltip,
} from "@fluentui/react-components";
import { Dismiss24Regular, Open16Regular, Warning16Filled } from "@fluentui/react-icons";
import { motion } from "motion/react";
import type { DecisionRecord } from "../../contracts";
import { AgentAvatar } from "../../shared/AgentAvatar";
import { AGENT_META } from "../../shared/agents";
import { ProvenanceChip, VerdictChip } from "../../shared/Chips";
import { fmtInt, fmtMs, fmtUsd, humanize } from "../../shared/format";
import { palette } from "../../shared/theme";
import { useAfn } from "../state/store";

const SPAN_COLORS: Record<string, string> = {
  context: "#8AA4C8",
  "agent.decide": palette.teal,
  "gateway.decide": palette.navy,
};

function spanColor(name: string): string {
  if (SPAN_COLORS[name]) return SPAN_COLORS[name];
  if (name.startsWith("tool.")) return palette.amber;
  if (name.startsWith("workflow.")) return palette.violet;
  return "#7B8CA5";
}

function Value({ v }: { v: unknown }) {
  if (v == null) return <span className="afn-muted">-</span>;
  if (typeof v === "object") return <code className="afn-mono">{JSON.stringify(v)}</code>;
  return <>{String(v)}</>;
}

function KV({ obj }: { obj: Record<string, unknown> }) {
  const entries = Object.entries(obj);
  if (!entries.length) return <span className="afn-muted afn-small">(empty)</span>;
  return (
    <dl className="afn-kv">
      {entries.map(([k, v]) => (
        <div key={k} style={{ display: "contents" }}>
          <dt>{humanize(k)}</dt>
          <dd><Value v={v} /></dd>
        </div>
      ))}
    </dl>
  );
}

function OptionsTable({ options, output }: { options: Record<string, unknown>[]; output: Record<string, unknown> }) {
  const cols = Array.from(new Set(options.flatMap((o) => Object.keys(o))));
  const chosen = String(output.choice ?? output.option_id ?? output.option ?? "");
  return (
    <table className="afn-table">
      <thead><tr>{cols.map((c) => <th key={c}>{humanize(c)}</th>)}<th /></tr></thead>
      <tbody>
        {options.map((o, i) => {
          const isChosen = chosen && Object.values(o).some((v) => String(v) === chosen);
          return (
            <tr key={i} style={isChosen ? { background: palette.tealSoft } : undefined}>
              {cols.map((c) => <td key={c}><Value v={o[c]} /></td>)}
              <td>{isChosen ? <span className="afn-tag" style={{ background: palette.teal, color: "#fff" }}>chosen</span> : null}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function Waterfall({ d }: { d: DecisionRecord }) {
  const end = Math.max(d.latency_ms, ...d.spans.map((s) => s.start_ms + s.duration_ms), 1);
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  return (
    <div>
      <div className="afn-waterfall-row" style={{ fontSize: 11, color: palette.muted }}>
        <span />
        <div style={{ position: "relative", height: 14 }}>
          {ticks.map((t) => (
            <span key={t} style={{ position: "absolute", left: `${t * 100}%`, transform: t === 1 ? "translateX(-100%)" : t ? "translateX(-50%)" : undefined }}>
              {fmtMs(end * t)}
            </span>
          ))}
        </div>
        <span />
      </div>
      <div className="afn-waterfall-row">
        <span style={{ fontWeight: 700 }}>decision {d.decision_id}</span>
        <div className="afn-waterfall-bar"><div style={{ left: 0, width: `${(d.latency_ms / end) * 100}%`, background: "#C9D3E0" }} /></div>
        <span className="num" style={{ textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{fmtMs(d.latency_ms)}</span>
      </div>
      {d.spans.map((s, i) => (
        <div key={i} className="afn-waterfall-row">
          <span style={{ paddingLeft: 14, fontFamily: "Consolas, monospace", fontSize: 12 }}>{s.name}</span>
          <div className="afn-waterfall-bar">
            <motion.div initial={{ width: 0 }} animate={{ width: `${Math.max(0.6, (s.duration_ms / end) * 100)}%` }}
              transition={{ duration: 0.6, delay: 0.1 * i }}
              style={{ left: `${(s.start_ms / end) * 100}%`, background: spanColor(s.name) }} />
          </div>
          <span style={{ textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{fmtMs(s.duration_ms)}</span>
        </div>
      ))}
    </div>
  );
}

export function DecisionDrawer() {
  const { drawer: d, closeDrawer, links } = useAfn();
  const meta = d ? AGENT_META[d.agent] : null;
  return (
    <OverlayDrawer open={!!d} onOpenChange={(_, s) => { if (!s.open) closeDrawer(); }} position="end" size="large"
      style={{ width: "min(760px, 92vw)" }}>
      {d && meta ? (
        <>
          <DrawerHeader>
            <DrawerHeaderTitle action={<Button appearance="subtle" icon={<Dismiss24Regular />} onClick={closeDrawer} aria-label="Close" />}>
              <div className="afn-row" style={{ gap: 12 }}>
                <AgentAvatar agent={d.agent} size={40} />
                <div style={{ lineHeight: 1.2 }}>
                  <div style={{ fontSize: 19, fontWeight: 800, color: palette.navy }}>Why? · {meta.short} {d.role}</div>
                  <div className="afn-small afn-muted">{d.decision_id} · {d.date} {d.sim_time} · ref {d.ref ?? "-"}</div>
                </div>
              </div>
            </DrawerHeaderTitle>
          </DrawerHeader>
          <DrawerBody>
            <div className="afn-row afn-wrap" style={{ gap: 6 }}>
              <span className="afn-tag">model: {d.model ?? "none"}</span>
              <span className="afn-tag" style={d.brain === "foundry" ? { background: palette.tealSoft, color: palette.teal } : undefined}>
                brain: {d.brain === "foundry" ? "Foundry (live model)" : "rules (deterministic)"}
              </span>
              {d.degraded ? (
                <span className="afn-tag" style={{ background: palette.amberSoft, color: "#8A5A0B" }}>
                  <Warning16Filled /> degraded: rules fallback after model failure
                </span>
              ) : null}
            </div>

            <blockquote style={{ margin: "16px 0 0", padding: "12px 16px", borderLeft: `4px solid ${palette.teal}`, background: "#F5F9F9", borderRadius: "0 12px 12px 0", fontSize: 16, lineHeight: 1.5, color: palette.navy }}>
              {d.rationale || <span className="afn-muted">No rationale recorded.</span>}
            </blockquote>

            {d.options && d.options.length ? (
              <>
                <div className="afn-section-label">Options (computed by code)</div>
                <OptionsTable options={d.options} output={d.output} />
              </>
            ) : null}

            <div className="afn-section-label">Output</div>
            <KV obj={d.output} />

            <div className="afn-section-label">Tool calls through the Policy Gateway</div>
            <div className="afn-col">
              {d.tool_calls.length ? d.tool_calls.map((t, i) => (
                <div key={i} className={`afn-tool ${t.verdict === "denied" ? "denied" : ""}`}>
                  <div className="afn-row" style={{ gap: 8 }}>
                    <code className="afn-mono" style={{ fontWeight: 700, fontSize: 13 }}>{t.tool}</code>
                    <div className="afn-spacer" />
                    <VerdictChip verdict={t.verdict} ruleId={t.rule_id} />
                  </div>
                  {Object.keys(t.args).length ? <code className="afn-mono" style={{ color: palette.muted }}>{JSON.stringify(t.args)}</code> : null}
                  {t.message ? <div style={{ fontSize: 13, color: t.verdict === "denied" ? palette.red : palette.ink }}>{t.message}</div> : null}
                  {Object.keys(t.result).length ? <code className="afn-mono">→ {JSON.stringify(t.result)}</code> : null}
                </div>
              )) : <span className="afn-muted afn-small">No tool calls.</span>}
            </div>

            {d.citations.length ? (
              <>
                <div className="afn-section-label">Citations (checked against the policy library)</div>
                <div className="afn-row afn-wrap">
                  {d.citations.map((c) => <span key={c} className="afn-tag afn-policy">{c}</span>)}
                </div>
              </>
            ) : null}

            <div className="afn-section-label">What the model saw (pseudonymised)</div>
            <div style={{ background: "#F6F8FA", borderRadius: 12, padding: 12 }}>
              <KV obj={d.input_summary} />
            </div>

            <div className="afn-section-label">Cost and latency</div>
            <div className="afn-grid g-4" style={{ gap: 10 }}>
              {[
                ["Tokens in", fmtInt(d.tokens_in)],
                ["Tokens out", fmtInt(d.tokens_out)],
                ["Cost", fmtUsd(d.cost_usd, { cents: true })],
                ["Latency", fmtMs(d.latency_ms)],
              ].map(([l, v]) => (
                <div key={l} style={{ background: "#F6F8FA", borderRadius: 12, padding: "10px 12px" }}>
                  <div className="afn-small afn-muted" style={{ fontWeight: 700 }}>{l}</div>
                  <div style={{ fontSize: 20, fontWeight: 800, color: palette.navy }}>{v}</div>
                </div>
              ))}
            </div>
            <div className="afn-row" style={{ marginTop: 6 }}><ProvenanceChip p="MEASURED" small note="Recorded per call by the agents service." /></div>

            <div className="afn-section-label">Span waterfall</div>
            <Waterfall d={d} />
            <div className="afn-row afn-small afn-muted" style={{ marginTop: 10, gap: 8 }}>
              <span>trace</span>
              <code className="afn-mono">{d.trace_id ?? "none"}</code>
              {d.trace_id && links.appInsights ? (
                <Tooltip content="Open the trace in Application Insights" relationship="label">
                  <a href={links.appInsights} target="_blank" rel="noreferrer" style={{ color: palette.teal, display: "inline-flex", alignItems: "center", gap: 3 }}>
                    App Insights <Open16Regular />
                  </a>
                </Tooltip>
              ) : null}
            </div>
            <div style={{ height: 30 }} />
          </DrawerBody>
        </>
      ) : null}
    </OverlayDrawer>
  );
}
