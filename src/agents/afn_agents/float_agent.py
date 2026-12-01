"""Float agent (L3): a fixed workflow, because money moves.

observe → choose (model, or rules) → fraud check → act through the gateway → notify the owner.
A refused option the agent can recover from sends it back to choose, once, without that option.
"""

import json

from afn_agents.foundry import ContentBlocked, ModelUnavailable
from afn_agents.runtime import Ctx, Flow

RECOVERABLE = {"NETWORK_OUTAGE", "RESERVE_FLOOR", "VAN_UNAVAILABLE", "OPTION_MISMATCH"}
SMS = {
    "sw": "AFN: Tumetuma {what} kwa duka lako. Itafika baada ya dakika {eta}. Asante.",
    "sheng": "AFN: Tumetuma {what} kwa shop yako, itafika baada ya dakika {eta}. Asante boss.",
    "en": "AFN: We have sent {what} to your outlet. It arrives in about {eta} minutes. Thank you.",
}


def rules_choice(view: dict, exclude: set[str]) -> dict:
    opts = [o for o in view["options"] if o["feasible"] and o["kind"] != "wait" and o["id"] not in exclude]
    wait = next(o for o in view["options"] if o["kind"] == "wait")
    if view.get("eta_floatout_min") is None or not opts:
        return {"option_id": wait["id"], "reason": "No float-out is forecast within four hours, or nothing feasible "
                "can help: wait and plan again." if opts else "No feasible option right now: wait and plan again.",
                "owner_message": ""}
    landing = [o for o in opts if o["lands_before"]]
    if landing:
        pick = min(landing, key=lambda o: o["cost_usd"])
        return {"option_id": pick["id"], "reason": "Cheapest option that lands before the forecast float-out.",
                "owner_message": ""}
    pick = min(opts, key=lambda o: o["eta_min"])
    if pick["eta_min"] - view["eta_floatout_min"] <= 45:
        return {"option_id": pick["id"], "reason": "Nothing lands in time; the fastest option is less than 45 "
                "minutes late, so it shortens the gap.", "owner_message": ""}
    return {"option_id": wait["id"], "reason": "Nothing can arrive in time to help: wait and plan again.",
            "owner_message": ""}


def describe(o: dict) -> str:
    if o["kind"] == "transfer":
        return f"USD {o['amount_usd']:,.0f} e-float from {o['source']}"
    if o["kind"] == "van":
        return f"{o['van']} from {o['from']} with USD {o['amount_usd']:,.0f} cash"
    return "wait"


