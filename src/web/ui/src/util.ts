import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Frame, Verdict } from "./api";
import { fmt } from "./api";

export function clockOfTick(t: number): string {
  const m = 360 + t * 5;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export function dayLabel(iso: string | undefined): string {
  if (!iso) return "";
  return new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" })
    .replace(",", "");
}

export function verdictOf(actions: { verdict: string; tool?: string; by?: string | null }[] | undefined): Verdict | null {
  const decided = new Set((actions ?? []).filter((a) => a.by).map((a) => a.tool));
  const v = (actions ?? []).filter((a) => a.verdict !== "pending" || !decided.has(a.tool)).map((a) => a.verdict);
  if (v.includes("pending")) return "pending";
  if (v.includes("refused")) return "refused";
  if (v.includes("shadow")) return "shadow";
  if (v.includes("rejected")) return "rejected";
  if (v.includes("executed")) return "executed";
  return null;
}

export const VERDICT_LABEL: Record<string, string> = {
  executed: "Done", pending: "Waiting for a person", refused: "Refused", shadow: "Logged only", rejected: "Rejected",
};

const WORDS: Record<string, string> = {
  sim_swap: "SIM swap", ussd: "USSD", sms: "SMS", whatsapp: "WhatsApp", kyc: "KYC", efloat: "E-float",
  pin_reset: "PIN reset", device: "Device problem", scam: "Scam report", attack: "Attack", sw: "Swahili",
  en: "English", sheng: "Sheng", structuring: "Structuring", duplicate_id: "Reused ID",
  eta_floatout_min: "Runs out in", transfer: "E-float transfer", van: "Cash van", wait: "Wait",
};

export function plain(s: string): string {
  if (WORDS[s]) return WORDS[s];
  const t = s.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export function plainText(s: string): string {
  return s.replace(/sim_swap/g, "SIM swap").replace(/duplicate_id/g, "reused ID").replace(/_/g, " ");
}

export const TOOL_LABEL: Record<string, string> = {
  transfer_efloat: "Sent e-float", dispatch_van: "Sent a cash van", notify_owner: "Told the owner by SMS",
  open_case: "Opened a case", place_watch: "Put outlets on watch", request_suspension: "Asked to suspend outlets",
  dismiss_alert: "Closed the alert", approve_outlet: "Approved the outlet", request_info: "Asked for information",
  escalate_application: "Sent to a reviewer", refer_to_fraud: "Shared with Fraud", request_refill: "Asked Float to refill",
  report_scam: "Passed a scam report on", open_ticket: "Opened a ticket", handoff_human: "Handed to a person",
  send_reply: "Sent a reply", save_draft: "Saved the draft", control: "Control change",
};

export const CHECK_LABEL: Record<string, string> = {
  kill_switch: "Kill switch", identity: "Identity and scope", schema: "Valid request", limits: "Hard limits",
  autonomy: "Autonomy level", approval: "Approval rules", idempotency: "Not a duplicate",
};
export const CHECK_ORDER = ["kill_switch", "identity", "schema", "limits", "autonomy", "approval", "idempotency"];

export const STATUS = [
  { name: "Fine", color: "#2fb27a" },
  { name: "Running low", color: "#f7a83e" },
  { name: "Ran out", color: "#e0464e" },
  { name: "Fraud watch", color: "#e35ba8" },
  { name: "Suspended", color: "#1b1f3b" },
  { name: "Refill on its way", color: "#2f5bea" },
];

export function pctChange(without: number | null | undefined, withAfn: number | null | undefined, min = 0): number | null {
  if (without == null || withAfn == null || without <= 0 || without < min) return null;
  return (withAfn - without) / without;
}

export function fmtChange(c: number | null): string {
  if (c == null) return "–";
  const v = c < 0 && c > -1 ? Math.min(99, Math.round(-c * 100)) * -1 : Math.round(c * 100);
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}%`;
}

export interface Kpi {
  key: string; label: string; without: number | null; withAfn: number | null; change: number | null;
  target: string; met: boolean | null; show: (n: number | null) => string;
}

export function kpisOf(f: Frame | null): Kpi[] {
  const b = f?.lanes.baseline;
  const a = f?.lanes.afn;
  if (!a || !b) return [];
  const mk = (key: string, label: string, wo: number | null, w: number | null, goal: number,
    show: (n: number | null) => string, min = 0): Kpi => {
    const change = pctChange(wo, w, min);
    return { key, label, without: wo, withAfn: w, change, target: `${Math.round(goal * 100)}%`.replace("-", "−"),
      met: change == null ? null : change <= goal, show };
  };
  const onboarding: Kpi = {
    key: "onboarding", label: "Onboarding time", without: b.kyc_median_h, withAfn: a.kyc_median_h,
    change: pctChange(b.kyc_median_h, a.kyc_median_h), target: "≤ 48 h",
    met: a.kyc_median_h == null ? null : a.kyc_median_h <= 48, show: (n) => fmt.hours(n),
  };
  return [
    mk("turned", "Customers turned away", b.failed, a.failed, -0.5, fmt.int, 30),
    mk("fraud", "Fraud losses", b.fraud_loss, a.fraud_loss, -0.35, fmt.usd),
    onboarding,
    mk("contacts", "Contacts reaching staff", b.contacts, a.contacts, -0.4, fmt.int, 30),
  ];
}

export function useCountUp(value: number | null | undefined, ms = 700): number | null {
  const [shown, setShown] = useState<number | null>(value ?? null);
  const from = useRef<number>(value ?? 0);
  const cur = useRef<number | null>(value ?? null);
  useEffect(() => {
    if (value == null) { setShown(null); cur.current = null; return; }
    const start = cur.current ?? value;
    from.current = start;
    if (start === value || !start) { cur.current = value; setShown(value); return; }
    const t0 = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const p = Math.min(1, (now - t0) / ms);
      const e = 1 - Math.pow(1 - p, 3);
      const v = from.current + (value - from.current) * e;
      cur.current = v;
      setShown(v);
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value, ms]);
  return shown;
}

export function useSize<T extends HTMLElement>(): [React.RefObject<T | null>, { w: number; h: number }] {
  const ref = useRef<T | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setSize((p) => (p.w === el.clientWidth && p.h === el.clientHeight ? p : { w: el.clientWidth, h: el.clientHeight }));
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    window.addEventListener("resize", measure);
    const t = setTimeout(measure, 400);
    return () => { ro.disconnect(); window.removeEventListener("resize", measure); clearTimeout(t); };
  }, []);
  return [ref, size];
}

export function hourOf(clock: string): number {
  return parseInt(clock.slice(0, 2), 10);
}
