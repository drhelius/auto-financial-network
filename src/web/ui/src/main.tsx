import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { LiveContext, useLiveSource } from "./api";
import { TopBar } from "./components/TopBar";
import { WhyDrawer } from "./components/WhyDrawer";
import { Float } from "./pages/Float";
import { Fraud } from "./pages/Fraud";
import { Kyc } from "./pages/Kyc";
import { Overview } from "./pages/Overview";
import { Reports } from "./pages/Reports";
import { Studio } from "./pages/Studio";
import { Support } from "./pages/Support";
import { Trust } from "./pages/Trust";
import { Twin } from "./pages/Twin";
import "./theme.css";
import "./styles.css";

function Shell() {
  const { pathname } = useLocation();
  return (
    <div className="shell">
      <TopBar />
      <main key={pathname} className="main"><Outlet /></main>
      <footer className="footer">Simulated network · synthetic data · amounts in USD</footer>
      <WhyDrawer />
    </div>
  );
}

function App() {
  const live = useLiveSource();
  return (
    <LiveContext.Provider value={live}>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<Overview />} />
          <Route path="float" element={<Float />} />
          <Route path="fraud" element={<Fraud />} />
          <Route path="kyc" element={<Kyc />} />
          <Route path="support" element={<Support />} />
          <Route path="reports" element={<Reports />} />
          <Route path="twin" element={<Twin />} />
          <Route path="trust" element={<Trust />} />
        </Route>
        <Route path="studio" element={<Studio />} />
        <Route path="*" element={<Shell />}><Route path="*" element={<Overview />} /></Route>
      </Routes>
    </LiveContext.Provider>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>,
);
