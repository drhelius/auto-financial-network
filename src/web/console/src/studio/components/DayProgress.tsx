import { Badge, Caption1, Link, ProgressBar, Text } from "@fluentui/react-components";
import { useEffect, useRef, useState } from "react";
import { TICKS_PER_DAY, type DaySummary, type Event, type Frame, type LiveStatus } from "../../contracts";
import { agentColors, palette } from "../../shared/theme";
import { api, errorMessage } from "../api";
import { usePoll } from "../session";
import { controlCenterLink, ErrorBar, pct, SEVERITY_COLOR, Stat, StatusBadge, usd, useUi } from "../ui";

const MAX_FEED = 200;

/** Progress of a featured or live day: ticks, decisions, cost so far, degraded share, events feed. */
export function DayProgress({ date }: { date: string }) {
  const s = useUi();
  const [events, setEvents] = useState<Event[]>([]);
  const [frame, setFrame] = useState<Frame | null>(null);
  const [live, setLive] = useState<LiveStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [counts, setCounts] = useState({ agent: 0, denied: 0, degraded: 0, approvals: 0, injections: 0 });
  const afterSeq = useRef(0);

  const summary = usePoll<DaySummary | undefined>(async () => (await api.days(date, date))[0], 3000, [date]);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    afterSeq.current = 0;
    setEvents([]);
    setFrame(null);
    setCounts({ agent: 0, denied: 0, degraded: 0, approvals: 0, injections: 0 });
    const tick = async () => {
      try {
        const page = await api.events(date, afterSeq.current);
        if (!alive) return;
        afterSeq.current = Math.max(afterSeq.current, page.last_seq);
        if (page.frame) setFrame(page.frame);
        setLive(page.live);
        setError(null);
        if (page.events.length) {
          setEvents((prev) => [...page.events.slice().reverse(), ...prev].slice(0, MAX_FEED));
          setCounts((c) => {
            const n = { ...c };
            for (const e of page.events) {
              if (e.agent) n.agent += 1;
              if (e.type === "gateway_denied") n.denied += 1;
              if (e.type === "degraded") n.degraded += 1;
              if (e.type === "approval_requested") n.approvals += 1;
              if (e.type === "injection") n.injections += 1;
            }
            return n;
          });
        }
      } catch (e) {
        if (alive) setError(errorMessage(e));
      } finally {
        if (alive) timer = setTimeout(tick, document.hidden ? 8000 : 2000);
      }
    };
    void tick();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [date]);

  const day = summary.data;
  const isThisDay = live?.date === date;
  const closed = day?.status === "closed" || day?.status === "interrupted";
  const tick = closed ? TICKS_PER_DAY : isThisDay ? live!.tick : frame?.tick ?? 0;
  const k = frame?.kpis_cum;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <ErrorBar error={error ?? summary.error} title="Progress unavailable" />
      <div className={s.row} style={{ alignItems: "center" }}>
        <Text weight="semibold">{date}</Text>
        {day && <StatusBadge status={day.status} />}
        {isThisDay && live?.pacing && <Badge appearance="outline">{live.pacing}</Badge>}
        {isThisDay && live?.paused && (
          <Badge appearance="filled" color="warning">
            paused
          </Badge>
        )}
        <Caption1 className={s.muted}>
          sim time {isThisDay ? live?.sim_time : frame?.sim_time ?? "–"} · tick {tick}/{TICKS_PER_DAY}
        </Caption1>
        <Link href={controlCenterLink(date)} target="_blank" style={{ marginLeft: "auto" }}>
          Open in Control Center
        </Link>
      </div>
      <ProgressBar value={Math.min(1, tick / TICKS_PER_DAY)} thickness="large" />
      <div className={s.stats}>
        <Stat label="Model calls" value={day?.model_calls ?? "–"} hint={`${counts.agent} agent events`} />
        <Stat label="Cost so far" value={usd(day?.cost_usd ?? null, 3)} />
        <Stat label="Degraded share" value={pct(day?.degraded_share ?? null)} hint={`${counts.degraded} degraded events`} />
        <Stat label="Denials" value={counts.denied} hint={`${counts.approvals} approvals requested`} />
        <Stat
          label="Float-out rate"
          value={k ? pct(k.afn.floatout_rate) : "–"}
          hint={k ? `baseline ${pct(k.baseline.floatout_rate)}` : undefined}
        />
        <Stat label="Injections" value={counts.injections} />
      </div>
      <div
        style={{
          maxHeight: 320,
          overflow: "auto",
          border: `1px solid ${palette.line}`,
          borderRadius: 8,
          background: palette.canvas,
        }}
        aria-live="polite"
      >
        {events.length === 0 && (
          <Caption1 className={s.muted} style={{ display: "block", padding: 12 }}>
            Waiting for events…
          </Caption1>
        )}
        {events.map((e) => (
          <div
            key={e.seq}
            style={{
              display: "grid",
              gridTemplateColumns: "48px 12px 90px 1fr",
              gap: 8,
              padding: "6px 10px",
              borderBottom: `1px solid ${palette.line}`,
              alignItems: "baseline",
            }}
          >
            <span className={s.mono}>{e.sim_time}</span>
            <span
              title={e.severity}
              style={{ width: 8, height: 8, borderRadius: 4, background: SEVERITY_COLOR[e.severity], alignSelf: "center" }}
            />
            <Caption1 style={{ color: e.agent ? agentColors[e.agent] : palette.muted, fontWeight: 600 }}>
              {e.agent ?? e.type.replace(/_/g, " ")}
            </Caption1>
            <Text size={200}>{e.text}</Text>
          </div>
        ))}
      </div>
    </div>
  );
}
