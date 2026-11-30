// Typed client for the BFF. Every non-GET call sends the CSRF header.
import {
  CSRF_HEADER,
  type AgentName,
  type Approval,
  type ApprovalDecision,
  type BackfillRequest,
  type Control,
  type ControlUpdate,
  type DaySummary,
  type EvalRun,
  type Event,
  type EventsPage,
  type LiveStatus,
  type Me,
  type ScenarioSpec,
  type SelfTestResult,
  type StartDayRequest,
  type World,
} from "../contracts";

/** GET /api/config (Studio-only BFF route): models offered by the deployment and per-agent defaults. */
export interface StudioConfig {
  models_available: string[];
  default_models: Record<AgentName, string>;
  brief_level: Record<AgentName, number>;
  easy_auth: boolean;
  chat_rate_per_min: number;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") Object.assign(headers, CSRF_HEADER);
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let r: Response;
  try {
    r = await fetch(path, {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    // Easy Auth redirects expired sessions to the sign-in page, which fetch cannot follow cross-origin.
    throw new ApiError(0, "Network error or session expired. Reload the page to sign in again.");
  }
  if (!r.ok) {
    let message = `${r.status} ${r.statusText}`;
    try {
      const j = (await r.json()) as { error?: string };
      if (j.error) message = j.error;
    } catch {
      /* non-JSON error body */
    }
    if (r.status === 401) message = "Session expired. Reload the page to sign in again.";
    throw new ApiError(r.status, message);
  }
  return (await r.json()) as T;
}

const get = <T,>(path: string) => request<T>("GET", path);
const post = <T,>(path: string, body?: unknown) => request<T>("POST", path, body);

function qs(params: Record<string, string | number | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const api = {
  me: () => get<Me>("/api/me"),
  config: () => get<StudioConfig>("/api/config"),
  world: () => get<World>("/api/world"),
  days: (from?: string, to?: string) => get<DaySummary[]>(`/api/days${qs({ from, to })}`),
  events: (date: string, afterSeq: number) => get<EventsPage>(`/api/days/${date}/events${qs({ after_seq: afterSeq })}`),
  live: () => get<LiveStatus>("/api/live"),
  approvals: (status?: Approval["status"]) => get<Approval[]>(`/api/approvals${qs({ status })}`),
  decide: (id: string, d: ApprovalDecision) => post<Approval>(`/api/approvals/${encodeURIComponent(id)}`, d),
  control: () => get<Control>("/api/control"),
  setControl: (u: ControlUpdate) => post<Control>("/api/control", u),
  startDay: (req: StartDayRequest) => post<LiveStatus>("/api/studio/days", req),
  dayAction: (action: "pause" | "resume" | "stop") => post<LiveStatus>(`/api/studio/days/current/${action}`),
  inject: (spec: ScenarioSpec) => post<Event[]>("/api/studio/inject", spec),
  parseScenario: (text: string) => post<ScenarioSpec>("/api/studio/scenario/parse", { text }),
  backfill: (req: BackfillRequest) => post<{ started: boolean }>("/api/studio/backfill", req),
  reset: () => post<{ ok: boolean }>("/api/studio/reset"),
  runEvals: () => post<EvalRun>("/api/studio/evals"),
  latestEvals: () => get<EvalRun | null>("/api/evals/latest"),
  selftest: () => get<SelfTestResult>("/api/selftest"),
};

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return String(e);
}
