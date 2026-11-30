import {
  Button,
  Caption1,
  Dropdown,
  Link,
  Option,
  Table,
  TableBody,
  TableCell,
  TableHeader,
  TableHeaderCell,
  TableRow,
} from "@fluentui/react-components";
import { ArrowClockwiseRegular, OpenRegular } from "@fluentui/react-icons";
import { useMemo, useState } from "react";
import type { DayKind, DaySummary } from "../../contracts";
import { api } from "../api";
import { usePoll } from "../session";
import { controlCenterLink, ErrorBar, KindBadge, PageHeader, pct, Section, Stat, StatusBadge, usd, useUi } from "../ui";

type Filter = DayKind | "all";

export function CalendarPage() {
  const s = useUi();
  const days = usePoll(() => api.days(), 10000);
  const [filter, setFilter] = useState<Filter>("all");

  const all = useMemo(() => (days.data ?? []).slice().sort((a, b) => b.date.localeCompare(a.date)), [days.data]);
  const rows = filter === "all" ? all : all.filter((d) => d.kind === filter);
  const count = (k: DayKind) => all.filter((d) => d.kind === k).length;
  const goLive = all.filter((d) => d.rollout === "live").at(-1);
  const totalCost = all.reduce((sum, d) => sum + (d.cost_usd ?? 0), 0);

  return (
    <div className={s.page}>
      <PageHeader
        title="Calendar"
        lead="Every stored day: history (rules brain), featured days and live days (live models)."
        actions={
          <Button icon={<ArrowClockwiseRegular />} onClick={days.reload}>
            Refresh
          </Button>
        }
      />
      <ErrorBar error={days.error} />
      <div className={s.stats}>
        <Stat label="Days" value={all.length} />
        <Stat label="History" value={count("history")} />
        <Stat label="Featured" value={count("featured")} />
        <Stat label="Live" value={count("live")} />
        <Stat label="AFN go-live" value={goLive?.date ?? "–"} hint={goLive ? `day ${goLive.day_index}` : undefined} />
        <Stat label="Model cost (all days)" value={usd(totalCost)} />
      </div>
      <Section
        title="Days"
        actions={
          <Dropdown
            aria-label="Filter by kind"
            value={filter === "all" ? "All kinds" : filter}
            selectedOptions={[filter]}
            onOptionSelect={(_, d) => setFilter((d.optionValue as Filter) ?? "all")}
            style={{ minWidth: 140 }}
          >
            <Option value="all">All kinds</Option>
            <Option value="history">history</Option>
            <Option value="featured">featured</Option>
            <Option value="live">live</Option>
          </Dropdown>
        }
      >
        {!days.loading && rows.length === 0 && (
          <Caption1 className={s.muted}>No days yet. Run a backfill or wait for first-start seeding to finish.</Caption1>
        )}
        {rows.length > 0 && (
          <div style={{ overflowX: "auto" }}>
            <Table size="small" aria-label="Days" style={{ minWidth: 1300 }}>
              <TableHeader>
                <TableRow>
                  <TableHeaderCell style={{ width: 110 }}>Date</TableHeaderCell>
                  <TableHeaderCell style={{ width: 50 }}>#</TableHeaderCell>
                  <TableHeaderCell style={{ width: 90 }}>Kind</TableHeaderCell>
                  <TableHeaderCell style={{ width: 80 }}>Brain</TableHeaderCell>
                  <TableHeaderCell style={{ width: 160 }}>Status</TableHeaderCell>
                  <TableHeaderCell style={{ width: 80 }}>Rollout</TableHeaderCell>
                  <TableHeaderCell style={{ width: 150 }}>Scenario</TableHeaderCell>
                  <TableHeaderCell style={{ width: 140 }}>Float-out base → AFN</TableHeaderCell>
                  <TableHeaderCell style={{ width: 90 }}>Model calls</TableHeaderCell>
                  <TableHeaderCell style={{ width: 80 }}>Cost</TableHeaderCell>
                  <TableHeaderCell style={{ width: 80 }}>Degraded</TableHeaderCell>
                  <TableHeaderCell style={{ width: 150 }} />
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((d: DaySummary) => (
                  <TableRow key={d.date}>
                    <TableCell className={s.mono}>{d.date}</TableCell>
                    <TableCell className={s.num}>{d.day_index}</TableCell>
                    <TableCell>
                      <KindBadge kind={d.kind} />
                    </TableCell>
                    <TableCell>{d.brain}</TableCell>
                    <TableCell>
                      <StatusBadge status={d.status} />
                    </TableCell>
                    <TableCell>{d.rollout}</TableCell>
                    <TableCell>{d.scenario}</TableCell>
                    <TableCell className={s.num}>
                      {d.kpis ? `${pct(d.kpis.baseline.floatout_rate)} → ${pct(d.kpis.afn.floatout_rate)}` : "–"}
                    </TableCell>
                    <TableCell className={s.num}>{d.model_calls}</TableCell>
                    <TableCell className={s.num}>{usd(d.cost_usd)}</TableCell>
                    <TableCell className={s.num}>{pct(d.degraded_share, 0)}</TableCell>
                    <TableCell>
                      <Link href={controlCenterLink(d.date)} target="_blank">
                        Control Center <OpenRegular style={{ verticalAlign: "middle" }} />
                      </Link>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </Section>
    </div>
  );
}
