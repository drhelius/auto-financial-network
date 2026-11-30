// BFF client shared by the Control Center and the Studio. Routes: see the list at the end of contracts.ts.
import {
  CSRF_HEADER,
  type Approval, type ApprovalDecision, type AuditEntry, type AuditVerify, type BackfillRequest, type ChatRequest,
  type ChatResponse, type Control, type ControlUpdate, type DayBundle, type DaySummary, type EvalRun, type Event,
  type EventsPage, type InvariantResult, type LiveStatus, type Me, type ScenarioSpec, type SelfTestResult,
  type StartDayRequest, type World,
} from "../contracts";

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(`HTTP ${status}${detail ? `: ${detail}` : ""}`);
    this.status = status;
    this.detail = detail;
  }
}

async function request<T>(path: string, init: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const method = init.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") {
    Object.assign(headers, CSRF_HEADER);
    if (init.body !== undefined) headers["Content-Type"] = "application/json";
  }
  const res = await fetch(`/api${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    signal: init.signal,
  });
  if (!res.ok) {
    let detail = "";
    try {
      const j = await res.json();
      detail = typeof j?.detail === "string" ? j.detail : j?.message ?? JSON.stringify(j);
    } catch {
      detail = res.statusText;
    }
    throw new ApiError(res.status, detail);
  }
  const ct = res.headers.get("content-type") ?? "";
  if (!ct.includes("json")) throw new ApiError(res.status, "Unexpected response (not JSON)");
  return (await res.json()) as T;
}

const q = (params: Record<string, string | number | null | undefined>) => {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") s.set(k, String(v));
  const str = s.toString();
  return str ? `?${str}` : "";
};

export const api = {
  world: (signal?: AbortSignal) => request<World>("/world", { signal }),
  days: (from?: string, to?: string) => request<DaySummary[]>(`/days${q({ from, to })}`),
  bundle: (date: string, signal?: AbortSignal) => request<DayBundle>(`/days/${encodeURIComponent(date)}/bundle`, { signal }),
  events: (date: string, afterSeq: number, signal?: AbortSignal) =>
    request<EventsPage>(`/days/${encodeURIComponent(date)}/events${q({ after_seq: afterSeq })}`, { signal }),
  live: () => request<LiveStatus>("/live"),
  approvals: (status?: Approval["status"]) => request<Approval[]>(`/approvals${q({ status })}`),
  decideApproval: (id: string, body: ApprovalDecision) =>
    request<Approval>(`/approvals/${encodeURIComponent(id)}`, { method: "POST", body }),
  control: () => request<Control>("/control"),
  setControl: (body: ControlUpdate) => request<Control>("/control", { method: "POST", body }),
  audit: (date?: string) => request<AuditEntry[]>(`/audit${q({ date })}`),
  auditVerify: () => request<AuditVerify>("/audit/verify"),
  invariants: (from?: string, to?: string) => request<InvariantResult[]>(`/invariants${q({ from, to })}`),
  chat: (body: ChatRequest) => request<ChatResponse>("/chat", { method: "POST", body }),
  evalsLatest: () => request<EvalRun | null>("/evals/latest"),
  selftest: () => request<SelfTestResult>("/selftest"),
  me: () => request<Me>("/me"),
  studio: {
    startDay: (body: StartDayRequest) => request<LiveStatus>("/studio/days", { method: "POST", body }),
    current: (action: "pause" | "resume" | "stop") => request<LiveStatus>(`/studio/days/current/${action}`, { method: "POST" }),
    inject: (body: ScenarioSpec) => request<Event[]>("/studio/inject", { method: "POST", body }),
    parseScenario: (text: string) => request<ScenarioSpec>("/studio/scenario/parse", { method: "POST", body: { text } }),
    backfill: (body: BackfillRequest) => request<{ started: boolean }>("/studio/backfill", { method: "POST", body }),
    reset: () => request<{ ok: boolean }>("/studio/reset", { method: "POST" }),
    evals: () => request<EvalRun>("/studio/evals", { method: "POST" }),
  },
};

/** Fixture mode requested explicitly (?fixtures=1 or VITE_FIXTURES=1). The app also falls back to it when /api/world fails. */
export function fixturesRequested(): boolean {
  if (import.meta.env.VITE_FIXTURES === "1") return true;
  try {
    return new URLSearchParams(window.location.search).get("fixtures") === "1";
  } catch {
    return false;
  }
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.detail || e.message;
  if (e instanceof Error) return e.message;
  return String(e);
}
