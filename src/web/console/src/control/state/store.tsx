import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode,
} from "react";
import { useNavigate } from "react-router-dom";
import type {
  Approval, ApprovalDecision, Control, DayBundle, DaySummary, DecisionRecord, Event as AfnEvent, LiveStatus, Me,
} from "../../contracts";
import { api, errorText, fixturesRequested } from "../../shared/api";
import { resolveLinks, type AfnLinks } from "../../shared/config";
import { loadFixtures } from "../../shared/fixtures";
import { buildSnapshot, LAST_TICK, type Snapshot } from "./derive";
import { buildChapters, type Chapter, type Focus } from "./tour";

export type View = "trend" | "day" | "live";
export type Mode = "loading" | "api" | "fixtures";
export type BundleStatus = "idle" | "loading" | "ready" | "error" | "unavailable";

export interface TourState {
  active: boolean;
  index: number;
  phase: "playing" | "countdown" | "decided" | "dwell" | "done";
  countdown: number;
  progress: number;
  paused: boolean;
}

const TOUR_IDLE: TourState = { active: false, index: 0, phase: "playing", countdown: 0, progress: 0, paused: false };

interface Store {
  mode: Mode;
  fixtureReason: string | null;
  days: DaySummary[];
  me: Me | null;
  links: AfnLinks;
  control: Control | null;
  view: View;
  setView: (v: View) => void;
  date: string | null;
  selectDate: (d: string) => void;
  bundle: DayBundle | null;
  bundleStatus: BundleStatus;
  bundleError: string | null;
  maxTick: number;
  tick: number;
  scrub: (t: number) => void;
  playing: boolean;
  togglePlay: () => void;
  speed: number;
  setSpeed: (s: number) => void;
  snap: Snapshot | null;
  chapters: Chapter[];
  live: LiveStatus | null;
  liveError: string | null;
  pendingApprovals: Approval[];
  decideApproval: (id: string, body: ApprovalDecision) => Promise<Approval>;
  tour: TourState;
  startTour: (from?: number) => void;
  stopTour: () => void;
  toggleTourPause: () => void;
  focus: Focus;
  setFocus: (f: Focus) => void;
  drawer: DecisionRecord | null;
  openDecision: (d: DecisionRecord | string) => void;
  closeDrawer: () => void;
  newSeqs: Set<number>;
}

const Ctx = createContext<Store | null>(null);

export function useAfn(): Store {
  const s = useContext(Ctx);
  if (!s) throw new Error("useAfn outside provider");
  return s;
}

class Cancelled extends Error {}

function mergeEvents(a: AfnEvent[], b: AfnEvent[]): AfnEvent[] {
  if (!b.length) return a;
  const seen = new Set(a.map((e) => e.seq));
  const out = a.concat(b.filter((e) => !seen.has(e.seq)));
  out.sort((x, y) => x.seq - y.seq);
  return out;
}

function defaultDate(days: DaySummary[]): string | null {
  const done = days.filter((d) => d.kind !== "live" || d.status !== "open");
  const featured = done.filter((d) => d.kind === "featured");
  const pick = featured.length ? featured[featured.length - 1] : done[done.length - 1] ?? days[days.length - 1];
  return pick?.date ?? null;
}

