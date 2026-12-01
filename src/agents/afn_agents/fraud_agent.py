"""Fraud agent (L2, recommends): investigator, then challenger (reflection), then a person decides.

observe alert → investigate (model with read tools) → dismiss, or open a case and place a watch → challenge (a second
model argues the innocent explanation) → request suspension of the outlets that survive. A person always decides.
"""

import json

from afn_agents.foundry import ContentBlocked, ModelUnavailable
from afn_agents.runtime import Ctx, Flow

STRONG = {"sim_swap", "shared_beneficiary", "circular", "duplicate_id"}


def rules_investigate(alert: dict) -> dict:
    by: dict[str, list[dict]] = {}
    for s in alert["signals"]:
        by.setdefault(s["outlet"], []).append(s)
    outlets = sorted(o for o, ss in by.items() if any(s["kind"] in STRONG for s in ss) or len(ss) >= 2)
    evidence = [s["id"] for s in alert["signals"] if s["outlet"] in outlets]
    kinds = {s["kind"] for s in alert["signals"]}
    if not outlets:
        return {"recommendation": "dismiss", "outlets": [], "evidence_ids": [], "policy_refs": ["FRD-1.1"],
                "summary": "Only weak signals without corroboration.", "confidence": 0.4}
    refs = ["FRD-3.2"] + (["FRD-2.1"] if "sim_swap" in kinds else []) + (["FRD-2.2"] if "structuring" in kinds else [])
    ring = len(outlets) >= 3 or any(h["outlet"] in outlets for h in alert.get("history", []))
    rec = "suspend" if ring and len(evidence) >= 2 and kinds & {"sim_swap", "shared_beneficiary", "circular"} \
        else "watch"
    return {"recommendation": rec, "outlets": outlets, "evidence_ids": evidence, "policy_refs": refs,
            "summary": f"{len(outlets)} outlets linked by {', '.join(sorted(kinds))}.", "confidence": 0.7}


async def rules_challenge(ctx: Ctx, case: dict, alert: dict) -> dict:
    keep, remove = [], []
    by: dict[str, set[str]] = {}
    for s in alert["signals"]:
        by.setdefault(s["outlet"], set()).add(s["kind"])
    for o in case["outlets"]:
        prof = (await ctx.act("get_outlet_profile", {"outlet_id": o})).data or {}
        kinds = by.get(o, set())
        busy = prof.get("days_since_onboarding", 0) > 180 and kinds <= {"structuring", "shared_beneficiary"}
        if busy:
            remove.append({"outlet": o, "reason": f"Established {prof.get('type', 'shop')} "
                           f"({prof.get('days_since_onboarding')} days) with only large legitimate cash-outs."})
        else:
            keep.append(o)
    return {"keep": keep, "remove": remove,
            "counter_arguments": ["Busy, long-established shops make large payday withdrawals legitimately."]}


