import { Link } from "react-router-dom";
import { AGENT_INFO, useLive } from "../api";
import type { Agent } from "../api";
import { AgentIcon, Chip } from "./ui";

export function AgentCard({ agent }: { agent: Agent }) {
  const { frame, state } = useLive();
  const st = frame?.agents[agent];
  const info = AGENT_INFO[agent];
  const stopped = state?.controls.kill_switch ?? frame?.controls.kill_switch;
  const busy = !stopped && (st?.busy ?? 0) > 0;
  return (
    <Link to={info.route} className={`agent-card ${stopped ? "stopped" : ""}`}>
      <span className={`agent-ring ${busy ? "busy" : ""}`} style={{ color: info.color }}>
        <AgentIcon agent={agent} size={34} />
      </span>
      <span className="agent-main">
        <b>{info.name}</b>
        <span className="muted">{info.job}</span>
      </span>
      {stopped ? <Chip tone="refused">Stopped</Chip> : <Chip tone="level">L{st?.level ?? "–"} · {st?.level_name ?? ""}</Chip>}
      <span className="agent-count"><b>{st?.decisions ?? 0}</b><span className="muted">decisions</span></span>
    </Link>
  );
}
