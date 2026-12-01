import { createContext, useContext, useEffect, useRef, useState } from "react";

export type Agent = "float" | "fraud" | "kyc" | "support" | "reporting";
export const AGENTS: Agent[] = ["float", "fraud", "kyc", "support", "reporting"];
export const AGENT_INFO: Record<Agent, { name: string; job: string; color: string; route: string }> = {
  float: { name: "Float", job: "Forecast and rebalance", color: "var(--azure)", route: "/float" },
  fraud: { name: "Fraud", job: "Detection", color: "var(--pink)", route: "/fraud" },
  kyc: { name: "KYC", job: "Onboarding", color: "var(--violet)", route: "/kyc" },
  support: { name: "Support", job: "Owner help", color: "var(--teal)", route: "/support" },
  reporting: { name: "Reporting", job: "Regulatory drafts", color: "var(--amber)", route: "/reports" },
};

export type Verdict = "executed" | "pending" | "refused" | "shadow" | "rejected";

export interface LaneKpis {
  attempted: number; failed: number; float_out_rate: number; lost_fees: number; fraud_loss: number;
  contacts: number; messages: number; kyc_received: number; kyc_approved: number; kyc_median_h: number | null;
  transfers: number; vans: number; suspensions: number; false_suspensions: number; alerts: number;
  intervention_cost: number; self_help: number; value: number; reports: number;
  outlets: [number, number, number][];
  moves: { kind: "transfer" | "van"; from: string; to: string; start: number; eta: number }[];
}

export interface FeedItem {
  id: string; tick: number; clock: string; day: string; lane: string; agent: Agent | null;
  kind: "decision" | "alert" | "message" | "application" | "approval_needed" | "approval_decided" | "cue" | "control";
  text: string; verdict: Verdict | null; decision_id: string | null; ref: string | null;
  severity: "info" | "good" | "warn" | "bad";
}

export interface AgentStat {
  decisions: number; model_decisions?: number; executed: number; pending: number; refused: number; shadow: number;
  fallbacks: number; cost: number; busy: number; level: number; ceiling: number; level_name: string;
}

export interface Frame {
  run_id: string; tick: number; clock: string; day: string; n: number; phase: string; payday: boolean;
  lanes: Record<string, LaneKpis>; feed: FeedItem[]; agents: Record<Agent, AgentStat>;
  approvals: { id: string; agent: Agent; tool: string; summary: string; clock: string; rule: string; decision_id: string }[];
  outages: { town: string; from: string; to: string }[];
  controls: { kill_switch: boolean; model_outage: boolean };
  gateway: { executed: number; pending: number; refused: number; shadow: number; reads: number };
  model_cost: number; watch: string[]; suspended: string[];
}

export interface Town { id: string; name: string; lon: number; lat: number; rural: boolean; outlets: number; sa: string }
export interface Outlet {
  id: string; name: string; owner: string; gender: string; town: string; lon: number; lat: number; type: string;
  capital: number; language: string;
}
export interface World {
  towns: Town[]; outlets: Outlet[]; supers: { id: string; name: string; town: string; efloat: number }[];
  vans: { id: string; base: string }[];
  calendar: { days: number; shadow_from: number; live_from: number; first: string; last: string };
  levels: Record<Agent, number>; speeds: string[]; cues: Record<string, string>;
}

export interface Check { check: string; ok: boolean; rule?: string; detail?: string }
export interface Decision {
  id: string; lane: string; agent: Agent; kind: string; ref: string; tick: number; clock: string;
  brain: "foundry" | "rules"; fallback_reason: string | null; headline: string; saw: Record<string, any>;
  options: Record<string, any>[]; choice: Record<string, any>; reason: string;
  steps: { step: string; detail: string; ok: boolean; checks?: Check[]; tool?: string; verdict?: string; rule?: string }[];
  actions: { tool: string; verdict: string; rule: string | null; message: string; audit_seq: number; tick: number; by: string | null }[];
  usage: { model: string; tokens_in: number; tokens_out: number; cost_usd: number; latency_ms: number }[];
  latency_ms: number; cost_usd: number; trace_id: string | null;
}