export function AfnProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode>("loading");
  const [fixtureReason, setFixtureReason] = useState<string | null>(null);
  const [days, setDays] = useState<DaySummary[]>([]);
  const [me, setMe] = useState<Me | null>(null);
  const [links, setLinks] = useState<AfnLinks>(resolveLinks(null));
  const [control, setControl] = useState<Control | null>(null);
  const [view, setViewState] = useState<View>("trend");
  const [date, setDate] = useState<string | null>(null);
  const [bundle, setBundle] = useState<DayBundle | null>(null);
  const [bundleStatus, setBundleStatus] = useState<BundleStatus>("idle");
  const [bundleError, setBundleError] = useState<string | null>(null);
  const [tick, setTick] = useState<number>(LAST_TICK);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [live, setLive] = useState<LiveStatus | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [pendingApprovals, setPending] = useState<Approval[]>([]);
  const [tour, setTour] = useState<TourState>(TOUR_IDLE);
  const [focus, setFocus] = useState<Focus>({});
  const [drawer, setDrawer] = useState<DecisionRecord | null>(null);
  const [newSeqs, setNewSeqs] = useState<Set<number>>(new Set());

  const fixtureBundle = useRef<DayBundle | null>(null);
  const cache = useRef(new Map<string, DayBundle>());
  const bundleRef = useRef<DayBundle | null>(null);
  bundleRef.current = bundle;
  const dateRef = useRef<string | null>(null);
  dateRef.current = date;
  const tourToken = useRef<{ cancel: boolean } | null>(null);
  const tourPaused = useRef(false);

  // ---------------------------------------------------------------- bootstrap
  useEffect(() => {
    let cancelled = false;
    const useFixtures = async (reason: string) => {
      const fx = await loadFixtures();
      if (cancelled) return;
      fixtureBundle.current = fx.bundle;
      const ds = fx.days.some((d) => d.date === fx.bundle.day.date) ? fx.days : [...fx.days, fx.bundle.day];
      setDays(ds);
      setMe({ name: "Sample viewer", role: "viewer" });
      setFixtureReason(reason);
      setMode("fixtures");
      setDate(fx.bundle.day.date);
    };
    (async () => {
      if (fixturesRequested()) return useFixtures("Sample data requested (fixtures mode).");
      try {
        const world = await api.world();
        if (cancelled) return;
        let ds = world.calendar ?? [];
        if (!ds.length) ds = await api.days().catch(() => []);
        setDays(ds);
        setMode("api");
        setDate(defaultDate(ds));
        api.me().then((m) => {
          setMe(m);
          setLinks(resolveLinks((m as Me & { links?: unknown }).links));
        }).catch(() => setMe(null));
      } catch (e) {
        await useFixtures(`Backend unavailable (${errorText(e)}); showing sample data.`);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // ---------------------------------------------------------------- bundle for selected date
  const fetchBundle = useCallback(async (d: string, quiet = false) => {
    if (!quiet) setBundleStatus("loading");
    try {
      const b = await api.bundle(d);
      cache.current.set(d, b);
      if (dateRef.current !== d) return;
      setBundle((cur) => (cur && cur.day.date === d ? { ...b, events: mergeEvents(b.events, cur.events) } : b));
      setBundleStatus("ready");
      setBundleError(null);
    } catch (e) {
      if (dateRef.current !== d || quiet) return;
      setBundleStatus("error");
      setBundleError(errorText(e));
    }
  }, []);

  useEffect(() => {
    if (!date || mode === "loading") return;
    if (mode === "fixtures") {
      const fb = fixtureBundle.current;
      if (fb && fb.day.date === date) {
        setBundle(fb);
        setBundleStatus("ready");
      } else {
        setBundle(null);
        setBundleStatus("unavailable");
      }
      return;
    }
    const cached = cache.current.get(date);
    if (cached) {
      setBundle(cached);
      setBundleStatus("ready");
    } else {
      setBundle(null);
      void fetchBundle(date);
    }
  }, [date, mode, fetchBundle]);

  const maxTick = useMemo(() => {
    if (!bundle || !bundle.frames.length) return LAST_TICK;
    return Math.max(...bundle.frames.map((f) => f.tick));
  }, [bundle]);

  // Trend view always shows the end of the day; a new bundle starts at its end too.
  useEffect(() => {
    if (view === "trend") setTick(maxTick);
  }, [view, maxTick, bundle?.day.date]);

  // ---------------------------------------------------------------- playback (Day view)
  useEffect(() => {
    if (!playing || tour.active || view !== "day") return;
    const id = window.setInterval(() => {
      setTick((t) => {
        if (t >= maxTick) {
          setPlaying(false);
          return t;
        }
        return t + 1;
      });
    }, 1000 / speed);
    return () => window.clearInterval(id);
  }, [playing, speed, maxTick, tour.active, view]);

  // ---------------------------------------------------------------- live view
  useEffect(() => {
    if (view !== "live" || mode === "loading") return;
    if (mode === "fixtures") {
      // Sample replay: walk the recorded day as if it were live.
      setTick(0);
      let pauseLeft = 0;
      const id = window.setInterval(() => {
        if (pauseLeft > 0) { pauseLeft--; if (pauseLeft === 0) setTick(0); return; }
        setTick((t) => {
          if (t >= LAST_TICK) { pauseLeft = 4; return t; }
          return t + 1;
        });
      }, 1500);
      return () => window.clearInterval(id);
    }
    let stopped = false;
    let timer = 0;
    let lastSeq = 0;
    let lastRefetch = 0;
    let dirty = false;
    const loop = async () => {
      try {
        const ls = await api.live();
        if (stopped) return;
        setLive(ls);
        setLiveError(null);
        if (ls.date) {
          if (dateRef.current !== ls.date) {
            setDate(ls.date);
            dateRef.current = ls.date;
            lastSeq = 0;
            cache.current.delete(ls.date);
          }
          const cur = bundleRef.current;
          if (cur && cur.day.date === ls.date && lastSeq === 0) lastSeq = cur.events.reduce((m, e) => Math.max(m, e.seq), 0);
          const page = await api.events(ls.date, lastSeq);
          if (stopped) return;
          if (page.events.length) {
            dirty = true;
            setNewSeqs(new Set(page.events.map((e) => e.seq)));
          }
          lastSeq = Math.max(lastSeq, page.last_seq);
          setLive(page.live ?? ls);
          setBundle((b) => {
            if (!b || b.day.date !== ls.date) return b;
            let frames = b.frames;
            if (page.frame) frames = [...b.frames.filter((f) => f.tick !== page.frame!.tick), page.frame].sort((x, y) => x.tick - y.tick);
            return { ...b, events: mergeEvents(b.events, page.events), frames, day: { ...b.day, status: page.live?.status ?? b.day.status } };
          });
          setTick(page.frame?.tick ?? page.live?.tick ?? ls.tick);
          if (dirty && Date.now() - lastRefetch > 6000) {
            dirty = false;
            lastRefetch = Date.now();
            void fetchBundle(ls.date, true);
          }
        }
      } catch (e) {
        if (!stopped) setLiveError(errorText(e));
      }
      if (!stopped) timer = window.setTimeout(loop, 1500);
    };
    void loop();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [view, mode, fetchBundle]);

  // ---------------------------------------------------------------- approvals and control (API mode)
  const refreshApprovals = useCallback(async () => {
    try { setPending(await api.approvals("pending")); } catch { /* keep last */ }
  }, []);
  useEffect(() => {
    if (mode !== "api") return;
    void refreshApprovals();
    const load = () => api.control().then(setControl).catch(() => undefined);
    void load();
    const a = window.setInterval(refreshApprovals, 5000);
    const c = window.setInterval(load, 10000);
    return () => { window.clearInterval(a); window.clearInterval(c); };
  }, [mode, refreshApprovals]);

  const decideApproval = useCallback(async (id: string, body: ApprovalDecision) => {
    const res = await api.decideApproval(id, body);
    await refreshApprovals();
    if (dateRef.current) {
      cache.current.delete(dateRef.current);
      void fetchBundle(dateRef.current, true);
    }
    return res;
  }, [refreshApprovals, fetchBundle]);

  // ---------------------------------------------------------------- tour
  const chapters = useMemo(() => (bundle && bundle.frames.length >= LAST_TICK ? buildChapters(bundle) : []), [bundle]);

  const stopTour = useCallback(() => {
    if (tourToken.current) tourToken.current.cancel = true;
    tourToken.current = null;
    tourPaused.current = false;
    setTour(TOUR_IDLE);
  }, []);

  const startTour = useCallback((from = 0) => {
    if (!chapters.length) return;
    if (tourToken.current) tourToken.current.cancel = true;
    const token = { cancel: false };
    tourToken.current = token;
    tourPaused.current = false;
    setPlaying(false);
    setViewState("day");
    const sleep = async (ms: number, onProgress?: (p: number) => void) => {
      let el = 0;
      while (el < ms) {
        if (token.cancel) throw new Cancelled();
        await new Promise((r) => window.setTimeout(r, 100));
        if (token.cancel) throw new Cancelled();
        if (!tourPaused.current) {
          el += 100;
          onProgress?.(Math.min(1, el / ms));
        }
      }
    };
    (async () => {
      try {
        for (let i = from; i < chapters.length; i++) {
          const c = chapters[i];
          setTour({ active: true, index: i, phase: "playing", countdown: 0, progress: 0, paused: tourPaused.current });
          navigate(c.page);
          setFocus(c.focus ?? {});
          setTick(c.start);
          await sleep(900);
          for (let t = c.start + 1; t <= c.end; t++) {
            await sleep(280);
            setTick(t);
          }
          if (c.countdown) {
            for (let s = 20; s > 0; s--) {
              setTour((x) => ({ ...x, phase: "countdown", countdown: s }));
              await sleep(1000);
            }
            setTick(c.countdown.decidedTick);
            setTour((x) => ({ ...x, phase: "decided", countdown: 0 }));
          } else {
            setTour((x) => ({ ...x, phase: "dwell" }));
          }
          await sleep(c.dwellMs ?? 7000, (p) => setTour((x) => ({ ...x, progress: p })));
        }
        setTour((x) => ({ ...x, phase: "done", progress: 1 }));
        await sleep(6000);
        stopTour();
      } catch (e) {
        if (!(e instanceof Cancelled)) throw e;
      }
    })();
  }, [chapters, navigate, stopTour]);

  const toggleTourPause = useCallback(() => {
    tourPaused.current = !tourPaused.current;
    setTour((x) => ({ ...x, paused: tourPaused.current }));
  }, []);

  useEffect(() => () => { if (tourToken.current) tourToken.current.cancel = true; }, []);

  // ---------------------------------------------------------------- actions
  const setView = useCallback((v: View) => {
    stopTour();
    setPlaying(false);
    setViewState(v);
    if (v !== "live" && mode === "api") {
      // Leaving live: go back to the default (closed) day if we were following the live date.
      const lv = days.find((d) => d.date === dateRef.current);
      if (lv && lv.kind === "live" && lv.status === "open") setDate(defaultDate(days));
    }
  }, [stopTour, mode, days]);

  const selectDate = useCallback((d: string) => {
    stopTour();
    setPlaying(false);
    setDate(d);
    if (view === "live") setViewState("day");
  }, [stopTour, view]);

  const scrub = useCallback((t: number) => {
    stopTour();
    setPlaying(false);
    if (view === "trend") setViewState("day");
    setTick(Math.max(0, Math.min(maxTick, Math.round(t))));
  }, [stopTour, maxTick, view]);

  const togglePlay = useCallback(() => {
    if (tour.active) { toggleTourPause(); return; }
    if (view !== "day") setViewState("day");
    setPlaying((p) => {
      if (!p && tick >= maxTick) setTick(0);
      return !p;
    });
  }, [tour.active, toggleTourPause, view, tick, maxTick]);

  const openDecision = useCallback((d: DecisionRecord | string) => {
    if (typeof d === "string") {
      const found = bundleRef.current?.decisions.find((x) => x.decision_id === d);
      if (found) setDrawer(found);
    } else setDrawer(d);
  }, []);

  const snap = useMemo(() => (bundle ? buildSnapshot(bundle, Math.min(tick, maxTick)) : null), [bundle, tick, maxTick]);

  const value: Store = {
    mode, fixtureReason, days, me, links, control, view, setView, date, selectDate, bundle, bundleStatus, bundleError,
    maxTick, tick, scrub, playing, togglePlay, speed, setSpeed, snap, chapters, live, liveError, pendingApprovals,
    decideApproval, tour, startTour, stopTour, toggleTourPause, focus, setFocus, drawer, openDecision,
    closeDrawer: () => setDrawer(null), newSeqs,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
