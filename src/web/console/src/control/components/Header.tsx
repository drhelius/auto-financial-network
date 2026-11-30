import {
  Avatar, Button, Popover, PopoverSurface, PopoverTrigger, Tooltip,
} from "@fluentui/react-components";
import {
  CalendarLtr20Regular, ChevronDown16Regular, DataTrending20Regular, DocumentText20Regular, Headset20Regular,
  Home20Regular, Live20Regular, Pause20Filled, PersonAdd20Regular, Play20Filled, Power20Regular,
  ShieldCheckmark20Regular, ShieldError20Regular, ArrowSwap20Regular, Sparkle20Filled, Stop20Filled, CalendarDay20Regular,
} from "@fluentui/react-icons";
import { useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { NavLink } from "react-router-dom";
import { simTime, type DaySummary } from "../../contracts";
import { fmtDate } from "../../shared/format";
import { AfnLogo } from "../../shared/Logo";
import { palette } from "../../shared/theme";
import { LAST_TICK } from "../state/derive";
import { useAfn, type View } from "../state/store";

export const PAGES = [
  { path: "/", label: "Overview", icon: Home20Regular },
  { path: "/liquidity", label: "Liquidity", icon: ArrowSwap20Regular },
  { path: "/fraud", label: "Fraud", icon: ShieldError20Regular },
  { path: "/onboarding", label: "Onboarding", icon: PersonAdd20Regular },
  { path: "/support", label: "Support", icon: Headset20Regular },
  { path: "/reports", label: "Reports", icon: DocumentText20Regular },
  { path: "/trust", label: "Trust", icon: ShieldCheckmark20Regular },
];

export function Header() {
  const s = useAfn();
  return (
    <header className="afn-header">
      <div className="afn-header-row">
        <span className="afn-brand"><AfnLogo /></span>
        <nav className="afn-nav" style={{ marginLeft: 12 }}>
          {PAGES.map((p) => (
            <NavLink key={p.path} to={p.path} end className={({ isActive }) => (isActive ? "active" : "")}>
              <p.icon />
              <span>{p.label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="afn-spacer" />
        {s.mode === "fixtures" ? (
          <Tooltip content={s.fixtureReason ?? "Sample data"} relationship="description" withArrow>
            <span className="afn-status afn-badge-sample" tabIndex={0}>Sample data</span>
          </Tooltip>
        ) : null}
        <KillSwitch />
        <UserBadge />
      </div>
      <div className="afn-header-row">
        <ViewSelector />
        <DatePicker />
        <div style={{ flex: 1, minWidth: 0 }}>
          {s.view === "day" ? <Scrubber /> : s.view === "live" ? <LiveStrip /> : <TrendStrip />}
        </div>
        <TourButton />
      </div>
    </header>
  );
}

function ViewSelector() {
  const { view, setView } = useAfn();
  const opts: { v: View; label: string; icon: typeof Home20Regular }[] = [
    { v: "trend", label: "Trend", icon: DataTrending20Regular },
    { v: "day", label: "Day", icon: CalendarDay20Regular },
    { v: "live", label: "Live", icon: Live20Regular },
  ];
  return (
    <div className="afn-seg" role="tablist" aria-label="View">
      {opts.map((o) => (
        <button key={o.v} className={view === o.v ? "on" : ""} onClick={() => setView(o.v)} role="tab" aria-selected={view === o.v}>
          <o.icon /> {o.label}
        </button>
      ))}
    </div>
  );
}

function dayColor(d: DaySummary): string {
  if (d.kind === "featured") return palette.teal;
  if (d.kind === "live") return palette.red;
  if (d.rollout === "off") return "#E4E8EE";
  if (d.rollout === "shadow") return "#DCD3F7";
  return "#BFE5E1";
}

function DatePicker() {
  const { days, date, selectDate, mode, bundle } = useAfn();
  const [open, setOpen] = useState(false);
  const current = days.find((d) => d.date === date);
  const weeks = useMemo(() => {
    if (!days.length) return [] as (DaySummary | null)[][];
    const first = new Date(`${days[0].date}T12:00:00Z`);
    const lead = (first.getUTCDay() + 6) % 7;
    const cells: (DaySummary | null)[] = Array(lead).fill(null).concat(days);
    const out: (DaySummary | null)[][] = [];
    for (let i = 0; i < cells.length; i += 7) out.push(cells.slice(i, i + 7));
    return out;
  }, [days]);
  const available = (d: DaySummary) => mode !== "fixtures" || d.date === bundle?.day.date || d.date === date;
  return (
    <Popover open={open} onOpenChange={(_, o) => setOpen(o.open)} positioning="below-start" withArrow>
      <PopoverTrigger disableButtonEnhancement>
        <button className="afn-chip-btn">
          <CalendarLtr20Regular />
          {current ? (
            <span>
              {fmtDate(current.date)} · <span style={{ color: palette.muted, fontWeight: 600 }}>Day {current.day_index} · {current.kind}</span>
            </span>
          ) : "Select day"}
          <ChevronDown16Regular />
        </button>
      </PopoverTrigger>
      <PopoverSurface style={{ padding: 16, borderRadius: 14 }}>
        <div style={{ fontWeight: 800, color: palette.navy, marginBottom: 4 }}>Calendar</div>
        <div className="afn-small afn-muted" style={{ marginBottom: 10, maxWidth: 270 }}>
          {days.length} days · history uses the deterministic policy; featured and live days use live models.
        </div>
        <div className="afn-cal">
          {["M", "T", "W", "T", "F", "S", "S"].map((h, i) => <div key={i} className="hd">{h}</div>)}
          {weeks.flat().map((d, i) => d ? (
            <Tooltip key={d.date} relationship="label" withArrow
              content={`${fmtDate(d.date)} · day ${d.day_index} · ${d.kind}${d.kind === "history" ? ` (${d.rollout})` : ""}${available(d) ? "" : " · not in sample data"}`}>
              <button disabled={!available(d)} className={d.date === date ? "sel" : ""}
                style={{ background: dayColor(d), color: d.kind === "featured" || d.kind === "live" ? "#fff" : palette.navy }}
                onClick={() => { selectDate(d.date); setOpen(false); }}>
                {Number(d.date.slice(8, 10))}
              </button>
            </Tooltip>
          ) : <span key={`e${i}`} />)}
        </div>
        <div className="afn-row afn-wrap afn-small" style={{ marginTop: 12, gap: 12, color: palette.muted }}>
          {[["AFN off", "#E4E8EE"], ["Shadow (L0)", "#DCD3F7"], ["AFN live", "#BFE5E1"], ["Featured", palette.teal], ["Live day", palette.red]].map(([l, c]) => (
            <span key={l} className="afn-row" style={{ gap: 5 }}><span className="afn-dot" style={{ background: c, borderRadius: 3 }} />{l}</span>
          ))}
        </div>
      </PopoverSurface>
    </Popover>
  );
}

function Scrubber() {
  const { tick, scrub, playing, togglePlay, speed, setSpeed, chapters, bundle, maxTick, tour } = useAfn();
  const track = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const [trackW, setTrackW] = useState(800);
  useEffect(() => {
    const el = track.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setTrackW(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const markers = useMemo(() => {
    const pxPerTick = trackW / LAST_TICK;
    let prev: { x: number; w: number } | null = null;
    return chapters.filter((c) => c.id !== "morning" && c.id !== "trust").map((c) => {
      const x = c.start * pxPerTick;
      const w = c.marker.length * 6.4 + 8;
      const fits = !prev || x - w / 2 >= prev.x + prev.w / 2 + 4;
      if (fits) prev = { x, w };
      return { c, label: fits };
    });
  }, [chapters, trackW]);
  const heat = useMemo(() => {
    if (!bundle) return [] as number[];
    const n = bundle.outlets.length || 1;
    return bundle.frames.map((f) => f.outlets.filter((o) => o[3] === "low" || o[3] === "floatout").length / n);
  }, [bundle]);
  const at = (e: RPointerEvent) => {
    const r = track.current!.getBoundingClientRect();
    return ((e.clientX - r.left) / r.width) * LAST_TICK;
  };
  const pct = (t: number) => `${(t / LAST_TICK) * 100}%`;
  const isPlaying = tour.active ? !tour.paused : playing;
  return (
    <div className="afn-scrub">
      <Button appearance="primary" shape="circular" icon={isPlaying ? <Pause20Filled /> : <Play20Filled />} onClick={togglePlay}
        aria-label={isPlaying ? "Pause" : "Play"} />
      <span className="afn-time">{simTime(tick)}</span>
      <div className="afn-seg">
        {[1, 2, 4].map((x) => (
          <button key={x} className={speed === x ? "on" : ""} onClick={() => setSpeed(x)}>{x}x</button>
        ))}
      </div>
      <div className="afn-scrub-track" ref={track}
        onPointerDown={(e) => { dragging.current = true; (e.target as Element).setPointerCapture?.(e.pointerId); scrub(at(e)); }}
        onPointerMove={(e) => { if (dragging.current) scrub(at(e)); }}
        onPointerUp={() => { dragging.current = false; }}>
        <div className="afn-scrub-rail">
          {heat.map((h, i) => (
            <div key={i} className="afn-scrub-heat" style={{ left: pct(i), width: `${100 / LAST_TICK}%`, background: palette.amber, opacity: Math.min(0.9, h * 4) }} />
          ))}
          <div className="afn-scrub-fill" style={{ width: pct(tick), opacity: 0.85 }} />
          {maxTick < LAST_TICK ? <div style={{ position: "absolute", left: pct(maxTick), right: 0, top: 0, bottom: 0, background: "repeating-linear-gradient(45deg,#E6EBF1,#E6EBF1 4px,#F4F6F9 4px,#F4F6F9 8px)" }} /> : null}
        </div>
        {markers.map(({ c, label }) => (
          <Tooltip key={c.id} content={c.title} relationship="label" withArrow>
            <div className={`afn-scrub-marker ${tick >= c.start ? "done" : ""}`} style={{ left: pct(c.start) }}
              onPointerDown={(e) => { e.stopPropagation(); scrub(c.start); }}>
              <span style={label ? undefined : { visibility: "hidden" }}>{c.marker}</span>
              <i />
            </div>
          </Tooltip>
        ))}
        <div className="afn-scrub-knob" style={{ left: pct(tick) }} />
        <div className="afn-scrub-hours">
          {[0, 8, 16, 24, 32, 40, 48, 56, 63].map((t) => <span key={t}>{simTime(t)}</span>)}
        </div>
      </div>
    </div>
  );
}

function LiveStrip() {
  const { live, mode, tick, liveError, bundle } = useAfn();
  const fixtures = mode === "fixtures";
  const open = fixtures || (live?.date && live.status !== "closed");
  return (
    <div className="afn-row" style={{ gap: 14 }}>
      {open ? (
        <span className="afn-status" style={{ background: "#FDECEC", color: "#B4232A" }}>
          <span className="afn-live-dot" /> LIVE{fixtures ? " · sample replay" : ""}
        </span>
      ) : (
        <span className="afn-status" style={{ background: "#EEF1F5", color: palette.muted }}>No live day running</span>
      )}
      <span className="afn-time">{open ? simTime(tick) : "--:--"}</span>
      <div style={{ flex: 1, maxWidth: 560 }}>
        <div className="afn-scrub-rail" style={{ position: "relative", top: 0 }}>
          <div className="afn-scrub-fill" style={{ width: `${(tick / LAST_TICK) * 100}%` }} />
        </div>
      </div>
      <span className="afn-small afn-muted">
        {fixtures
          ? "Replaying the recorded day at 1.5 s per tick."
          : liveError
            ? `Polling error: ${liveError}`
            : live?.date
              ? `${bundle?.day.scenario ?? ""} · tick ${tick + 1}/64 · ${live.paused ? "paused" : `1 tick per ${live.pace_seconds}s`} · polling 1.5 s`
              : "Start a live day in the Simulation Studio. Showing the latest stored day."}
      </span>
    </div>
  );
}

function TrendStrip() {
  const { days } = useAfn();
  const shadow = days.filter((d) => d.rollout === "shadow");
  const liveIdx = days.find((d) => d.rollout === "live");
  return (
    <div className="afn-row afn-small afn-muted" style={{ gap: 16, whiteSpace: "nowrap", overflow: "hidden" }}>
      <span><b style={{ color: palette.navy }}>{days.length}</b> simulated days</span>
      {shadow.length ? <span>Shadow mode from day <b style={{ color: palette.navy }}>{shadow[0].day_index}</b></span> : null}
      {liveIdx ? <span>AFN live from day <b style={{ color: palette.navy }}>{liveIdx.day_index}</b> ({fmtDate(liveIdx.date)})</span> : null}
      <span className="afn-hide-md">End-of-day view · switch to <b>Day</b> to replay it tick by tick.</span>
    </div>
  );
}

function TourButton() {
  const { tour, startTour, stopTour, chapters } = useAfn();
  if (tour.active) {
    return <Button icon={<Stop20Filled />} onClick={stopTour}>Stop tour</Button>;
  }
  return (
    <Tooltip content={chapters.length ? `Self-narrated tour: ${chapters.length} chapters` : "Select a complete featured day to play the tour"} relationship="description" withArrow>
      <Button appearance="primary" icon={<Sparkle20Filled />} disabled={!chapters.length} onClick={() => startTour(0)}
        style={{ background: chapters.length ? `linear-gradient(135deg, ${palette.teal}, #13A39A)` : undefined, whiteSpace: "nowrap" }}>
        Play the day
      </Button>
    </Tooltip>
  );
}

function KillSwitch() {
  const { control, mode, snap } = useAfn();
  const fromEvents = snap?.events.filter((e) => e.type === "kill_switch");
  const lastEv = fromEvents && fromEvents.length ? fromEvents[fromEvents.length - 1] : null;
  const on = control ? control.kill_switch : lastEv ? /engaged|on\b|activated/i.test(lastEv.text) : false;
  const tip = control
    ? on ? "Kill switch engaged: every agent tool call is denied (KILL_SWITCH)." : "Kill switch released: agents act within their limits."
    : mode === "fixtures" ? "Kill switch state from recorded events (sample data)." : "Kill switch state unavailable.";
  return (
    <Tooltip content={tip} relationship="description" withArrow>
      <span className="afn-status" tabIndex={0} style={on ? { background: palette.red, color: "#fff" } : { background: "#EEF1F5", color: palette.muted }}>
        <Power20Regular style={{ width: 16, height: 16 }} />
        {on ? "KILL SWITCH ON" : "Kill switch off"}
      </span>
    </Tooltip>
  );
}

function UserBadge() {
  const { me, pendingApprovals } = useAfn();
  return (
    <div className="afn-row" style={{ gap: 10 }}>
      {pendingApprovals.length ? (
        <Tooltip content={`${pendingApprovals.length} approval(s) waiting for a human`} relationship="description" withArrow>
          <span className="afn-status" tabIndex={0} style={{ background: palette.amberSoft, color: "#8A5A0B" }}>
            <span className="afn-dot" style={{ background: palette.amber }} /> {pendingApprovals.length} pending
          </span>
        </Tooltip>
      ) : null}
      <Avatar name={me?.name ?? "Signed out"} size={32} color="colorful" />
      <div className="afn-hide-sm" style={{ lineHeight: 1.15 }}>
        <div style={{ fontWeight: 700, fontSize: 13, color: palette.navy }}>{me?.name ?? "Not signed in"}</div>
        <div style={{ fontSize: 11.5, color: palette.muted }}>{me ? (me.role === "operator" ? "Operator · can approve" : "Viewer · read-only") : ""}</div>
      </div>
    </div>
  );
}
