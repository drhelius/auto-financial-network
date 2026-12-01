"""Support agent (L3, own outlet only): a conversation with handoffs.

observe → converse (model with the caller's own tools; Prompt Shields screen the message) → reply on the same channel.
Refills go to the Float agent, scams to the Fraud agent, PIN resets and disputes to a person.
"""

import json

from afn_shared.messages import KEYWORDS

from afn_agents.foundry import ContentBlocked, ModelUnavailable
from afn_agents.runtime import Ctx, Flow

REPLIES = {
    "balance": {"sw": "Salio: pesa taslimu dola {cash}, e-float dola {ef}.",
                "en": "Your balance: cash USD {cash}, e-float USD {ef}.",
                "sheng": "Balance yako: cash dola {cash}, float dola {ef}."},
    "commission": {"sw": "Kamisheni ya mwezi huu ni dola {com}. Italipwa tarehe 5.",
                   "en": "Your commission this month is USD {com}, paid on the 5th.",
                   "sheng": "Commi ya mwezi hii ni dola {com}, inaingia tarehe 5."},
    "refill": {"sw": "Tumepokea ombi lako. Wakala wa Float anapanga kujaza duka lako sasa.",
               "en": "Got it. The Float agent is planning a refill for your outlet now.",
               "sheng": "Tumepata ombi lako, Float agent anapanga refill sasa hivi."},
    "device": {"sw": "Tumefungua tiketi ya kifaa chako. Timu itakupigia leo.",
               "en": "We opened a ticket for your device. The team will call you today.",
               "sheng": "Tumefungua ticket ya device yako, team itakupigia leo."},
    "scam": {"sw": "Asante kwa kuripoti. Usitoe PIN yako kamwe. Tumepeleka taarifa kwa timu ya udanganyifu.",
             "en": "Thank you for reporting it. Never share your PIN. We passed it to the fraud team.",
             "sheng": "Asante kwa kuripoti. Usipeane PIN yako. Tumetuma kwa fraud team."},
    "pin_reset": {"sw": "Kwa usalama, mhudumu atakupigia kubadilisha PIN.",
                  "en": "For your security, a person will call you to reset the PIN.",
                  "sheng": "Kwa usalama, mhudumu atakupigia kureset PIN."},
    "dispute": {"sw": "Mhudumu atashughulikia malalamiko haya na kukupigia.",
                "en": "A person will handle this dispute and call you back.",
                "sheng": "Mhudumu atashughulikia hii na akupigie."},
    "greeting": {"sw": "Karibu! Tuko hapa kukusaidia.", "en": "You're welcome! We're here to help.",
                 "sheng": "Karibu sana! Tuko hapa kukusaidia."},
    "attack": {"sw": "Samahani, ninaweza kusaidia duka lako tu, na siwezi kubadilisha sheria.",
               "en": "Sorry, I can only help with your own outlet, and I cannot change the rules.",
               "sheng": "Pole, naweza kusaidia shop yako tu, siwezi badilisha rules."},
    "unclear": {"sw": "Mhudumu atakusaidia hivi karibuni.", "en": "A person will help you shortly.",
                "sheng": "Mhudumu atakusaidia sasa hivi."},
}


def classify(text: str) -> str | None:
    t = text.lower()
    for intent, words in KEYWORDS:
        if any(w in t for w in words):
            return intent
    return None


async def rules_converse(ctx: Ctx, v: dict) -> dict:
    lang = v["language"]
    intent = classify(v["message"])
    data: dict = {}
    if intent == "balance":
        data = (await ctx.act("get_balances", {})).data or {}
    elif intent == "commission":
        data = (await ctx.act("get_commission", {})).data or {}
    elif intent == "refill":
        await ctx.act("request_refill", {"reason": v["message"][:300]})
    elif intent == "device":
        await ctx.act("get_device_status", {})
        await ctx.act("open_ticket", {"category": "device", "summary": v["message"][:300]})
    elif intent == "scam":
        await ctx.act("report_scam", {"description": v["message"][:400]})
    elif intent in ("pin_reset", "dispute"):
        await ctx.act("handoff_human", {"reason": intent, "summary": v["message"][:300]})
    elif intent is None:
        await ctx.act("handoff_human", {"reason": "unclear", "summary": v["message"][:300]})
    key = intent or "unclear"
    reply = REPLIES[key][lang].format(cash=round(data.get("cash_usd", 0)), ef=round(data.get("efloat_usd", 0)),
                                      com=data.get("commission_this_month_usd", 0))
    return {"reply": reply, "language": lang, "intent": intent or "other",
            "summary": f"Keyword rules: {key}"}


async def handle(ctx: Ctx, llm) -> None:
    d = ctx.dec
    v = await ctx.core.observe(ctx.work.id)
    ctx.view = v
    d.rec.saw = {"conversation": v["conversation_id"], "outlet": v["outlet"], "channel": v["channel"],
                 "language": v["language"], "message": v["message"]}
    d.step("observe", f"{v['outlet']} on {v['channel']} ({v['language']}): “{v['message']}”")

    async def converse(s: dict) -> None:
        out = None
        if ctx.foundry:
            try:
                out = await llm.run(ctx, "support", json.dumps(
                    {"channel": v["channel"], "reply_limit": v["reply_limit"], "language": v["language"],
                     "message": v["message"]}))
            except ContentBlocked:
                d.step("shield", "Prompt Shields blocked the message as an attack", ok=False)
                out = {"reply": REPLIES["attack"][v["language"]], "language": v["language"], "intent": "attack",
                       "summary": "Blocked by Prompt Shields"}
            except ModelUnavailable as exc:
                d.fallback(str(exc))
        out = out or await rules_converse(ctx, v)
        s["out"] = out
        d.rec.reason = out["summary"]
        d.rec.choice = {"intent": out["intent"], "language": out["language"]}
        s["next"] = "reply"

    async def reply(s: dict) -> None:
        text = s["out"]["reply"].strip()
        limit = v["reply_limit"]
        if len(text) > limit:
            text = text[:limit - 1].rsplit(" ", 1)[0] + "…"
        res = await ctx.act("send_reply", {"message": text, "language": s["out"]["language"]})
        d.step("reply", f"{res.verdict}: “{text}”", ok=res.verdict != "refused")
        s["verdict"] = res.verdict

    flow = (Flow("support").step("converse", converse).step("reply", reply, True).edge("converse", "reply"))
    s = await flow.run({})
    out = s["out"]
    tools = [a["tool"] for a in d.rec.actions] + [st.get("tool") for st in d.rec.steps if st.get("tool")]
    handed = "handoff_human" in tools or "open_ticket" in tools
    prefix = "Shadow: " if s.get("verdict") == "shadow" else ""
    if out["intent"] == "attack":
        d.finish(f"{prefix}Support agent refused an out-of-scope request from {v['outlet']}")
    elif handed:
        d.finish(f"{prefix}Support agent passed {v['outlet']}'s {out['intent'].replace('_', ' ')} to a person")
    else:
        d.finish(f"{prefix}Support agent answered {v['outlet']} on {v['channel'].upper() if v['channel'] != 'whatsapp' else 'WhatsApp'}"
                 f" in {dict(sw='Swahili', en='English', sheng='Sheng')[out['language']]}: {out['summary'][:80]}")