async def handle(ctx: Ctx, llm) -> None:
    v = await ctx.core.observe(ctx.work.id)
    ctx.view = v
    d = ctx.dec
    d.rec.saw = {k: v.get(k) for k in ("outlet", "town", "type", "side", "cash", "efloat", "capital",
                                       "eta_floatout_min", "context", "trigger", "reason", "clock")}
    d.rec.options = v["options"]
    out_in = v.get("eta_floatout_min")
    d.step("observe", f"{v['outlet']} in {v['town']}: cash USD {v['cash']:,.0f}, e-float USD {v['efloat']:,.0f}; "
           + (f"runs out of {'cash' if v['side'] == 'cash' else 'e-float'} in about {out_in} min" if out_in
              else "no float-out forecast"))
    by_id = {o["id"]: o for o in v["options"]}

    async def choose(s: dict) -> None:
        exclude = set(s.get("exclude", []))
        choice = None
        if ctx.foundry and out_in is not None:
            try:
                view = dict(v, options=[o for o in v["options"] if o["id"] not in exclude])
                choice = await llm.run(ctx, "float", json.dumps(view))
                if choice["option_id"] not in by_id or choice["option_id"] in exclude:
                    raise ModelUnavailable(f"unknown option {choice['option_id']}")
            except (ModelUnavailable, ContentBlocked) as exc:
                d.fallback(str(exc))
                choice = None
        if choice is None:
            choice = rules_choice(v, exclude)
        opt = by_id[choice["option_id"]]
        d.rec.choice = {"option_id": opt["id"], "kind": opt["kind"], "what": describe(opt)}
        d.rec.reason = choice["reason"]
        s["choice"] = choice
        d.step("choose", f"{'Model' if d.rec.brain == 'foundry' else 'Rules'} chose: {describe(opt)}. "
               f"{choice['reason']}")
        s["next"] = "wait" if opt["kind"] == "wait" else "fraud_check"

    async def fraud_check(s: dict) -> None:
        res = await ctx.act("check_fraud_risk", {"outlet_id": v["outlet"]})
        risky = bool(res.data and (res.data.get("on_watch") or res.data.get("in_case") or res.data.get("suspended")))
        d.step("fraud_check", "Fraud hold: no refill" if risky else "No fraud hold", ok=not risky)
        s["next"] = "hold" if risky else "act"

    async def act(s: dict) -> None:
        opt = by_id[s["choice"]["option_id"]]
        if opt["kind"] == "transfer":
            res = await ctx.act("transfer_efloat", {"outlet_id": v["outlet"], "source_id": opt["source"],
                                                    "amount_usd": opt["amount_usd"], "option_id": opt["id"]})
        else:
            res = await ctx.act("dispatch_van", {"outlet_id": v["outlet"], "van_id": opt["van"],
                                                 "amount_usd": opt["amount_usd"], "option_id": opt["id"]})
        s["verdict"], s["rule"] = res.verdict, res.rule
        d.step("gateway", f"{res.verdict}: {res.message}", ok=res.verdict in ("executed", "pending", "shadow"),
               checks=res.checks)
        if res.verdict == "refused" and res.rule in RECOVERABLE and len(s.get("exclude", [])) < 1:
            s.setdefault("exclude", []).append(opt["id"])
            s["next"] = "choose"
        elif res.verdict == "executed":
            s["next"] = "notify"
        else:
            s["next"] = "end"

    async def notify(s: dict) -> None:
        opt = by_id[s["choice"]["option_id"]]
        lang = v.get("language", "sw")
        text = (s["choice"].get("owner_message") or "").strip()
        if not text or len(text) > 320:
            what = {"sw": "float ya dola", "sheng": "float ya dola", "en": "e-float worth USD"}[lang] \
                if opt["kind"] == "transfer" else {"sw": "pesa taslimu", "sheng": "cash", "en": "cash"}[lang]
            text = SMS[lang].format(what=f"{what} {opt['amount_usd']:,.0f}" if opt["kind"] == "transfer" else what,
                                    eta=opt["eta_min"])
        await ctx.act("notify_owner", {"outlet_id": v["outlet"], "message": text[:320],
                                       "language": lang if lang in ("sw", "en", "sheng") else "sw"})
        d.step("notify", f"SMS to the owner: “{text}”")
        s["next"] = "end"

    async def wait(s: dict) -> None:
        d.step("wait", "No action now; the forecast checks again in 15 minutes.")

    async def hold(s: dict) -> None:
        d.step("hold", "Refill held because of a fraud hold (LIQ-3.1).")

    flow = (Flow("float").step("choose", choose).step("fraud_check", fraud_check).step("act", act)
            .step("notify", notify).step("wait", wait, True).step("hold", hold, True)
            .edge("choose", "fraud_check").edge("choose", "wait").edge("fraud_check", "act")
            .edge("fraud_check", "hold").edge("act", "notify").edge("act", "choose"))
    s = await flow.run({})
    opt = by_id[s["choice"]["option_id"]]
    o = v["outlet"]
    if opt["kind"] == "wait":
        head = f"Float agent checked {o} ({v['town']}): " + ("no refill needed yet" if out_in is None else
                                                            "no feasible refill right now, will check again")
    elif "hold" in s.get("trail", []):
        head = f"Float agent held a refill for {o}: the outlet is under fraud watch"
    elif s.get("verdict") == "executed":
        head = (f"Float agent sent USD {opt['amount_usd']:,.0f} e-float to {o} ({v['town']}), "
                f"landing in {opt['eta_min']} min" if opt["kind"] == "transfer" else
                f"Float agent sent {opt['van']} with USD {opt['amount_usd']:,.0f} cash to {o} ({v['town']})")
        if out_in:
            head += f", {out_in} min before it would run out"
    elif s.get("verdict") == "pending":
        head = f"Float agent asked a person to approve {describe(opt)} for {o}"
    elif s.get("verdict") == "shadow":
        head = f"Shadow: Float agent would send {describe(opt)} to {o}"
    else:
        head = f"Float agent's request for {o} was refused ({s.get('rule')})"
    d.finish(head)
