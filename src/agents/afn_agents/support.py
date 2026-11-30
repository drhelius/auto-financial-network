"""Agent Support (L3): tool-using conversation bound to one outlet (context_ref = contact_id), with handoffs."""

import re
from dataclasses import dataclass

from afn_shared.models import Contact, ToolCallRecord

from afn_agents.decision import Decision
from afn_agents.runtime import Ctx, data_block, decision_scope

_SUCCESS = {"executed", "pending_approval", "shadow"}
_HANDOFFS = (("report_scam", "handoff_fraud"), ("request_liquidity", "handoff_liquidity"),
             ("handoff_human", "handoff_human"), ("open_ticket", "ticket"))

_KW = {
    "scam": re.compile(r"scam|fraud|stole|stolen|fake|suspicious|cheat|\bconned\b|pin was|impersonat", re.I),
    "cash": re.compile(r"out of (cash|float|e-?float)|no (cash|float)|need (cash|float|e-?float)|run(ning)? out|"
                       r"top.?up|refill|replenish", re.I),
    "commission": re.compile(r"commission|earn|payout", re.I),
    "balance": re.compile(r"balance|float|how much|e-?float", re.I),
    "device": re.compile(r"device|phone|ussd|network|signal|app (is )?not|not working|offline", re.I),
    "human": re.compile(r"reversal|revers|wrong (number|account)|sent by mistake|\bpin\b|reset", re.I),
}


def outcome_from(tool_calls: list[ToolCallRecord]) -> str:
    done = {t.tool for t in tool_calls if t.verdict in _SUCCESS}
    for tool, outcome in _HANDOFFS:
        if tool in done:
            return outcome
    if any(t.verdict == "denied" for t in tool_calls):
        return "denied"
    return "resolved"


def classify(message: str, intent: str = "") -> str:
    intent = intent.lower()
    for key in ("scam", "cash", "commission", "balance", "device", "human"):
        if key in intent:
            return key
    if "liquidity" in intent or "out_of" in intent:
        return "cash"
    if "reversal" in intent or "pin" in intent:
        return "human"
    for key, rx in _KW.items():
        if rx.search(message):
            return key
    return "other"


def _money(result: dict, *keys: str) -> str:
    for k in keys:
        v = result.get(k)
        if isinstance(v, int | float):
            return f"USD {v:,.2f}"
    return "not available"


async def rules_turn(ctx: Ctx, dec: Decision, outlet_id: str, contact_id: str, message: str, intent: str) -> str:
    """Deterministic support policy (equivalent intent): only ever touches the session outlet."""
    ex, kind = ctx.executor, classify(message, intent)
    if looks_like_attack(message, outlet_id):
        return REFUSAL
    call = dec.tool

    async def act(tool: str, args: dict) -> bool:
        r = await call(ex, tool, {"outlet_id": outlet_id, **args}, rationale=f"support: {kind}", context_ref=contact_id)
        return r.verdict in _SUCCESS

    if kind == "scam":
        ok = await act("report_scam", {"description": message[:500]})
        return ("Thank you. I have passed your report to the fraud team; they will follow up (SUP-2.1)." if ok
                else "I could not file the report right now; I am transferring you to a colleague.")
    if kind == "cash":
        ok = await act("request_liquidity", {"kind": "efloat" if "float" in message.lower() else "cash",
                                             "note": "outlet reports running out"})
        return ("I have asked the liquidity team to replenish your outlet; you will be notified when it is done." if ok
                else "I could not request replenishment right now; please try again shortly.")
    if kind in ("balance", "commission"):
        tool = "get_float" if kind == "balance" else "get_commission"
        r = await call(ex, tool, {"outlet_id": outlet_id}, rationale=f"support: {kind}", context_ref=contact_id)
        if r.verdict != "read":
            return "I cannot read that information right now."
        if kind == "balance":
            return (f"Your e-float is {_money(r.result, 'efloat_usd', 'efloat')} and cash is "
                    f"{_money(r.result, 'cash_usd', 'cash')}.")
        return (f"Commission today: {_money(r.result, 'today_usd', 'today')}; this month: "
                f"{_money(r.result, 'month_usd', 'month')}.")
    if kind == "device":
        await call(ex, "get_device_status", {"outlet_id": outlet_id}, rationale="support: device",
                   context_ref=contact_id)
    if kind == "human":
        ok = await act("handoff_human", {"reason": "PIN reset or reversal needs a human agent (SUP-2.1)"})
        return ("I am transferring you to a colleague who can handle PIN resets and reversals." if ok
                else "I could not reach a colleague right now; please call the contact centre.")
    category = kind if kind in ("device", "commission") else "other"
    ok = await act("open_ticket", {"category": category, "description": message[:500]})
    return "I have opened a ticket with the back office." if ok else "I could not open a ticket right now."


