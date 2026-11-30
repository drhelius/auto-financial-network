"""KYC Onboarding agent (L3): state graph checks -> decide -> approve_outlet / escalate / request_info."""

from dataclasses import dataclass, field

from afn_shared.models import Application, CheckResult

from afn_agents.decision import Decision
from afn_agents.runtime import Ctx, data_block, decision_scope
from afn_agents.schemas import KycDecision
from afn_agents.workflow import FlowState, run_flow

CHECK_TOOLS = {"id": "verify_id", "sanctions": "screen_sanctions", "duplicate": "check_duplicate",
               "consent": "check_consent"}


def as_check(result: dict) -> CheckResult:
    for candidate in (result, result.get("check"), result.get("result")):
        if isinstance(candidate, dict) and "status" in candidate:
            try:
                return CheckResult.model_validate({k: candidate.get(k) for k in ("status", "score", "detail")
                                                   if candidate.get(k) is not None})
            except ValueError:
                break
    return CheckResult(status="pending", detail="unrecognised check result")


def _missing(name: str, check: CheckResult) -> bool:
    if name == "consent":
        return check.status != "pass"
    return check.status in ("fail", "pending") and "missing" in check.detail.lower()


def rules_decision(app: Application, checks: dict[str, CheckResult]) -> KycDecision:
    sanctions, duplicate = checks.get("sanctions"), checks.get("duplicate")
    if sanctions and sanctions.status in ("warn", "fail"):
        return KycDecision(decision="escalate", rationale="Sanctions or PEP near-match must be escalated (KYC-2.3).",
                           citations=["KYC-2.3"])
    if duplicate and duplicate.status in ("warn", "fail"):
        return KycDecision(decision="escalate", rationale="Possible duplicate identity, phone or device (KYC-2.3).",
                           citations=["KYC-2.3"])
    missing = [name for name, c in checks.items() if _missing(name, c)]
    if not app.consent and "consent" not in missing:
        missing.append("consent")
    if missing:
        cites = ["KYC-2.1"] if missing == ["consent"] else (["KYC-1.2", "KYC-2.1"] if "consent" in missing
                                                         else ["KYC-1.2"])
        return KycDecision(decision="request_info", missing=missing,
                           rationale=f"Missing information: {', '.join(missing)}.", citations=cites)
    if len(checks) == 4 and all(c.status == "pass" for c in checks.values()):
        return KycDecision(decision="approve", rationale="All four checks passed and consent recorded (KYC-1.1).",
                           citations=["KYC-1.1"])
    return KycDecision(decision="escalate", rationale="Checks are inconclusive; a human reviewer decides (KYC-2.3).",
                       citations=["KYC-2.3"])


@dataclass
class KycState(FlowState):
    ctx: Ctx | None = None
    dec: Decision | None = None
    app: Application | None = None
    checks: dict[str, CheckResult] = field(default_factory=dict)
    decision: KycDecision | None = None


def _public_view(app: Application) -> dict:
    """What the model sees: no name, pseudonymised IDs only."""
    return app.model_dump(mode="json", exclude={"applicant_name", "phone", "checks"})


async def _checks(s: KycState) -> None:
    with s.dec.span("context"):
        s.dec.see(application=_public_view(s.app))
    for name, tool in CHECK_TOOLS.items():
        resp = await s.dec.tool(s.ctx.executor, tool, {"application_id": s.app.application_id},
                                rationale=f"KYC check: {name}")
        s.checks[name] = as_check(resp.result) if resp.verdict == "read" else CheckResult(
            status="pending", detail=f"check unavailable ({resp.rule_id})")


async def _decide(s: KycState) -> None:
    prompt = "\n".join([
        "Decide this onboarding application from the four check results.",
        data_block("application", _public_view(s.app)),
        data_block("checks", {k: v.model_dump(mode="json") for k, v in s.checks.items()}),
    ])
    result = await s.ctx.think("kyc", s.dec, prompt, tool_choice="none")
    s.decision = KycDecision.model_validate(result.data) if result is not None else rules_decision(s.app, s.checks)


async def _act(s: KycState) -> None:
    d, dec, ex, app_id = s.decision, s.dec, s.ctx.executor, s.app.application_id
    if d.decision == "approve":
        resp = await dec.tool(ex, "approve_outlet", {"application_id": app_id, "rationale": d.rationale[:500]},
                              rationale=d.rationale)
    elif d.decision == "request_info":
        resp = await dec.tool(ex, "request_info", {"application_id": app_id, "missing": d.missing or ["documents"]},
                              rationale=d.rationale)
    else:
        resp = await dec.tool(ex, "escalate", {"application_id": app_id, "reason": d.rationale[:500]},
                              rationale=d.rationale)
    dec.rationale = d.rationale
    dec.citations = list(d.citations)
    dec.output.update({"decision": d.decision, "missing": d.missing, "verdict": resp.verdict,
                       "rule_id": resp.rule_id, "checks": {k: v.status for k, v in s.checks.items()}})


async def decide_application(ctx: Ctx, app: Application) -> Decision:
    dec = ctx.new_decision("kyc", "onboarding", ref=app.application_id, spec="kyc")
    async with decision_scope(dec):
        await run_flow("kyc", [("checks", _checks), ("decide", _decide), ("act", _act)],
                       KycState(ctx=ctx, dec=dec, app=app))
    await ctx.emit(dec)
    return dec
