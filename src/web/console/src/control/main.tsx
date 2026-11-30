import { FluentProvider, Spinner } from "@fluentui/react-components";
import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter, Route, Routes } from "react-router-dom";
import { afnTheme } from "../shared/theme";
import { CaptionBar } from "./components/CaptionBar";
import { DecisionDrawer } from "./components/DecisionDrawer";
import { Header } from "./components/Header";
import { FraudPage } from "./pages/Fraud";
import { LiquidityPage } from "./pages/Liquidity";
import { OnboardingPage } from "./pages/Onboarding";
import { OverviewPage } from "./pages/Overview";
import { ReportsPage } from "./pages/Reports";
import { SupportPage } from "./pages/Support";
import { TrustPage } from "./pages/Trust";
import { AfnProvider, useAfn } from "./state/store";
import "./styles.css";

function Guard({ children }: { children: ReactNode }) {
  const s = useAfn();
  if (s.mode === "loading" || (s.bundleStatus === "loading" && !s.bundle)) {
    return (
      <div className="afn-empty" style={{ paddingTop: 120 }}>
        <Spinner size="large" label={s.mode === "loading" ? "Connecting to the network..." : "Loading the day..."} />
      </div>
    );
  }
  if (s.bundleStatus === "error" && !s.bundle) {
    return <div className="afn-banner err">Could not load the day bundle: {s.bundleError}. The day may still be generating; try another date.</div>;
  }
  if (s.bundleStatus === "unavailable" || !s.bundle || !s.snap) {
    return (
      <div className="afn-banner info">
        {s.days.length
          ? "No detailed bundle for this day in the sample data. Pick the featured day (teal) in the calendar."
          : "No simulated days yet. The core service seeds 60 days of history on first start; this takes a few minutes after deployment."}
      </div>
    );
  }
  return <>{children}</>;
}

function DayBanners() {
  const { bundle, view, live, mode } = useAfn();
  if (!bundle) return null;
  const d = bundle.day;
  return (
    <>
      {d.kind === "history" ? (
        <div className="afn-banner info">
          History day {d.day_index} ({d.rollout === "off" ? "AFN off" : d.rollout === "shadow" ? "shadow mode: decisions logged, not executed" : "AFN live"}):
          generated with the deterministic policy; featured and live days use live models.
        </div>
      ) : null}
      {d.degraded_share > 0 ? (
        <div className="afn-banner warn">
          {Math.round(d.degraded_share * 100)}% of today's decisions used the rules fallback after a model failure (marked degraded).
        </div>
      ) : null}
      {view === "live" && mode === "api" && live && !live.date ? (
        <div className="afn-banner info">No live day is running. Start one in the Simulation Studio; showing the latest stored day.</div>
      ) : null}
    </>
  );
}

function Shell() {
  return (
    <div className="afn-root">
      <Header />
      <main className="afn-main">
        <Guard>
          <DayBanners />
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/liquidity" element={<LiquidityPage />} />
            <Route path="/fraud" element={<FraudPage />} />
            <Route path="/onboarding" element={<OnboardingPage />} />
            <Route path="/support" element={<SupportPage />} />
            <Route path="/reports" element={<ReportsPage />} />
            <Route path="/trust" element={<TrustPage />} />
            <Route path="*" element={<OverviewPage />} />
          </Routes>
        </Guard>
      </main>
      <CaptionBar />
      <DecisionDrawer />
      <footer className="afn-footer">
        <b style={{ color: "#13233A" }}>Simulated network. Demonstrates the mechanism, not a forecast.</b>
        <span>Synthetic data only · amounts in USD</span>
        <div className="afn-spacer" />
        <span className="afn-hide-sm">Provenance: SIMULATED = digital twin · MEASURED = recorded by the system · ASSUMED = stated assumption</span>
      </footer>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <FluentProvider theme={afnTheme} style={{ background: "transparent" }}>
      <HashRouter>
        <AfnProvider>
          <Shell />
        </AfnProvider>
      </HashRouter>
    </FluentProvider>
  </StrictMode>,
);
