"""KYC agent (L3): a state graph, so no check can be skipped.

observe → review the checks (code) → decide (model, or rules) → guard (code: approval only when every check passed) →
approve, ask for information, or escalate to a person; a reused national ID also goes to the Fraud agent.
"""

import json

from afn_agents.foundry import ContentBlocked, ModelUnavailable
from afn_agents.runtime import Ctx, Flow

PASS = {"match", "complete", "clear", "none", "recorded"}
ASK = {
    "sw": "Habari, tafadhali tuma {item} ili tukamilishe usajili wa duka lako.",
    "en": "Hello, please send {item} so we can complete your outlet registration.",
}


def rules_decide(v: dict) -> dict:
    c = v["checks"]
    if c["documents"] == "missing" or c["consent"] == "missing":
        item = "the missing document" if c["documents"] == "missing" else "your consent to data processing"
        return {"action": "request_info", "refer_to_fraud": False, "reason": "A document or consent is missing.",
                "applicant_message": ASK.get(v["language"], ASK["en"]).format(item=item)}
    if c["duplicate"] == "match":
        return {"action": "escalate", "refer_to_fraud": True, "reason": "The national ID is already registered "
                "to another outlet (KYC-2.3).", "applicant_message": ""}
    if c["sanctions"] != "clear" or c["identity"] != "match":
        return {"action": "escalate", "refer_to_fraud": False, "reason": "A near-match or a name difference "
                "needs a person (KYC-2.3).", "applicant_message": ""}
    return {"action": "approve", "refer_to_fraud": False, "reason": "Every check passed (KYC-1.1).",
            "applicant_message": ""}


async def handle(ctx: Ctx, llm) -> None:
    d = ctx.dec
    v = await ctx.core.observe(ctx.work.id)
    ctx.view = v
    aid = v["application_id"]
    failing = [k for k, x in v["checks"].items() if x not in PASS]
    d.rec.saw = {"application": aid, "town": v["town"], "checks": v["checks"], "notes": v["notes"],
                 "waiting_hours": v["waiting_hours"]}

    async def review(s: dict) -> None:
        d.step("review", "All checks passed" if not failing else f"Needs attention: {', '.join(failing)}",
               ok=not failing)
        s["next"] = "decide"

    async def decide(s: dict) -> None:
        out = None
        if ctx.foundry:
            try:
                out = await llm.run(ctx, "kyc", json.dumps(v))
            except (ModelUnavailable, ContentBlocked) as exc:
                d.fallback(str(exc))
        out = out or rules_decide(v)
        s["d"] = out
        d.rec.reason = out["reason"]
        d.step("decide", f"{'Model' if d.rec.brain == 'foundry' else 'Rules'}: {out['action']}"
               + (" + refer to Fraud" if out.get("refer_to_fraud") else "") + f". {out['reason']}")
        s["next"] = "guard"

    async def guard(s: dict) -> None:
        if s["d"]["action"] == "approve" and failing:
            s["d"] = rules_decide(v)
            d.step("guard", "Approval blocked by code: a check has not passed. Rules decision applied.", ok=False)
        else:
            d.step("guard", "Decision consistent with the checks")
        s["next"] = s["d"]["action"]

    async def approve(s: dict) -> None:
        res = await ctx.act("approve_outlet", {"application_id": aid})
        s["verdict"] = res.verdict
        d.step("approve", f"{res.verdict}: {res.message}", ok=res.verdict != "refused", checks=res.checks)

    async def request_info(s: dict) -> None:
        msg = s["d"].get("applicant_message") or rules_decide(v)["applicant_message"] or ASK["en"].format(
            item="the missing item")
        res = await ctx.act("request_info", {"application_id": aid, "message": msg[:320]})
        s["verdict"] = res.verdict
        d.step("request_info", f"{res.verdict}: “{msg}”", ok=res.verdict != "refused")

    async def escalate(s: dict) -> None:
        if s["d"].get("refer_to_fraud") or v["checks"]["duplicate"] == "match":
            r = await ctx.act("refer_to_fraud", {"application_id": aid, "reason": "National ID reused"})
            d.step("refer_to_fraud", f"{r.verdict}: {r.message}")
            s["fraud"] = True
        res = await ctx.act("escalate_application", {"application_id": aid, "reason": s["d"]["reason"][:400]})
        s["verdict"] = res.verdict
        d.step("escalate", f"{res.verdict}: {res.message}", ok=res.verdict != "refused")

    flow = (Flow("kyc").step("review", review).step("decide", decide).step("guard", guard)
            .step("approve", approve, True).step("request_info", request_info, True).step("escalate", escalate, True)
            .edge("review", "decide").edge("decide", "guard").edge("guard", "approve")
            .edge("guard", "request_info").edge("guard", "escalate"))
    s = await flow.run({})
    act = s["d"]["action"]
    d.rec.choice = {"action": act, "refer_to_fraud": bool(s.get("fraud"))}
    prefix = "Shadow: " if s.get("verdict") == "shadow" else ""
    if act == "approve" and s.get("verdict") in ("executed", "shadow"):
        h = v["waiting_hours"]
        took = f"{max(1, round(h * 60))} min" if h < 1 else (f"{h:.0f} h" if h < 48 else f"{h / 24:.0f} days")
        d.finish(f"{prefix}KYC agent approved {aid} ({v['town']}) {took} after it arrived")
    elif act == "request_info":
        d.finish(f"{prefix}KYC agent asked applicant {aid} for {', '.join(failing) or 'information'}")
    else:
        d.finish(f"{prefix}KYC agent sent {aid} to a reviewer: {s['d']['reason'][:90]}"
                 + (" · shared with Fraud" if s.get("fraud") else ""))