export interface State {
  mode: "idle" | "live" | "evidence" | "replay"; tick?: number; speed?: string; paused?: boolean;
  controls: { kill_switch: boolean; model_outage: boolean; levels: Record<Agent, number> };
  run?: any; queue?: number; open_work?: number;
}

export async function get<T>(path: string): Promise<T> {
  const r = await fetch(`/api${path}`, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`${r.status} ${path}`);
  return r.json();
}

export async function post<T>(path: string, body: unknown = {}): Promise<T> {
  const r = await fetch(`/api${path}`, {
    method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export function usePoll<T>(path: string | null, ms = 3000, deps: unknown[] = []): T | null {
  const [data, setData] = useState<T | null>(null);
  useEffect(() => {
    if (!path) return;
    let live = true;
    const load = () => get<T>(path).then((d) => live && setData(d)).catch(() => undefined);
    load();
    const id = setInterval(load, ms);
    return () => { live = false; clearInterval(id); };
  }, [path, ms, ...deps]);
  return data;
}

export interface Live {
  world: World | null; state: State | null; frames: Frame[]; frame: Frame | null; feed: FeedItem[];
  me: { user: string; role: string } | null; refresh: () => void;
}

export function useLiveSource(): Live {
  const [world, setWorld] = useState<World | null>(null);
  const [state, setState] = useState<State | null>(null);
  const [frames, setFrames] = useState<Frame[]>([]);
  const [me, setMe] = useState<{ user: string; role: string } | null>(null);
  const runRef = useRef<string | null>(null);
  const lastRef = useRef(-1);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    get<World>("/world").then(setWorld).catch(() => undefined);
    get<{ user: string; role: string }>("/me").then(setMe).catch(() => undefined);
  }, []);

  useEffect(() => {
    let live = true;
    const tick = async () => {
      try {
        const st = await get<State>("/state");
        if (!live) return;
        setState(st);
        const res = await get<{ run_id: string | null; frames: Frame[] }>(`/frames?after=${lastRef.current}`);
        if (!live) return;
        if (res.run_id !== runRef.current) {
          runRef.current = res.run_id;
          lastRef.current = -1;
          const all = res.run_id ? await get<{ run_id: string; frames: Frame[] }>("/frames?after=-1") : { frames: [] };
          if (!live) return;
          setFrames(all.frames);
          lastRef.current = all.frames.length ? all.frames[all.frames.length - 1].tick : -1;
          return;
        }
        if (res.frames.length) {
          lastRef.current = res.frames[res.frames.length - 1].tick;
          setFrames((prev) => {
            const keep = prev.filter((f) => f.tick < res.frames[0].tick);
            return [...keep, ...res.frames];
          });
        }
      } catch { /* keep polling */ }
    };
    tick();
    const id = setInterval(tick, 1000);
    return () => { live = false; clearInterval(id); };
  }, [nonce]);

  const frame = frames.length ? frames[frames.length - 1] : null;
  const feed = frames.flatMap((f) => f.feed);
  return { world, state, frames, frame, feed, me, refresh: () => setNonce((n) => n + 1) };
}

export const LiveContext = createContext<Live | null>(null);
export function useLive(): Live {
  const v = useContext(LiveContext);
  if (!v) throw new Error("LiveContext missing");
  return v;
}

export const fmt = {
  int: (n: number | null | undefined) => (n == null ? "–" : Math.round(n).toLocaleString("en-US")),
  usd: (n: number | null | undefined) => (n == null ? "–" : `USD ${Math.round(n).toLocaleString("en-US")}`),
  pct: (n: number | null | undefined, d = 1) => (n == null ? "–" : `${(n * 100).toFixed(d)}%`),
  hours: (h: number | null | undefined) =>
    h == null ? "–" : h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : h < 48 ? `${h.toFixed(h < 10 ? 1 : 0)} h` : `${(h / 24).toFixed(1)} days`,
  change: (a: number, b: number) => (a > 0 ? (b - a) / a : 0),
};

export function usePollRefresh<T>(path: string | null, ms = 3000): [T | null, () => void] {
  const [data, setData] = useState<T | null>(null);
  const [nonce, setNonce] = useState(0);
  useEffect(() => {
    if (!path) return;
    let live = true;
    const load = () => get<T>(path).then((d) => live && setData(d)).catch(() => undefined);
    load();
    const id = setInterval(load, ms);
    return () => { live = false; clearInterval(id); };
  }, [path, ms, nonce]);
  return [data, () => setNonce((n) => n + 1)];
}

export interface Signal { id: string; tick: number; outlet: string; kind: string; score: number; text: string; clock: string }
export interface Approval {
  id: string; lane: string; agent: Agent; tool: string; args: Record<string, any>; rule: string | null; message: string;
  decision_id: string; status: "pending" | "approved" | "rejected"; tick: number; clock: string; summary: string;
  day: string; decided_by?: string; decided_kind?: string; decided_tick?: number; note?: string; outcome?: string;
}
export interface FraudCase {
  id: string; alert: string; tick: number; outlets: string[]; summary: string; evidence: string[];
  new_signals: string[]; status: string; removed: any[]; signals: Signal[]; flows: { from: string; to: string; clock: string }[];
  approval: Approval | null; suspended?: string[];
}
export interface Conversation {
  id: string; outlet: string; channel: "ussd" | "sms" | "whatsapp"; language: "sw" | "en" | "sheng"; intent: string;
  tick: number; turns: { from: "owner" | "agent"; text: string; tick: number }[];
  status: "answered" | "staff" | "ticket" | "open"; tools: string[];
}
export interface Application {
  id: string; day: number; tick: number; arrived_h: number; town: string; checks: Record<string, string>;
  notes: Record<string, string>; applicant: string; first: string; language: string; status: string;
  history: { h: number; what: string }[]; decided_h?: number;
}
export interface Report {
  id: string; kind: "cbk" | "str"; case: string | null; tick: number; status: string;
  figures?: Record<string, { value: string; source: string }>; narrative?: string; verified?: boolean;
}
export interface EvidenceLane {
  attempted: number; failed: number; float_out_rate: number; fraud_loss: number; contacts: number;
  kyc_median_h: number | null; model_cost: number; fair?: Record<string, { attempted: number; failed: number }>;
}
export interface EvidenceKpi {
  days: number; attempted: number; failed: number; float_out_rate: number; fraud_loss: number; contacts: number;
  kyc_median_h: number | null; kyc_p90_h: number | null; model_cost: number; suspensions: number;
}
export interface Evidence {
  available: boolean; lanes?: string[]; calendar?: { days: number; shadow_from: number; live_from: number };
  days?: { n: number; date: string; phase: "off" | "shadow" | "live"; payday: boolean; lanes: Record<string, EvidenceLane> }[];
  kpis?: Record<string, EvidenceKpi>; gateway?: Record<string, number>; rules?: Record<string, number>;
  model_cost?: number; audit?: { entries: number; ok: boolean };
}
export interface AuditEntry {
  seq: number; agent: Agent | null; tool: string; verdict: string; rule: string | null; message: string; hash: string;
  prev: string; clock?: string;
}
export interface TrustData {
  gateway: Record<string, number>; rules: Record<string, number>;
  controls: { kill_switch: boolean; model_outage: boolean; levels: Record<Agent, number> };
  changes: { seq: number; message: string; actor?: string; at: string }[];
}

export const CHECKS_OK = new Set(["match", "complete", "clear", "none", "recorded"]);
