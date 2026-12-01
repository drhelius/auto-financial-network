import { useEffect, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { AGENTS, AGENT_INFO, post, useLive } from "../api";
import type { Agent } from "../api";
import { Icon } from "../components/icons";
import { AgentDot, Chip } from "../components/ui";
import { dayLabel } from "../util";

interface Health { ok: boolean; core?: { ok: boolean; store?: string; evidence?: boolean }; agents?: { ok: boolean; foundry?: boolean; error?: string | null; work?: { done: number; failed: number } } }
interface SelfTest { ok: boolean; error?: string; models?: { model: string; ok: boolean; ms?: number; error?: string }[] }

const CUE_LABEL: Record<string, string> = {
  cash_crunch: "Cash crunch", fraud_ring: "Fraud ring", swahili_message: "Swahili message", kyc_wave: "Application wave",
  injection: "Prompt injection", outage: "Network outage",
};

export function Studio() {
  const live = useLive();
  const { state, frame, world, me, refresh } = live;
  const [until, setUntil] = useState("11:30");
  const [msg, setMsg] = useState("");
  const [confirmKill, setConfirmKill] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const [test, setTest] = useState<SelfTest | null>(null);
  const [testing, setTesting] = useState(false);

  useEffect(() => {
    let on = true;
    const load = () => fetch("/healthz").then((r) => r.json()).then((h) => on && setHealth(h)).catch(() => on && setHealth({ ok: false }));
    load();
    const id = setInterval(load, 5000);
    return () => { on = false; clearInterval(id); };
  }, []);

  useEffect(() => {
    if (!confirmKill) return;
    const id = setTimeout(() => setConfirmKill(false), 4000);
    return () => clearTimeout(id);
  }, [confirmKill]);

  if (me && me.role !== "operator") return <Navigate to="/" replace />;

  const mode = state?.mode ?? "idle";
  const running = mode === "live" && state?.run?.status === "running";
  const replaying = mode === "replay";
  const active = running || replaying;
  const paused = !!state?.paused;
  const ctl = state?.controls;
  const act = async (path: string, body: unknown = {}, ok?: string) => {
    try {
      const r = await post<{ text?: string }>(path, body);
      setMsg(ok ?? r.text ?? "Done");
    } catch (e) {
      setMsg(`Could not do that: ${String(e).slice(0, 120)}`);
    }
    refresh();
  };
  const speeds = world?.speeds ?? ["1x", "2x", "4x", "max"];
  const selftest = async () => {
    setTesting(true);
    try { setTest(await post<SelfTest>("/agents/selftest")); } catch (e) { setTest({ ok: false, error: String(e) }); }
    setTesting(false);
  };

  return (
    <div className="studio">
      <div className="studio-strip">
        <span><Icon name="sliders" size={16} /> Studio · only you see this</span>
        <span className="studio-state">
          {frame ? `${dayLabel(frame.day)} · ${frame.clock}` : "No day running"} · {mode}{paused ? " · paused" : ""}
        </span>
        <Link to="/" className="studio-back">Back to the demo <Icon name="arrow" size={14} /></Link>
      </div>
      <div className="studio-body">
        {msg && <div className="toast" onClick={() => setMsg("")}>{msg}</div>}
        <div className="studio-grid">
          <section className="card studio-card">
            <h3>Run</h3>
            {!active && (
              <>
                <p className="muted">Start the Friday payday. Speed sets how fast the clock moves.</p>
                <div className="btn-row">
                  {speeds.map((s) => <button key={s} className="btn primary" onClick={() => act("/run/start", { speed: s }, `Started at ${s}`)}>Start at {s}</button>)}
                </div>
                <div className="btn-row until">
                  <span>Run fast to</span>
                  <input value={until} onChange={(e) => setUntil(e.target.value)} className="time-input" />
                  <button className="btn" onClick={() => act("/run/start", { until }, `Running to ${until}, then paused`)}>Start, then pause</button>
                </div>
                <div className="btn-row">
                  <button className="btn ghost" onClick={() => act("/replay", { run_id: "evidence" }, "Replaying the recorded day")}>Replay the recorded day</button>
                </div>
              </>
            )}
            {active && (
              <>
                <div className="btn-row">
                  {paused
                    ? <button className="btn primary" onClick={() => act("/run/resume", {}, "Resumed")}><Icon name="play" size={14} /> Resume</button>
                    : <button className="btn primary" onClick={() => act("/run/pause", {}, "Paused")}><Icon name="pause" size={14} /> Pause</button>}
                  <button className="btn danger" onClick={() => act("/run/stop", {}, "Stopped")}><Icon name="stop" size={14} /> Stop</button>
                </div>
                <div className="btn-row">
                  {speeds.map((s) => (
                    <button key={s} className={`btn ${state?.speed === s ? "primary" : ""}`} onClick={() => act("/run/speed", { speed: s }, `Speed ${s}`)}>{s}</button>
                  ))}
                </div>
                {running && (
                  <div className="btn-row until">
                    <span>Run fast to</span>
                    <input value={until} onChange={(e) => setUntil(e.target.value)} className="time-input" />
                    <button className="btn" onClick={() => act("/run/until", { clock: until }, `Running to ${until}, then paused`)}>Go, then pause</button>
                  </div>
                )}
              </>
            )}
            {mode === "live" && state?.run?.status === "finished" && (
              <p className="muted">The day has ended. Start another one above.</p>
            )}
            {active && <p className="muted">Clock <b>{frame?.clock ?? "--:--"}</b> · speed <b>{state?.speed}</b></p>}
          </section>

          <section className="card studio-card">
            <h3>Controls</h3>
            <div className="toggle-row">
              <div>
                <b>Kill switch</b>
                <div className="muted">Stops every agent at once. People keep working.</div>
              </div>
              {ctl?.kill_switch
                ? <button className="btn danger" onClick={() => act("/controls", { kill_switch: false }, "Kill switch off")}>On · turn off</button>
                : confirmKill
                  ? <button className="btn danger" onClick={() => { setConfirmKill(false); act("/controls", { kill_switch: true }, "Kill switch on"); }}>Confirm: stop all agents</button>
                  : <button className="btn ghost" onClick={() => setConfirmKill(true)}>Off · turn on</button>}
            </div>
            <div className="toggle-row">
              <div>
                <b>Model outage drill</b>
                <div className="muted">Agents fall back to rules, the day carries on.</div>
              </div>
              <button className={`btn ${ctl?.model_outage ? "primary" : "ghost"}`}
                onClick={() => act("/controls", { model_outage: !ctl?.model_outage }, ctl?.model_outage ? "Outage drill off" : "Outage drill on")}>
                {ctl?.model_outage ? "On · turn off" : "Off · turn on"}
              </button>
            </div>
            <b className="levels-title">Autonomy level</b>
            {AGENTS.map((a: Agent) => {
              const ceiling = world?.levels[a] ?? 3;
              return (
                <div className="level-row" key={a}>
                  <span className="level-name"><AgentDot agent={a} />{AGENT_INFO[a].name}</span>
                  <div className="seg">
                    {Array.from({ length: ceiling + 1 }, (_, l) => (
                      <button key={l} className={ctl?.levels[a] === l ? "on" : ""}
                        onClick={() => act("/controls", { levels: { [a]: l } }, `${AGENT_INFO[a].name} set to L${l}`)}>L{l}</button>
                    ))}
                  </div>
                </div>
              );
            })}
          </section>

          <section className="card studio-card wide">
            <h3>Cues</h3>
            <p className="muted">Things that happen in the network. Both lanes see exactly the same thing.</p>
            <div className="cue-grid">
              {Object.entries(world?.cues ?? {}).map(([name, desc]) => (
                <button key={name} className="cue" disabled={!running} onClick={() => act(`/cue/${name}`)}>
                  <b>{CUE_LABEL[name] ?? name}</b>
                  <span>{desc}</span>
                </button>
              ))}
            </div>
          </section>

          <section className="card studio-card wide">
            <h3>Pre-flight</h3>
            <div className="preflight">
              <Chip tone={health?.core?.ok ? "good" : "refused"}>Core {health?.core?.ok ? "ready" : "not reachable"}</Chip>
              <Chip tone={health?.agents?.ok ? "good" : "refused"}>Agents {health?.agents?.ok ? "ready" : "not reachable"}</Chip>
              <Chip tone={health?.agents?.foundry ? "good" : "warn"}>{health?.agents?.foundry ? "Models connected" : "No model endpoint: rules only"}</Chip>
              <Chip tone={health?.core?.evidence ? "good" : "warn"}>{health?.core?.evidence ? "Evidence recorded" : "No evidence run"}</Chip>
              <span className="fill" />
              <button className="btn" onClick={selftest} disabled={testing}>{testing ? "Testing…" : "Test the models"}</button>
            </div>
            {test && (
              <div className="selftest">
                {test.error && <p className="muted">{test.error}</p>}
                {test.models?.map((m) => (
                  <div key={m.model} className="selftest-row">
                    <Chip tone={m.ok ? "good" : "refused"}>{m.ok ? "✓" : "✗"} {m.model}</Chip>
                    <span className="muted">{m.ok ? `${m.ms} ms` : m.error}</span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
