import { Link, NavLink } from "react-router-dom";
import { useLive } from "../api";
import { dayLabel } from "../util";
import { Icon, Logo } from "./icons";

const NAV = [
  ["/", "Overview"], ["/float", "Float"], ["/fraud", "Fraud"], ["/kyc", "KYC"], ["/support", "Support"],
  ["/reports", "Reports"], ["/twin", "Twin"], ["/trust", "Trust"],
];

function Pill() {
  const { state, frame } = useLive();
  const mode = state?.mode ?? "idle";
  const status = state?.run?.status;
  let label = "IDLE";
  let cls = "idle";
  if (mode === "replay") { label = "REPLAY"; cls = "replay"; }
  else if (mode === "evidence") { label = "TWIN RUN"; cls = "replay"; }
  else if (mode === "live") {
    if (status === "finished") { label = "DAY ENDED"; cls = "idle"; }
    else if (state?.paused) { label = "PAUSED"; cls = "paused"; }
    else if (frame?.phase === "shadow") { label = "SHADOW"; cls = "replay"; }
    else { label = "LIVE"; cls = "live"; }
  }
  return <span className={`status-pill ${cls}`}><i />{label}</span>;
}

export function TopBar() {
  const { frame, state, me } = useLive();
  const kill = state?.controls.kill_switch ?? false;
  const waiting = frame?.approvals.length ?? 0;
  return (
    <header className="topbar">
      <Link to="/" className="brand">
        <Logo size={36} />
        <span><b>AFN</b><small>Autonomous Financial Network</small></span>
      </Link>
      <nav className="nav">
        {NAV.map(([to, label]) => (
          <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "active" : "")}>{label}</NavLink>
        ))}
      </nav>
      <div className="topbar-right">
        {waiting > 0 && (
          <Link to="/fraud" className="badge-wait" title="Waiting for a person">
            <Icon name="hand" size={15} />{waiting} waiting
          </Link>
        )}
        <span className={`kill-chip ${kill ? "on" : ""}`} title="Kill switch">
          <Icon name="power" size={14} />{kill ? "Kill switch ON" : "Kill switch off"}
        </span>
        <Pill />
        <span className="day-info">
          {frame ? <>{dayLabel(frame.day)}{frame.payday && <b> · Payday</b>}</> : "No day running"}
        </span>
        <span className="clock">{frame?.clock ?? "--:--"}</span>
        {me?.role === "operator" && <Link to="/studio" className="gear" title="Studio"><Icon name="sliders" size={18} /></Link>}
      </div>
    </header>
  );
}
