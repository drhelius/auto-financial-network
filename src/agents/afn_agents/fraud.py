"""Fraud Detection agent (L2): Agent Framework workflow with reflection and human-in-the-loop.

investigate (read tools) -> open case and place watch -> challenger tries to refute (separate prompt agent) -> one
revision -> request_suspension_approval with evidence and policy refs (or monitor / dismiss). Suspension is decided by
compliance in core (simulated officer or a human in the approvals inbox); the workflow ends at the request.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from afn_shared.models import Alert

from afn_agents.decision import Decision
from afn_agents.runtime import Ctx, RecordingExecutor, data_block, decision_scope, dump
from afn_agents.schemas import Challenge, FraudFinding
from afn_agents.workflow import FlowState, run_flow

STRONG_KINDS = {"sim_swap", "structuring", "circular_flow", "shared_beneficiary", "onboarding_link", "scam_report"}
STRONG_SIGNALS_TO_SUSPEND = 3
MIN_EVIDENCE = 2
_OUTLET_ID = re.compile(r"\bOUT-\d+\b")


# ---------------------------------------------------------------- deterministic evidence analysis
def collect_evidence(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Evidence-like objects ({evidence_id, kind, ...}) found anywhere in tool results."""
    found: dict[str, dict[str, Any]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "evidence_id" in node and "kind" in node:
                found.setdefault(str(node["evidence_id"]), node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for r in results:
        walk(r)
    return list(found.values())


def _non_empty(result: dict[str, Any], *keys: str) -> bool:
    return any(isinstance(result.get(k), list) and result.get(k) for k in keys)


def signal_kinds(alert: Alert, by_tool: dict[str, dict[str, Any]]) -> set[str]:
    kinds = {e["kind"] for e in collect_evidence(list(by_tool.values())) if e.get("kind") in STRONG_KINDS}
    if alert.kind in STRONG_KINDS and alert.score >= 0.5:
        kinds.add(alert.kind)
    if _non_empty(by_tool.get("get_shared_beneficiaries", {}), "shared_beneficiaries", "beneficiaries", "shared"):
        kinds.add("shared_beneficiary")
    if _non_empty(by_tool.get("get_sim_device_history", {}), "sim_swaps", "swaps", "recent_swaps"):
        kinds.add("sim_swap")
    if _non_empty(by_tool.get("get_onboarding_record", {}), "links", "linked_outlets", "onboarding_links"):
        kinds.add("onboarding_link")
    return kinds


def outlets_in(results: list[dict[str, Any]], primary: str) -> list[str]:
    ids = {primary}
    for e in collect_evidence(results):
        ids.update(o for o in e.get("outlets", []) if isinstance(o, str))
    return sorted(ids)[:20]


def rules_finding(alert: Alert, by_tool: dict[str, dict[str, Any]]) -> FraudFinding:
    """Monitor unless at least three distinct strong signals (then request suspension)."""
    results = list(by_tool.values())
    kinds = signal_kinds(alert, by_tool)
    evidence = collect_evidence(results)
    n = len(kinds)
    if n >= STRONG_SIGNALS_TO_SUSPEND:
        return FraudFinding(
            recommendation="suspend", confidence=min(0.95, 0.5 + 0.1 * n),
            outlet_ids=outlets_in(results, alert.outlet_id), evidence_ids=[e["evidence_id"] for e in evidence][:20],
            policy_refs=["FRD-3.2", "AML-4.1"],
            summary=f"{n} independent strong signals ({', '.join(sorted(kinds))}) indicate coordinated activity.",
        )
    return FraudFinding(
        recommendation="monitor", confidence=0.4 + 0.1 * n, outlet_ids=[alert.outlet_id],
        evidence_ids=[e["evidence_id"] for e in evidence][:20], policy_refs=["FRD-3.1", "FRD-4.1"],
        summary=f"Only {n} strong signal(s) ({', '.join(sorted(kinds)) or 'none'}): monitor under enhanced watch.",
    )


def rules_challenge(finding: FraudFinding, kinds: set[str]) -> Challenge:
    if finding.recommendation == "suspend" and len(kinds) < STRONG_SIGNALS_TO_SUSPEND:
        return Challenge(verdict="weaken", weaknesses=["fewer than three independent strong signals"],
                         decoy_explanation="Pattern is consistent with legitimate high-volume activity.",
                         suggested_recommendation="monitor", summary="Evidence does not meet FRD-3.2.")
    return Challenge(verdict="uphold", weaknesses=[], suggested_recommendation=finding.recommendation,
                     summary="Evidence is consistent with the recommendation.")


def revise(finding: FraudFinding, challenge: Challenge) -> FraudFinding:
    if challenge.verdict == "uphold":
        return finding
    rec = challenge.suggested_recommendation
    if challenge.verdict == "weaken" and finding.recommendation == "suspend":
        rec = "monitor"
    return finding.model_copy(update={"recommendation": rec, "policy_refs": finding.policy_refs or ["FRD-4.1"],
                                      "confidence": min(finding.confidence, 0.6)})


# ---------------------------------------------------------------- workflow
@dataclass
class FraudState(FlowState):
    ctx: Ctx | None = None
    alert: Alert | None = None
    inv: Decision | None = None
    chal: Decision | None = None
    recorder: RecordingExecutor | None = None
    draft: FraudFinding | None = None
    final: FraudFinding | None = None
    challenge: Challenge | None = None
    response_id: str | None = None
    case_id: str | None = None
    case: dict[str, Any] = field(default_factory=dict)
    watched: set[str] = field(default_factory=set)

    def by_tool(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for tool, _, resp in self.recorder.calls:
            if resp.verdict == "read":
                out.setdefault(tool, {}).update(resp.result)
        return out


async def _rules_reads(s: FraudState) -> None:
    dec, ex, a = s.inv, s.recorder, s.alert
    await dec.tool(ex, "get_alert", {"alert_id": a.alert_id}, rationale="investigate alert")
    related = await dec.tool(ex, "get_related_outlets", {"outlet_id": a.outlet_id}, rationale="neighbourhood graph")
    linked = sorted(set(_OUTLET_ID.findall(str(related.result))) - {a.outlet_id})[:9]
    await dec.tool(ex, "get_shared_beneficiaries", {"outlet_ids": [a.outlet_id, *linked]}, rationale="shared flows")
    await dec.tool(ex, "get_sim_device_history", {"outlet_id": a.outlet_id}, rationale="SIM and device changes")
    await dec.tool(ex, "get_onboarding_record", {"outlet_id": a.outlet_id}, rationale="onboarding links")


async def _investigate(s: FraudState) -> None:
    dec = s.inv
    with dec.span("context"):
        dec.see(alert=s.alert)
    prompt = "\n".join([
        "Investigate this alert with the read tools, then return your finding.",
        data_block("alert", dump(s.alert)),
    ])
    result = await s.ctx.think("fraud_investigator", dec, prompt, executor=s.recorder)
    if result is not None:
        s.draft = FraudFinding.model_validate(result.data)
        s.response_id = result.response_id
        return
    if not {"get_alert", "get_sim_device_history"} <= {c[0] for c in s.recorder.calls}:
        await _rules_reads(s)
    s.draft = rules_finding(s.alert, s.by_tool())


async def _open_case(s: FraudState) -> None:
    if s.draft.recommendation == "dismiss":
        return
    await _ensure_case(s, s.draft)


async def _ensure_case(s: FraudState, finding: FraudFinding) -> None:
    dec, ex = s.inv, s.ctx.executor
    outlets = finding.outlet_ids or [s.alert.outlet_id]
    if s.case_id is None:
        resp = await dec.tool(ex, "open_case", {"alert_ids": [s.alert.alert_id], "outlet_ids": outlets,
                                                 "summary": finding.summary[:500]}, rationale=finding.summary)
        s.case_id = resp.result.get("case_id") if resp.verdict in ("executed", "shadow") else None
        if s.case_id:
            dec.ref = s.case_id
            s.case = {k: resp.result.get(k) for k in ("case_id", "outlets", "evidence")}
    if s.case_id:
        for outlet in outlets[:5]:
            if outlet not in s.watched:
                s.watched.add(outlet)
                await dec.tool(ex, "place_watch", {"outlet_id": outlet, "case_id": s.case_id,
                                                   "reason": "Enhanced monitoring during investigation (FRD-3.1)"},
                               rationale=finding.summary)


async def _challenge(s: FraudState) -> None:
    chal = s.chal
    if s.case_id:
        chal.ref = s.case_id
    async with decision_scope(chal):
        with chal.span("context"):
            chal.see(alert=s.alert, finding=s.draft)
        prompt = "\n".join([
            "Try to refute the investigator's finding. Consider innocent explanations (decoys).",
            data_block("alert", dump(s.alert)),
            data_block("investigator_finding", dump(s.draft)),
        ])
        result = await s.ctx.think("fraud_challenger", chal, prompt)
        if result is not None:
            s.challenge = Challenge.model_validate(result.data)
        else:
            s.challenge = rules_challenge(s.draft, signal_kinds(s.alert, s.by_tool()))
        chal.output = {**chal.output, **s.challenge.model_dump(mode="json")}
        chal.rationale = s.challenge.summary
        chal.citations = list(s.draft.policy_refs)
    await s.ctx.emit(chal)


async def _revise(s: FraudState) -> None:
    dec = s.inv
    if s.response_id and not dec.degraded and s.challenge.verdict != "uphold":
        prompt = "\n".join([
            "The challenger reviewed your finding. Revise it once and return the final finding. Cite evidence_ids "
            "from the case evidence register and only outlets that are in the case; if the register holds fewer IDs "
            "than you would like, cite those it has.",
            data_block("challenger", dump(s.challenge)),
            *([data_block("case", s.case)] if s.case else []),
        ])
        result = await s.ctx.think("fraud_investigator", dec, prompt, executor=s.recorder,
                                   previous_response_id=s.response_id)
        if result is not None:
            s.final = FraudFinding.model_validate(result.data)
            return
    s.final = revise(s.draft, s.challenge)


def _grounded(s: FraudState, f: FraudFinding) -> tuple[list[str], list[str]]:
    """Evidence and outlets for the approval request, restricted to the case register (model IDs kept if valid)."""
    register = [e["evidence_id"] for e in s.case.get("evidence") or []] or \
        [e["evidence_id"] for e in collect_evidence(list(s.by_tool().values()))]
    by_alert = {e.get("alert_id"): e["evidence_id"] for e in s.case.get("evidence") or [] if e.get("alert_id")}
    cited = list(dict.fromkeys(by_alert.get(e, e) for e in f.evidence_ids))
    evidence = [e for e in cited if e in register] or register
    if len(evidence) < MIN_EVIDENCE:  # FRD-3.2 has two parts: carry both when the register holds them
        evidence += [e for e in register if e not in evidence][:MIN_EVIDENCE - len(evidence)]
    in_case = s.case.get("outlets") or []
    outlets = [o for o in f.outlet_ids if o in in_case] or in_case or [s.alert.outlet_id]
    if evidence != f.evidence_ids or outlets != f.outlet_ids:
        s.inv.output["grounded"] = {"evidence_ids": evidence, "outlet_ids": outlets}
    return evidence, outlets


async def _act(s: FraudState) -> None:
    dec, f = s.inv, s.final
    if f.recommendation in ("suspend", "monitor"):
        await _ensure_case(s, f)
    if f.recommendation == "suspend" and s.case_id:
        evidence, outlets = _grounded(s, f)
        await dec.tool(s.ctx.executor, "request_suspension_approval", {
            "case_id": s.case_id, "outlet_ids": outlets, "reason": f.summary[:500],
            "evidence_ids": evidence[:20], "policy_refs": f.policy_refs or ["FRD-3.2"],
            "confidence": round(f.confidence, 2)}, rationale=f.summary)
    dec.rationale = f.summary
    dec.citations = list(f.policy_refs)
    dec.output.update({"draft": s.draft.model_dump(mode="json"), "final": f.model_dump(mode="json"),
                       "challenge": s.challenge.verdict, "case_id": s.case_id,
                       "case_outlets": s.case.get("outlets") or [], "recommendation": f.recommendation})


# ---------------------------------------------------------------- triage (no model call)
NETWORK_KINDS = {"shared_beneficiary", "circular_flow", "onboarding_link"}
ESCALATED = "suspension_requested"


def _signal(kind: str) -> str:
    return "network" if kind in NETWORK_KINDS else kind


def cover(covered: dict[str, set[str]], outlets: list[str], kinds: set[str]) -> None:
    """Record that `outlets` belong to one investigation that has seen `kinds` (one shared set per case)."""
    shared: set[str] = set(kinds)
    olds = {id(covered[o]): covered[o] for o in outlets if o in covered}
    for old in olds.values():
        shared |= old
    for o, v in list(covered.items()):
        if id(v) in olds:
            covered[o] = shared
    for o in outlets:
        covered[o] = shared


def triage(alerts: list[Alert], covered: dict[str, set[str]]) -> tuple[list[Alert], list[tuple[Alert, str, str]]]:
    """Split new alerts into full investigations and recorded triage notes.

    Weak single signals are dismissed (FRD-1.1). An outlet already under investigation is re-investigated only when a
    new kind of signal appears (escalation as evidence builds); repeats are linked to the open investigation, as are
    repeats of a network pattern raised in the same batch. `covered` (outlet -> signal kinds seen by its case) is
    updated in place.
    """
    investigate: list[Alert] = []
    notes: list[tuple[Alert, str, str]] = []
    network: dict[str, str] = {}
    batch: set[str] = set()
    # Ties: network alerts on an outlet with another strong alert go first, so the ring is investigated once.
    strong = {a.outlet_id for a in alerts if a.score >= 0.5 and _signal(a.kind) != "network"}
    for a in sorted(alerts, key=lambda x: (-x.score, x.outlet_id not in strong, x.alert_id)):
        seen = covered.get(a.outlet_id)
        sig = _signal(a.kind)
        if a.score < 0.5:
            notes.append((a, "dismiss", "Single weak signal consistent with legitimate activity (FRD-1.1)."))
        elif seen is not None and ESCALATED in seen:
            notes.append((a, "monitor", f"{a.outlet_id} is already escalated for suspension; signal added to it."))
        elif seen is not None and (sig in seen or a.outlet_id in batch):
            seen.add(sig)
            if sig == "network":
                network.setdefault(sig, a.alert_id)
            notes.append((a, "monitor", f"{a.outlet_id} is already under investigation; signal added to it."))
        elif sig == "network" and sig in network:
            notes.append((a, "monitor", f"Same {a.kind.replace('_', ' ')} pattern as {network[sig]}; "
                                        "investigated together."))
        else:
            if sig == "network":
                network[sig] = a.alert_id
            if seen is None:
                cover(covered, [a.outlet_id], {sig})
            else:
                seen.add(sig)
            batch.add(a.outlet_id)
            investigate.append(a)
    return investigate, notes


async def triage_note(ctx: Ctx, alert: Alert, recommendation: str, text: str) -> Decision:
    dec = ctx.new_decision("fraud", "investigator", ref=alert.alert_id)
    async with decision_scope(dec):
        dec.see(alert=alert)
        dec.rationale = text
        dec.citations = ["FRD-1.1"] if recommendation == "dismiss" else ["FRD-3.1"]
        dec.output.update({"recommendation": recommendation, "triage": True})
    await ctx.emit(dec)
    return dec


async def investigate_alert(ctx: Ctx, alert: Alert) -> tuple[Decision, Decision]:
    inv = ctx.new_decision("fraud", "investigator", ref=alert.alert_id, spec="fraud_investigator")
    chal = ctx.new_decision("fraud", "challenger", ref=alert.alert_id, spec="fraud_challenger")
    state = FraudState(ctx=ctx, alert=alert, inv=inv, chal=chal, recorder=RecordingExecutor(ctx.executor))
    async with decision_scope(inv):
        await run_flow("fraud", [("investigate", _investigate), ("open_case", _open_case),
                                 ("challenge", _challenge), ("revise", _revise), ("act", _act)], state)
    await ctx.emit(inv)
    return inv, chal
