import {
  Badge,
  Caption1,
  FluentProvider,
  Link,
  makeStaticStyles,
  makeStyles,
  Tab,
  TabList,
  Text,
  Toaster,
  Tooltip,
} from "@fluentui/react-components";
import {
  BeakerRegular,
  CalendarLtrRegular,
  HeartPulseRegular,
  HistoryRegular,
  LiveRegular,
  OpenRegular,
  ShieldRegular,
  SparkleRegular,
} from "@fluentui/react-icons";
import { StrictMode, useEffect, useMemo, useState, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import type { LiveStatus, Me } from "../contracts";
import { afnTheme, palette } from "../shared/theme";
import { api, errorMessage, type StudioConfig } from "./api";
import { BackfillPage } from "./pages/BackfillPage";
import { CalendarPage } from "./pages/CalendarPage";
import { ControlsPage } from "./pages/ControlsPage";
import { EvalsPage } from "./pages/EvalsPage";
import { FeaturedPage } from "./pages/FeaturedPage";
import { LivePage } from "./pages/LivePage";
import { SelfTestPage } from "./pages/SelfTestPage";
import { dayIsOpen, SessionContext, TOASTER_ID, usePoll, type Session } from "./session";
import { ErrorBar } from "./ui";

const useGlobal = makeStaticStyles({
  "html, body, #root": { margin: 0, height: "100%", background: palette.canvas },
});

const useStyles = makeStyles({
  shell: { display: "grid", gridTemplateRows: "56px 1fr", height: "100vh" },
  top: {
    display: "flex",
    alignItems: "center",
    gap: "16px",
    padding: "0 20px",
    background: palette.card,
    borderBottom: `1px solid ${palette.line}`,
  },
  logo: {
    width: "30px",
    height: "30px",
    borderRadius: "8px",
    background: palette.navy,
    color: "#fff",
    display: "grid",
    placeItems: "center",
    fontWeight: 700,
    fontSize: "11px",
    letterSpacing: "0.5px",
  },
  body: { display: "grid", gridTemplateColumns: "220px minmax(0, 1fr)", minHeight: 0 },
  nav: {
    background: palette.card,
    borderRight: `1px solid ${palette.line}`,
    padding: "16px 8px",
    display: "flex",
    flexDirection: "column",
    gap: "12px",
  },
  main: { overflow: "auto", padding: "24px 28px 48px" },
  spacer: { flex: 1 },
});

const PAGES: { path: string; label: string; icon: ReactElement; element: ReactElement }[] = [
  { path: "/calendar", label: "Calendar", icon: <CalendarLtrRegular />, element: <CalendarPage /> },
  { path: "/backfill", label: "Backfill", icon: <HistoryRegular />, element: <BackfillPage /> },
  { path: "/featured", label: "New featured day", icon: <SparkleRegular />, element: <FeaturedPage /> },
  { path: "/live", label: "Live", icon: <LiveRegular />, element: <LivePage /> },
  { path: "/controls", label: "Controls", icon: <ShieldRegular />, element: <ControlsPage /> },
  { path: "/evals", label: "Evaluations", icon: <BeakerRegular />, element: <EvalsPage /> },
  { path: "/selftest", label: "Self-test", icon: <HeartPulseRegular />, element: <SelfTestPage /> },
];

function LivePill({ live }: { live: LiveStatus | null }) {
  if (!live || !dayIsOpen(live)) {
    const seeding = live?.seeding?.state === "running";
    return (
      <Badge appearance="tint" color={seeding ? "warning" : "subtle"}>
        {seeding ? "Seeding history…" : "No open day"}
      </Badge>
    );
  }
  const color = live.paused ? "warning" : live.status === "awaiting_approval" ? "important" : "success";
  return (
    <Tooltip content={`${live.kind} day ${live.date}, ${live.pacing} pacing`} relationship="description">
      <Badge appearance="filled" color={color}>
        {live.kind === "live" ? "LIVE" : "FEATURED"} {live.date} · {live.sim_time}
        {live.paused ? " · paused" : ""}
      </Badge>
    </Tooltip>
  );
}

function Shell() {
  useGlobal();
  const s = useStyles();
  const nav = useNavigate();
  const loc = useLocation();
  const [me, setMe] = useState<Me | null>(null);
  const [config, setConfig] = useState<StudioConfig | null>(null);
  const [bootError, setBootError] = useState<string | null>(null);
  const live = usePoll(() => api.live(), 2000);

  useEffect(() => {
    Promise.all([api.me(), api.config()])
      .then(([m, c]) => {
        setMe(m);
        setConfig(c);
      })
      .catch((e) => setBootError(errorMessage(e)));
  }, []);

  const session: Session = useMemo(
    () => ({
      me,
      config,
      live: live.data ?? null,
      liveError: live.error,
      refreshLive: live.reload,
      isOperator: me?.role === "operator",
    }),
    [me, config, live.data, live.error, live.reload],
  );
  const current = PAGES.find((p) => loc.pathname.startsWith(p.path))?.path ?? "/calendar";

  return (
    <SessionContext.Provider value={session}>
      <div className={s.shell}>
        <header className={s.top}>
          <div className={s.logo}>AFN</div>
          <div>
            <Text weight="semibold" style={{ color: palette.navy }}>
              Simulation Studio
            </Text>
            <Caption1 style={{ display: "block", color: palette.muted }}>Autonomous Financial Network</Caption1>
          </div>
          <LivePill live={session.live} />
          <div className={s.spacer} />
          <Link href="/" target="_blank">
            Control Center <OpenRegular style={{ verticalAlign: "middle" }} />
          </Link>
          {me && (
            <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
              <Text size={200}>{me.name}</Text>
              <Badge appearance="tint" color={me.role === "operator" ? "brand" : "subtle"}>
                {me.role}
              </Badge>
            </span>
          )}
        </header>
        <div className={s.body}>
          <nav className={s.nav} aria-label="Studio pages">
            <TabList vertical selectedValue={current} onTabSelect={(_, d) => nav(String(d.value))}>
              {PAGES.map((p) => (
                <Tab key={p.path} value={p.path} icon={p.icon}>
                  {p.label}
                </Tab>
              ))}
            </TabList>
            <div className={s.spacer} />
            <Caption1 style={{ color: palette.muted, padding: "0 12px" }}>Synthetic data only. Simulated network.</Caption1>
          </nav>
          <main className={s.main}>
            {(bootError || live.error) && (
              <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 16 }}>
                <ErrorBar error={bootError} title="Could not load your session" />
                <ErrorBar error={live.error} title="Core unavailable" />
              </div>
            )}
            <Routes>
              {PAGES.map((p) => (
                <Route key={p.path} path={`${p.path}/*`} element={p.element} />
              ))}
              <Route path="*" element={<Navigate to="/calendar" replace />} />
            </Routes>
          </main>
        </div>
      </div>
    </SessionContext.Provider>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <FluentProvider theme={afnTheme}>
      <Toaster toasterId={TOASTER_ID} position="top-end" pauseOnHover />
      <HashRouter>
        <Shell />
      </HashRouter>
    </FluentProvider>
  </StrictMode>,
);
