"""Float Forecast & Rebalance agent (L3): Agent Framework workflow per at-risk outlet.

choose (model or rules over deterministic options) -> fraud-risk check (hold and replan if risky) -> act through the
gateway -> verify the verdict (one deterministic replan on a recoverable denial).
"""

from dataclasses import dataclass, field
from typing import Any

from afn_shared.models import LiquidityNetwork, RemedyOption, RiskOutlet, ToolResponse

from afn_agents.decision import Decision
from afn_agents.runtime import Ctx, data_block, decision_scope, dump
from afn_agents.workflow import FlowState, run_flow

REPLANNABLE = {"RESERVE_FLOOR", "SOURCE_UNAVAILABLE", "NETWORK_OUTAGE", "VAN_UNAVAILABLE", "LIMIT_TRANSFER_MAX"}
HOLD_RULES = {"FRAUD_HOLD", "OUTLET_SUSPENDED", "LIMIT_DAILY_BUDGET"}
MAX_OUTLETS_PER_CYCLE = 5


def is_risky(result: dict[str, Any]) -> bool:
    """Interpret check_fraud_risk results defensively (the result shape is owned by core)."""
    for key in ("risky", "fraud_flag", "on_watch", "watch", "open_case", "in_case", "hold"):
        if result.get(key):
            return True
    if str(result.get("status", "")).lower() in {"watch", "suspended"}:
        return True
    if str(result.get("risk", result.get("level", ""))).lower() in {"high", "medium"}:
        return True
    score = result.get("score", result.get("risk_score"))
    return isinstance(score, int | float) and score >= 0.5


def rules_choice(ro: RiskOutlet, exclude: set[str] | None = None) -> RemedyOption | None:
    """Cheapest feasible option that lands before the forecast float-out (any feasible one otherwise); None = hold."""
    if ro.fraud_flag:
        return None
    exclude = exclude or set()
    feasible = [o for o in ro.options if o.feasible and o.kind != "hold" and o.option_id not in exclude]
    if ro.ticks_to_floatout is not None:
        in_time = [o for o in feasible if o.eta_ticks <= ro.ticks_to_floatout]
        feasible = in_time or feasible
    return min(feasible, key=lambda o: (o.cost_usd, o.eta_ticks)) if feasible else None


@dataclass
class LiqState(FlowState):
    ctx: Ctx | None = None
    dec: Decision | None = None
    ro: RiskOutlet | None = None
    network: LiquidityNetwork | None = None
    choice: RemedyOption | None = None  # None = hold (fraud, LIQ-3.1) or wait (re-planned later)
    hold_reason: str = ""
    fraud_hold: bool = False
    tried: set[str] = field(default_factory=set)
    last: ToolResponse | None = None
    replanned: bool = False


def _hold(state: LiqState, reason: str, fraud: bool = False) -> None:
    """No refill now. A fraud hold (LIQ-3.1) goes through the gateway and blocks refills for the rest of the day;
    anything else is a wait: no gateway call, and the outlet is planned again once a remedy is feasible."""
    state.choice = None
    state.hold_reason = reason
    state.fraud_hold = fraud


NO_OPTION = "Wait: no feasible remedy right now (vans busy, budget or outage); re-plan when one frees up (LIQ-1.1)."
FRAUD = "Hold: outlet is on watch or in a fraud case (LIQ-3.1)."


async def _choose(s: LiqState) -> None:
    ctx, dec, ro = s.ctx, s.dec, s.ro
    with dec.span("context"):
        dec.see(risk_outlet=ro, network=s.network)
        dec.options = [o.model_dump(mode="json") for o in ro.options]
    if not actionable(ro):
        _hold(s, "fraud flag" if ro.fraud_flag else "no feasible option", fraud=ro.fraud_flag)
        dec.rationale = FRAUD if ro.fraud_flag else NO_OPTION
        dec.citations = ["LIQ-3.1"] if ro.fraud_flag else ["LIQ-1.1"]
        return
    prompt = "\n".join([
        "Choose one remedy for this outlet. Reply with option_id (or 'hold'), rationale and policy citations.",
        data_block("risk_outlet", dump(ro)),
        data_block("network", dump(s.network)),
    ])
    result = await ctx.think("liquidity", dec, prompt, tool_choice="none")
    if result is not None:
        data = result.data or {}
        chosen = next((o for o in ro.options if o.option_id == data.get("option_id")), None)
        dec.rationale = data.get("rationale", "")
        dec.citations = list(data.get("citations", []))
        if chosen is None or chosen.kind == "hold":
            _hold(s, "model chose hold", fraud=ro.fraud_flag)
        else:
            s.choice = chosen
        dec.output["model_choice"] = data.get("option_id")
        return
    chosen = rules_choice(ro)
    if chosen is None:
        _hold(s, "fraud flag" if ro.fraud_flag else "no feasible option", fraud=ro.fraud_flag)
        dec.rationale = FRAUD if ro.fraud_flag else NO_OPTION
    else:
        s.choice = chosen
        dec.rationale = f"Cheapest feasible option ({chosen.kind}) arriving before the forecast float-out (LIQ-1.1)."
    dec.citations = ["LIQ-3.1"] if ro.fraud_flag else ["LIQ-1.1"]