async def handle(ctx: Ctx, llm) -> None:
    d = ctx.dec
    alert = await ctx.core.observe(ctx.work.id)
    ctx.view = alert
    d.rec.saw = {"alert": alert["alert_id"], "town": alert["town"], "score": alert["score"],
                 "outlets": alert["outlets"], "signals": alert["signals"], "history": alert.get("history", [])}
    seen = len({h["outlet"] for h in alert.get("history", [])})
    d.step("observe", f"Alert {alert['alert_id']} in {alert['town']}: {len(alert['outlets'])} outlets, "
           f"{len(alert['signals'])} signals" + (f", {seen} flagged in the last 14 days" if seen else ""))

    async def investigate(s: dict) -> None:
        case = None
        if ctx.foundry:
            try:
                case = await llm.run(ctx, "fraud_investigator", json.dumps(
                    {"alert": alert, "task": "Investigate with your tools, then return the case."}))
                known = {x["id"] for x in alert["signals"]}
                case["evidence_ids"] = [e for e in case["evidence_ids"] if e in known]
                case["outlets"] = [o for o in case["outlets"] if o in alert["outlets"]]
                if case["recommendation"] != "dismiss" and not case["outlets"]:
                    raise ModelUnavailable("case without outlets from the alert")
            except (ModelUnavailable, ContentBlocked) as exc:
                d.fallback(str(exc))
                case = None
        case = case or rules_investigate(alert)
        s["case"] = case
        d.rec.reason = case["summary"]
        d.step("investigate", f"Investigator: {case['recommendation']} · {len(case['outlets'])} outlets · "
               f"evidence {', '.join(case['evidence_ids'][:6])} · {', '.join(case['policy_refs'])}")
        s["next"] = "dismiss" if case["recommendation"] == "dismiss" else "open"

    async def dismiss(s: dict) -> None:
        res = await ctx.act("dismiss_alert", {"alert_id": alert["alert_id"], "reason": s["case"]["summary"][:400]})
        d.step("dismiss", f"{res.verdict}: alert dismissed")

    async def open_case(s: dict) -> None:
        case = s["case"]
        res = await ctx.act("open_case", {"alert_id": alert["alert_id"], "outlet_ids": case["outlets"][:12],
                                          "summary": case["summary"][:600]})
        d.step("open_case", f"{res.verdict}: {res.message}", ok=res.verdict != "refused")
        cid = (res.data or {}).get("case_id")
        if res.verdict != "executed" or not cid:
            s["case_id"] = None
            s["next"] = "challenge"
            return
        s["case_id"] = cid
        w = await ctx.act("place_watch", {"case_id": cid, "outlet_ids": case["outlets"][:12]})
        d.step("watch", f"{w.verdict}: {w.message}", ok=w.verdict != "refused")
        s["next"] = "challenge"

    async def challenge(s: dict) -> None:
        case = s["case"]
        ch = None
        if ctx.foundry:
            try:
                ch = await llm.run(ctx, "fraud_challenger", json.dumps(
                    {"case": case, "alert_signals": alert["signals"],
                     "task": "Argue the innocent explanation for each outlet; keep only those the evidence holds."}))
                ch["keep"] = [o for o in ch["keep"] if o in case["outlets"]]
            except (ModelUnavailable, ContentBlocked) as exc:
                d.fallback(f"challenger: {exc}")
                ch = None
        ch = ch or await rules_challenge(ctx, case, alert)
        s["challenge"] = ch
        d.rec.choice = {"recommendation": case["recommendation"], "keep": ch["keep"], "removed": ch["remove"],
                        "counter_arguments": ch["counter_arguments"]}
        d.step("challenge", f"Challenger kept {len(ch['keep'])} of {len(case['outlets'])}; removed "
               + (", ".join(f"{r['outlet']} ({r['reason']})" for r in ch["remove"]) or "none"))
        s["next"] = "suspend" if case["recommendation"] == "suspend" and ch["keep"] and s.get("case_id") else "end"

    async def suspend(s: dict) -> None:
        case, ch = s["case"], s["challenge"]
        ev = case["evidence_ids"] or [x["id"] for x in alert["signals"]]
        res = await ctx.act("request_suspension", {"case_id": s["case_id"], "outlet_ids": ch["keep"],
                                                   "evidence_ids": ev, "policy_refs": case["policy_refs"] or
                                                   ["FRD-3.2"], "reason": case["summary"][:600]})
        s["verdict"] = res.verdict
        d.step("request_suspension", f"{res.verdict}: {res.message}", ok=res.verdict != "refused", checks=res.checks)

    flow = (Flow("fraud").step("investigate", investigate).step("dismiss", dismiss, True).step("open", open_case)
            .step("challenge", challenge).step("suspend", suspend, True)
            .edge("investigate", "dismiss").edge("investigate", "open").edge("open", "challenge")
            .edge("challenge", "suspend"))
    s = await flow.run({})
    case = s["case"]
    if case["recommendation"] == "dismiss":
        d.finish(f"Fraud agent dismissed alert {alert['alert_id']}: {case['summary'][:120]}")
        return
    ch = s.get("challenge", {"keep": case["outlets"], "remove": []})
    town = alert["town"]
    if s.get("verdict") == "pending":
        removed = f"; the challenger cleared {len(ch['remove'])}" if ch["remove"] else ""
        d.finish(f"Fraud agent recommends suspending {len(ch['keep'])} outlets in {town}{removed}. "
                 "A compliance officer decides")
    elif s.get("verdict") == "shadow":
        d.finish(f"Shadow: Fraud agent would recommend suspending {len(ch['keep'])} outlets in {town}")
    else:
        d.finish(f"Fraud agent opened a case and placed {len(case['outlets'])} outlets in {town} on watch")
