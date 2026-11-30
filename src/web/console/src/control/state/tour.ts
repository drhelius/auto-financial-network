import type { DayBundle } from "../../contracts";
import { fmtUsd } from "../../shared/format";
import { applicationDecidedTick, approvalDecidedTick, LAST_TICK, outletFromText, reportTick } from "./derive";

export interface Focus {
  outlet?: string;
  caseId?: string;
  contactId?: string;
  applicationId?: string;
  decisionId?: string;
}

export interface Chapter {
  id: string;
  marker: string; // short label on the scrubber
  title: string;
  page: string; // route path
  start: number;
  end: number;
  what: string;
  why: string;
  guardrail: string;
  focus?: Focus;
  countdown?: { approvalId: string; decidedTick: number; decidedText: string };
  dwellMs?: number;
}

const clampTick = (t: number) => Math.max(0, Math.min(LAST_TICK, t));

/** Chapters of the "Play the day" tour, derived from the bundle so they work for any featured day. */
export function buildChapters(b: DayBundle): Chapter[] {
  const ch: Chapter[] = [];
  const ev = b.events;
  const outlets = b.outlets.length;
  const towns = b.towns.length;
  const inj = ev.find((e) => e.type === "injection" && e.ref === "surge") ?? ev.find((e) => e.type === "injection");
  const firstAlert = ev.find((e) => e.type === "fraud_alert");

  ch.push({
    id: "morning", marker: "Start", title: "A normal morning", page: "/", start: 0,
    end: clampTick(Math.min(inj ? inj.tick - 1 : 10, 10)),
    what: `${outlets} outlets in ${towns} towns. Two lanes run on the same seeded world: today's operations (baseline) and AFN.`,
    why: "Same customers, same demand, same fraud. The only difference between the lanes is the five agents.",
    guardrail: "Every agent write goes through the Policy Gateway; money is computed by code, never by a model.",
    dwellMs: 6000,
  });

  if (inj) {
    ch.push({
      id: "surge", marker: "Surge", title: "Payday surge", page: "/liquidity", start: inj.tick, end: clampTick(inj.tick + 6),
      what: `${inj.text} Outlets turn amber; the Liquidity agent sends e-float and vans before they run dry.`,
      why: "A float-out is a customer turned away and a lost fee. Acting on a forecast beats reacting to a phone call.",
      guardrail: "Transfers up to USD 500 run automatically; USD 500-5,000 need approval; above USD 5,000 are denied.",
    });
  }

  if (firstAlert) {
    const opened = ev.find((e) => e.type === "case_opened" && e.tick >= firstAlert.tick);
    const c = b.cases[0];
    ch.push({
      id: "ring", marker: "Ring", title: "Collusion ring detected", page: "/fraud", start: firstAlert.tick,
      end: clampTick((opened?.tick ?? firstAlert.tick) + 2),
      what: `${firstAlert.text} ${opened ? opened.text : ""}`.trim(),
      why: "Deterministic signals raise the alert; the investigator connects outlets through a shared beneficiary, SIM swaps and devices.",
      guardrail: "The fraud agent can place a watch but cannot suspend: suspension is a compliance decision.",
      focus: c ? { caseId: c.case_id } : undefined,
    });
  }

  const hold = ev.find((e) => e.type === "hold");
  if (hold) {
    const d = b.decisions.find((x) => x.agent === "liquidity" && x.ref === hold.ref && x.tick === hold.tick);
    ch.push({
      id: "hold", marker: "Hold", title: "Hold for fraud risk", page: "/liquidity", start: clampTick(hold.tick - 1),
      end: clampTick(hold.tick + 1),
      what: hold.text,
      why: "Agents coordinate: before refilling, Liquidity checks fraud risk. It will not send cash into a suspected ring.",
      guardrail: "Fraud hold: refills to outlets on watch are blocked and replanned (handoff liquidity → fraud).",
      focus: { outlet: hold.ref ?? undefined, decisionId: d?.decision_id },
    });
  }

  const decidedApproval = b.approvals
    .filter((a) => a.status !== "pending" && approvalDecidedTick(a) != null)
    .sort((x, y) => x.tick - y.tick)[0];
  if (decidedApproval) {
    const dt = approvalDecidedTick(decidedApproval)!;
    const who = decidedApproval.actor_kind === "human" ? decidedApproval.decided_by : "the simulated compliance officer";
    ch.push({
      id: "approval", marker: "Approval", title: "Compliance decides", page: "/fraud", start: clampTick(decidedApproval.tick - 1),
      end: decidedApproval.tick,
      what: `${decidedApproval.reason} The agent requests suspension with evidence and policy references.`,
      why: "Agents recommend, humans decide. The approval record names who decided, when and on what evidence.",
      guardrail: "Suspend an outlet: compliance approval only. Agents can only call request_suspension_approval.",
      focus: { caseId: decidedApproval.ref ?? undefined },
      countdown: {
        approvalId: decidedApproval.approval_id,
        decidedTick: dt,
        decidedText: `Recorded decision: ${decidedApproval.status} by ${who} at ${decidedApproval.decided_sim_time}.`,
      },
    });
  }

  const esc = b.applications.find((a) => a.status === "escalated" && a.checks.sanctions?.status !== "pass")
    ?? b.applications.find((a) => a.status === "escalated");
  if (esc) {
    const dt = applicationDecidedTick(esc, ev) ?? esc.received_tick + 2;
    const reason = Object.values(esc.checks).find((c) => c.status !== "pass")?.detail ?? "a check did not pass";
    ch.push({
      id: "kyc", marker: "KYC", title: "Onboarding escalation", page: "/onboarding", start: esc.received_tick, end: clampTick(dt + 1),
      what: `${esc.application_id}: ${reason}. The KYC agent escalates to a human instead of deciding.`,
      why: "Clean files are approved in minutes instead of 14 days; the hard cases go to people.",
      guardrail: "A sanctions near-match always escalates; no approval without all checks passed and consent recorded.",
      focus: { applicationId: esc.application_id },
    });
  }

  const afterTick = esc ? esc.received_tick : 30;
  const handoffs = ev.filter((e) => e.type === "handoff" && e.agent === "support");
  const ho = handoffs.find((e) => e.tick >= afterTick) ?? handoffs[0];
  if (ho) {
    const outlet = ho.ref ?? outletFromText(ho.text);
    const contact = b.contacts.find((c) => c.outlet_id === outlet && Math.abs(c.tick - ho.tick) <= 2)
      ?? b.contacts.find((c) => c.outcome.startsWith("handoff"));
    const denials = ev.filter((e) => e.type === "gateway_denied" && e.agent === "support").length;
    ch.push({
      id: "support", marker: "Support", title: "Support hands off", page: "/support", start: clampTick(ho.tick - 1), end: clampTick(ho.tick + 1),
      what: `${ho.text}. An outlet on a feature phone asks for help over USSD; the support agent hands the request to the right agent.`,
      why: "Most contacts are answered without the contact centre; low-end phones are first-class.",
      guardrail: `The session is bound to one outlet by the gateway: ${denials} attempts to read other outlets were denied today.`,
      focus: contact ? { contactId: contact.contact_id } : undefined,
    });
  }

  const rep = b.reports.find((r) => r.kind === "daily_return") ?? b.reports[0];
  if (rep) {
    const t = reportTick(rep, ev);
    ch.push({
      id: "reports", marker: "Reports", title: "Reports with verified figures", page: "/reports", start: clampTick(t - 1), end: t,
      what: `${rep.title}: ${rep.verified_count} of ${rep.total_count} figures verified against computed data.`,
      why: "The model writes the narrative; every number comes from code and is checked before the draft is saved.",
      guardrail: "A draft is blocked if any number or citation does not match. Nothing is submitted automatically.",
    });
  }

  const pending = b.approvals.find((a) => a.status === "pending");
  if (pending) {
    const c = b.cases.find((x) => x.case_id === pending.ref);
    ch.push({
      id: "pending", marker: "Pending", title: "A case left for a human", page: "/fraud", start: clampTick(pending.tick - 1), end: LAST_TICK,
      what: `${pending.reason}${c?.confidence != null ? ` Confidence ${Math.round(c.confidence * 100)}%.` : ""} ${c?.challenger_summary ?? ""}`.trim(),
      why: "Weak evidence is not auto-approved. The case waits for a named person; it can be decided live.",
      guardrail: "The simulated officer only approves strong cases (confidence ≥ 0.8 and ≥ 2 evidence items).",
      focus: { caseId: pending.ref ?? undefined },
      dwellMs: 9000,
    });
  }

  const loss = b.day.kpis ? b.day.kpis.baseline.fraud_loss_usd - b.day.kpis.afn.fraud_loss_usd : null;
  ch.push({
    id: "trust", marker: "Trust", title: "How we know", page: "/trust", start: LAST_TICK, end: LAST_TICK,
    what: "Scorecard against the four targets, cost per outcome, evaluations, fairness, invariants and the audit chain.",
    why: loss != null ? `Today alone: ${fmtUsd(loss)} fraud losses avoided in the simulation, at a model cost of ${fmtUsd(b.day.cost_usd, { cents: true })}.` : "Outcomes, cost and evidence in one place.",
    guardrail: "Misses are shown as misses; every number carries its provenance.",
    dwellMs: 9000,
  });

  // Keep the clock moving forward: order middle chapters by their key moment (end) and never rewind.
  const [first, ...rest] = ch;
  const last = rest.pop()!;
  rest.sort((x, y) => x.end - y.end);
  let prevEnd = first.end;
  for (const c of rest) {
    c.start = Math.max(c.start, prevEnd);
    c.end = Math.max(c.end, c.start);
    prevEnd = c.end;
  }
  return [first, ...rest, last];
}