async def _risk_check(s: LiqState) -> None:
    if s.choice is None:
        return
    resp = await s.dec.tool(s.ctx.executor, "check_fraud_risk", {"outlet_id": s.ro.outlet_id},
                            rationale="Fraud-risk check before refill (LIQ-3.1)")
    risky = resp.verdict == "read" and is_risky(resp.result)
    s.dec.output["fraud_check"] = "risky" if risky else ("clear" if resp.verdict == "read" else resp.verdict)
    if risky:
        _hold(s, "fraud risk at check", fraud=True)
        s.dec.rationale += " Fraud-risk check flagged the outlet: hold and replan (LIQ-3.1)."
        if "LIQ-3.1" not in s.dec.citations:
            s.dec.citations.append("LIQ-3.1")


async def _execute(s: LiqState) -> ToolResponse | None:
    ex, dec, ro = s.ctx.executor, s.dec, s.ro
    o = s.choice
    if o is None:
        if not s.fraud_hold:
            return None
        return await dec.tool(ex, "hold", {"outlet_id": ro.outlet_id, "reason": s.hold_reason or "hold"},
                              rationale=dec.rationale)
    s.tried.add(o.option_id)
    if o.kind == "transfer":
        return await dec.tool(ex, "transfer_float", {"outlet_id": ro.outlet_id, "amount_usd": round(o.amount_usd, 2),
                                                     "source_super_agent_id": o.source or ""}, rationale=dec.rationale)
    return await dec.tool(ex, "dispatch_van", {"outlet_id": ro.outlet_id, "van_id": o.source or "",
                                               "cash_usd": round(o.amount_usd, 2)}, rationale=dec.rationale)


async def _act(s: LiqState) -> None:
    s.last = await _execute(s)


async def _verify(s: LiqState) -> None:
    resp = s.last
    if resp is not None and resp.verdict == "denied" and s.choice is not None and not s.replanned:
        s.replanned = True
        s.dec.output["first_denial"] = resp.rule_id
        if resp.rule_id in HOLD_RULES:
            _hold(s, f"gateway {resp.rule_id}", fraud=resp.rule_id == "FRAUD_HOLD")
        elif resp.rule_id in REPLANNABLE:
            nxt = rules_choice(s.ro, exclude=s.tried)
            if nxt is None:
                _hold(s, f"no alternative after {resp.rule_id}")
            else:
                s.choice = nxt
        else:
            return
        s.dec.rationale += f" Replanned after denial {resp.rule_id}."
        s.last = await _execute(s)
    s.dec.output.update({
        "action": ("hold" if s.fraud_hold else "wait") if s.choice is None else s.choice.kind,
        "option_id": None if s.choice is None else s.choice.option_id,
        "hold_reason": s.hold_reason if s.choice is None else None,
        "verdict": s.last.verdict if s.last else None,
        "rule_id": s.last.rule_id if s.last else None,
    })


async def plan_outlet(ctx: Ctx, ro: RiskOutlet, network: LiquidityNetwork) -> Decision:
    dec = ctx.new_decision("liquidity", "planner", ref=ro.outlet_id, spec="liquidity")
    async with decision_scope(dec):
        state = LiqState(ctx=ctx, dec=dec, ro=ro, network=network)
        await run_flow("liquidity", [("choose", _choose), ("risk_check", _risk_check), ("act", _act),
                                     ("verify", _verify)], state)
    await ctx.emit(dec)
    return dec


def actionable(ro: RiskOutlet) -> bool:
    return any(o.feasible and o.kind != "hold" for o in ro.options)


def select_outlets(risk: list[RiskOutlet], limit: int = MAX_OUTLETS_PER_CYCLE,
                   held: set[str] | None = None) -> list[RiskOutlet]:
    """Outlets heading for a float-out, actionable ones first; an outlet already held or waiting is skipped while it
    still has no feasible remedy."""
    held = held or set()
    due = [r for r in risk if r.ticks_to_floatout is not None and (actionable(r) or r.outlet_id not in held)]
    return sorted(due, key=lambda r: (not actionable(r), r.ticks_to_floatout, r.outlet_id))[:limit]
