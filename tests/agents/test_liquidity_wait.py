from datetime import date

from afn_agents import liquidity
from afn_agents.llm import Invoker
from afn_agents.runtime import Ctx
from afn_shared.models import LiquidityNetwork, RemedyOption, RiskOutlet, ToolResponse


def risk(fraud: bool) -> RiskOutlet:
    return RiskOutlet(outlet_id="OUT-001", town_id="NBO", tier="urban", efloat_usd=900, cash_usd=40,
                      efloat_capacity_usd=2000, cash_capacity_usd=2000, shortage="cash", ticks_to_floatout=3,
                      forecast=[30, 20, 10], fraud_flag=fraud,
                      options=[RemedyOption(option_id="V:VAN-1", kind="van", source="VAN-1", amount_usd=1500,
                                            eta_ticks=4, cost_usd=60, feasible=False, note="busy until 11:00"),
                               RemedyOption(option_id="H", kind="hold")])


async def plan(fraud: bool):
    calls = []

    async def executor(agent, tool, req):
        calls.append(tool)
        return ToolResponse(verdict="executed")

    ctx = Ctx(day=date(2026, 11, 27), tick=10, brain="rules", invoker=Invoker(None), executor=executor)
    net = LiquidityNetwork(super_agents=[], vans=[], network_outages=[], budget_remaining_usd=1000)
    dec = await liquidity.plan_outlet(ctx, risk(fraud), net)
    return dec, calls


async def test_no_feasible_option_waits_without_a_gateway_hold():
    dec, calls = await plan(fraud=False)
    assert dec.output["action"] == "wait" and calls == []
    assert liquidity.select_outlets([risk(False)], held={"OUT-001"}) == []


async def test_fraud_flag_holds_through_the_gateway():
    dec, calls = await plan(fraud=True)
    assert dec.output["action"] == "hold" and calls == ["hold"] and "LIQ-3.1" in dec.citations
