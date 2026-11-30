import {
  Badge,
  Button,
  Caption1,
  Popover,
  PopoverSurface,
  PopoverTrigger,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableHeader,
  TableHeaderCell,
  TableRow,
} from "@fluentui/react-components";
import { BeakerRegular } from "@fluentui/react-icons";
import type { EvalAgentResult, EvalRun } from "../../contracts";
import { agentColors } from "../../shared/theme";
import { api } from "../api";
import { useAction, usePoll, useSession } from "../session";
import { AGENT_LABEL, ErrorBar, ms, PageHeader, ReadOnlyNotice, Section, usd, useUi } from "../ui";

const fmtMetric = (k: string, v: number) =>
  /rate|accuracy|precision|recall|fidelity|share/i.test(k) && v <= 1 ? `${(v * 100).toFixed(1)}%` : String(+v.toFixed(3));

function ResultsTable({ rows, label }: { rows: EvalAgentResult[]; label: string }) {
  const s = useUi();
  return (
    <div style={{ overflowX: "auto" }}>
      <Table size="small" aria-label={label} style={{ minWidth: 1100 }}>
        <TableHeader>
          <TableRow>
            <TableHeaderCell style={{ width: 230 }}>Agent</TableHeaderCell>
            <TableHeaderCell style={{ width: 120 }}>Model</TableHeaderCell>
            <TableHeaderCell style={{ width: 60 }}>Cases</TableHeaderCell>
            <TableHeaderCell>Metrics</TableHeaderCell>
            <TableHeaderCell style={{ width: 80 }}>p50</TableHeaderCell>
            <TableHeaderCell style={{ width: 80 }}>p95</TableHeaderCell>
            <TableHeaderCell style={{ width: 80 }}>Cost</TableHeaderCell>
            <TableHeaderCell style={{ width: 90 }}>Failures</TableHeaderCell>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((r, i) => (
            <TableRow key={`${r.agent}-${r.model}-${i}`}>
              <TableCell>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  <span style={{ width: 10, height: 10, borderRadius: 5, background: agentColors[r.agent] }} />
                  {AGENT_LABEL[r.agent] ?? r.agent}
                </span>
              </TableCell>
              <TableCell className={s.mono}>{r.model}</TableCell>
              <TableCell className={s.num}>{r.cases}</TableCell>
              <TableCell>
                <div className={s.row} style={{ gap: 6, padding: "4px 0" }}>
                  {Object.entries(r.metrics).map(([k, v]) => (
                    <Badge key={k} appearance="tint" color="brand" size="small">
                      {k.replace(/_/g, " ")}: {fmtMetric(k, v)}
                    </Badge>
                  ))}
                </div>
              </TableCell>
              <TableCell className={s.num}>{ms(r.p50_ms)}</TableCell>
              <TableCell className={s.num}>{ms(r.p95_ms)}</TableCell>
              <TableCell className={s.num}>{usd(r.cost_usd, 3)}</TableCell>
              <TableCell>
                {r.failures.length === 0 ? (
                  <Caption1 className={s.muted}>none</Caption1>
                ) : (
                  <Popover withArrow>
                    <PopoverTrigger disableButtonEnhancement>
                      <Button size="small" appearance="subtle">
                        {r.failures.length} cases
                      </Button>
                    </PopoverTrigger>
                    <PopoverSurface style={{ maxWidth: 560 }}>
                      <pre className={s.pre}>{JSON.stringify(r.failures, null, 2)}</pre>
                    </PopoverSurface>
                  </Popover>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

export function EvalsPage() {
  const s = useUi();
  const { isOperator } = useSession();
  const { busy, run } = useAction();
  const latest = usePoll<EvalRun | null>(() => api.latestEvals(), 0);

  const start = async () => {
    const r = await run("Evaluation run", () => api.runEvals(), "Evaluation finished");
    if (r) latest.setData(r);
  };
  const ev = latest.data;

  return (
    <div className={s.page}>
      <PageHeader
        title="Evaluations"
        lead="Labelled datasets per agent (plus the support attack set) run against the deployed models: quality, latency and cost."
        actions={
          <Button appearance="primary" icon={<BeakerRegular />} onClick={start} disabled={!isOperator || busy !== null}>
            {busy ? "Running…" : "Run evaluations"}
          </Button>
        }
      />
      <ReadOnlyNotice />
      <ErrorBar error={latest.error} />
      {busy && <Spinner label="Running evaluations on the deployed models. This can take a few minutes." />}
      {!latest.loading && !ev && !busy && (
        <Section title="No results yet">
          <Caption1 className={s.muted}>Run the evaluations to score every agent on its dataset.</Caption1>
        </Section>
      )}
      {ev && (
        <>
          <Section title="Latest run">
            <div className={s.row} style={{ alignItems: "center" }}>
              <Caption1 className={s.muted}>Run at {new Date(ev.run_at).toLocaleString()}</Caption1>
              {Object.entries(ev.models).map(([agent, model]) => (
                <Badge key={agent} appearance="outline" size="small">
                  {agent}: {model}
                </Badge>
              ))}
            </div>
            <ResultsTable rows={ev.results} label="Results per agent" />
          </Section>
          {ev.bakeoff.length > 0 && (
            <Section title="Model bake-off">
              <ResultsTable rows={ev.bakeoff} label="Bake-off results" />
            </Section>
          )}
        </>
      )}
    </div>
  );
}
