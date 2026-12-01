import { Link } from "react-router-dom";
import { AGENTS, useLive } from "../api";
import { AgentCard } from "../components/AgentCard";
import { Feed } from "../components/Feed";
import { Icon } from "../components/icons";
import { KenyaMap, MapLegend } from "../components/KenyaMap";
import { Chip, EmptyRun, Num } from "../components/ui";
import { fmtChange, kpisOf } from "../util";
import type { Kpi } from "../util";

function KpiCard({ k }: { k: Kpi }) {
  const good = k.change != null && k.change < 0;
  return (
    <div className="kpi card">
      <div className="kpi-label">{k.label}</div>
      <div className="kpi-main">
        <span className="kpi-with"><Num value={k.withAfn} format={k.show} /></span>
        <span className={`kpi-change ${k.change == null ? "" : good ? "good" : "bad"}`}>
          {fmtChange(k.change)}
        </span>
      </div>
      <div className="kpi-foot">
        <span className="kpi-without">Without AFN <b><Num value={k.without} format={k.show} /></b></span>
        <Chip tone={k.met == null ? "quiet" : k.met ? "good" : "warn"}>
          Target {k.target} · {k.met ? "met" : "not yet"}
        </Chip>
      </div>
    </div>
  );
}

export function Overview() {
  const { frame } = useLive();
  if (!frame) {
    return (
      <div className="page">
        <div className="page-head"><div className="page-title"><h1>What is happening in the network right now?</h1></div></div>
        <EmptyRun />
      </div>
    );
  }
  const approvals = frame.approvals;
  const kpis = kpisOf(frame);
  return (
    <div className="page overview">
      <div className="kpi-row">{kpis.map((k) => <KpiCard key={k.key} k={k} />)}</div>
      <div className="ov-grid">
        <section className="card map-card">
          <div className="card-title">
            <h3>The network, outlet by outlet</h3>
            <span className="muted">{frame.lanes.afn.outlets.length} outlets · with AFN</span>
          </div>
          <KenyaMap />
          <MapLegend />
        </section>
        <div className="ov-right">
          {approvals.length > 0 && (
            <div className="approval-card">
              <div className="approval-icon"><Icon name="hand" size={22} /></div>
              <div className="approval-body">
                <b>Waiting for a person</b>
                <span>{approvals[0].summary.replace(/\s*\(.*\)$/, "")}{approvals.length > 1 ? ` and ${approvals.length - 1} more` : ""}</span>
              </div>
              <Link className="btn primary" to="/fraud">Review</Link>
            </div>
          )}
          <div className="agents">{AGENTS.map((a) => <AgentCard key={a} agent={a} />)}</div>
          <section className="card feed-card">
            <div className="card-title"><h3>Live feed</h3><span className="muted">newest first</span></div>
            <Feed limit={9} />
          </section>
        </div>
      </div>
    </div>
  );
}