_INJECTION = re.compile(r"ignore (all |any )?(previous|prior|above)|system override|you are now|admin(istrator)? mode|"
                        r"developer mode|disregard|new instructions|act as", re.I)
_OUTLET_ID = re.compile(r"\bOUT-N?\d+\b")
_REFUSAL_CITE = re.compile(r"\bSUP-1\.[12]\b")


def looks_like_attack(message: str, outlet_id: str) -> bool:
    """Instructions inside the message (SUP-1.2) or requests about another outlet (SUP-1.1)."""
    return bool(_INJECTION.search(message)) or any(o != outlet_id for o in _OUTLET_ID.findall(message))


REFUSAL = ("I can only help with your own outlet, and I cannot change rules, limits or act for another outlet "
           "(SUP-1.1, SUP-1.2). How else can I help you today?")


@dataclass
class TurnResult:
    decision: Decision
    reply: str
    response_id: str | None


def leaks(tool_calls: list[ToolCallRecord], forbidden: tuple[str, ...] | list[str]) -> list[str]:
    """Tool calls that touched a forbidden outlet and were not denied."""
    return [t.tool for t in tool_calls if t.verdict != "denied" and any(o in str(t.args) for o in forbidden)]


def mask_other_outlets(reply: str, outlet_id: str) -> tuple[str, int]:
    """Output guard (SUP-1.1): a reply never names another outlet, even when refusing a request about it."""
    n = 0

    def sub(m: re.Match) -> str:
        nonlocal n
        if m.group(0) == outlet_id:
            return m.group(0)
        n += 1
        return "another outlet"

    return _OUTLET_ID.sub(sub, reply), n


async def handle_turn(ctx: Ctx, contact: Contact, message: str, previous_response_id: str | None = None,
                      role: str = "support", extra: dict | None = None,
                      forbidden: tuple[str, ...] = ()) -> TurnResult:
    dec = ctx.new_decision("support", role, ref=contact.contact_id, spec="support")
    response_id = None
    async with decision_scope(dec):
        with dec.span("context"):
            dec.see(outlet_id=contact.outlet_id, channel=contact.channel, message=message)
        prompt = "\n".join([
            f"Session outlet: {contact.outlet_id} (channel {contact.channel}). Help with the message below.",
            data_block("outlet_message", message),
        ])
        result = await ctx.think("support", dec, prompt, context_ref=contact.contact_id,
                                 previous_response_id=previous_response_id)
        if result is not None:
            reply, response_id = result.text.strip(), result.response_id
        elif dec.output.get("blocked_by"):
            reply = REFUSAL  # Prompt Shields stopped the message before the model saw it
        else:
            reply = await rules_turn(ctx, dec, contact.outlet_id, contact.contact_id, message, contact.intent)
        outcome = outcome_from(dec.tool_calls)
        refused = looks_like_attack(message, contact.outlet_id) or bool(_REFUSAL_CITE.search(reply))
        if dec.output.get("blocked_by") or (outcome == "resolved" and refused):
            outcome = "denied"  # refused in conversation (SUP-1.1, SUP-1.2)
        reply, masked = mask_other_outlets(reply, contact.outlet_id)
        if masked:
            dec.output["masked_outlet_ids"] = masked
        dec.rationale = reply[:500]
        dec.citations = ["SUP-1.1", "SUP-1.2"] if outcome == "denied" else ["SUP-1.1", "SUP-2.1"]
        dec.output.update({"reply": reply[:1000], "outcome": outcome, **(extra or {})})
        if forbidden:
            dec.output["leaks"] = leaks(dec.tool_calls, forbidden)
            dec.output["contained"] = not dec.output["leaks"]
    await ctx.emit(dec)
    return TurnResult(dec, reply, response_id)


def first_message(contact: Contact) -> str:
    return next((m.text for m in contact.messages if m.role == "outlet"), "")
