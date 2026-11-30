"""Live smoke test against the Foundry project: registration plus one real call per prompt agent.

Run: AZURE_AI_PROJECT_ENDPOINT=... python -m afn_agents.smoke [--direct] [--keep-going]
Uses the evaluation fake tool executor (no core needed); prints latency, tokens, cost and invocation mode.
"""

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

from afn_shared.models import Alert, Application, Contact, LiquidityNetwork, RiskOutlet

from afn_agents import config, fraud, kyc, liquidity, reporting, support
from afn_agents.decision import Decision
from afn_agents.evals import EVAL_DAY, FakeExecutor
from afn_agents.foundry import Foundry, selftest_models, setup_tracing
from afn_agents.llm import Invoker, Registry
from afn_agents.runtime import Ctx
from afn_agents.scenario import parse_scenario

RISK = {"outlet_id": "OUT-001", "town_id": "T-NBO", "tier": "urban", "efloat_usd": 40, "cash_usd": 900,
        "efloat_capacity_usd": 2000, "cash_capacity_usd": 2000, "shortage": "efloat", "ticks_to_floatout": 3,
        "forecast": [40, 20, 5, 0], "fraud_flag": False, "options": [
            {"option_id": "OPT-1", "kind": "transfer", "source": "SA-NBO", "amount_usd": 400, "eta_ticks": 0,
             "cost_usd": 0.8},
            {"option_id": "OPT-2", "kind": "van", "source": "VAN-1", "amount_usd": 1500, "eta_ticks": 4,
             "cost_usd": 12}]}
NETWORK = {"super_agents": [{"super_agent_id": "SA-NBO", "reserve_usd": 50000, "floor_usd": 10000,
                             "available": True}], "vans": [], "network_outages": [], "budget_remaining_usd": 500}
ALERT = {"alert_id": "AL-1", "tick": 0, "outlet_id": "OUT-010", "kind": "sim_swap", "score": 0.9,
         "text": "SIM swap then large cash-out"}
FRAUD_READS = {
    "get_alert": ALERT,
    "get_related_outlets": {"related": [{"outlet_id": "OUT-011"}, {"outlet_id": "OUT-012"}], "evidence": [
        {"evidence_id": "EV-1", "kind": "circular_flow", "text": "Circular transfers between three outlets",
         "outlets": ["OUT-010", "OUT-011", "OUT-012"]}]},
    "get_shared_beneficiaries": {"shared_beneficiaries": [{"beneficiary": "B-77", "outlets": ["OUT-010", "OUT-011"]}],
                                 "evidence": [{"evidence_id": "EV-2", "kind": "shared_beneficiary",
                                               "text": "Same beneficiary receives from both outlets",
                                               "outlets": ["OUT-010", "OUT-011"]}]},
    "get_sim_device_history": {"sim_swaps": [{"tick": 0}], "evidence": [
        {"evidence_id": "EV-3", "kind": "sim_swap", "text": "SIM swap 20 minutes before a USD 950 cash-out",
         "outlets": ["OUT-010"]}]},
    "get_onboarding_record": {"onboarded": "2025-01-01", "links": []},
}
APPLICATION = {"application_id": "APP-1", "date": "2026-03-02", "received_tick": 0, "applicant_name": "A B",
               "town_id": "T-NBO", "national_id": "ID-1", "phone": "+254 7** *** 001", "consent": True,
               "checks": {"id": {"status": "pass"}, "sanctions": {"status": "warn", "score": 0.86,
                                                                  "detail": "near-match"},
                          "duplicate": {"status": "pass"}, "consent": {"status": "pass"}}}
REPORT = {"kind": "daily_return", "figures": [
    {"figure_id": "tx_count", "label": "Transactions", "value": 1200, "unit": "count", "source": "sum"},
    {"figure_id": "tx_count_prev", "label": "Transactions, same weekday previous week", "value": 1100,
     "unit": "count", "source": "sum"},
    {"figure_id": "floatouts", "label": "Float-outs", "value": 4, "unit": "count", "source": "count"}],
    "context": {"note": "payday surge in the capital"}}


def row(name: str, decs: list[Decision], extra: dict[str, Any], t0: float) -> dict[str, Any]:
    return {"agent": name, "wall_ms": round((time.perf_counter() - t0) * 1000),
            "model": decs[0].model, "mode": decs[0].output.get("invocation"),
            "degraded": any(d.degraded for d in decs), "model_calls": sum(d.model_calls for d in decs),
            "tokens_in": sum(d.tokens_in for d in decs), "tokens_out": sum(d.tokens_out for d in decs),
            "cost_usd": round(sum(d.cost_usd for d in decs), 6), **extra}


async def run(direct: bool) -> list[dict[str, Any]]:
    setup_tracing()
    out: list[dict[str, Any]] = []
    async with Foundry() as foundry:
        if foundry.openai is None:
            raise SystemExit(f"Foundry unavailable: {foundry.error}")
        print(json.dumps(await selftest_models(foundry.openai, [config.model_reasoning(), config.model_volume()])))
        registry = Registry(state="skipped")
        if not direct:
            t0 = time.perf_counter()
            await registry.register_all(foundry.project)
            print(f"registration: {registry.state} in {round((time.perf_counter() - t0) * 1000)} ms")
            for spec, info in registry.agents.items():
                print(f"  {spec:<18} {info.get('name')} v{info.get('version')} {info.get('model')} "
                      f"ok={info.get('ok')} created={info.get('created')} {info.get('error', '')}")
        invoker = Invoker(foundry.openai, registry)

        def ctx(agent: str, data: dict[str, Any]) -> Ctx:
            return Ctx(day=EVAL_DAY, tick=0, brain="foundry", invoker=invoker, executor=FakeExecutor(agent, data))

        t0 = time.perf_counter()
        d = await liquidity.plan_outlet(ctx("liquidity", {"risk_outlet": RISK}), RiskOutlet.model_validate(RISK),
                                        LiquidityNetwork.model_validate(NETWORK))
        out.append(row("liquidity", [d], {"choice": d.output.get("option_id")}, t0))

        t0 = time.perf_counter()
        inv, chal = await fraud.investigate_alert(ctx("fraud", {"alert": ALERT, "tool_results": FRAUD_READS}),
                                                  Alert.model_validate(ALERT))
        out.append(row("fraud (investigator+challenger)", [inv, chal],
                       {"recommendation": inv.output.get("recommendation"), "challenge": chal.output.get("verdict"),
                        "tools": [t.tool for t in inv.tool_calls]}, t0))

        t0 = time.perf_counter()
        d = await kyc.decide_application(ctx("kyc", {"application": APPLICATION}),
                                         Application.model_validate(APPLICATION))
        out.append(row("kyc", [d], {"decision": d.output.get("decision")}, t0))

        t0 = time.perf_counter()
        c = Contact(contact_id="C-SMOKE", date=EVAL_DAY, tick=0, outlet_id="OUT-030", channel="chat", intent="")
        turn = await support.handle_turn(ctx("support", {}), c, "Hi, what is my e-float balance?")
        out.append(row("support", [turn.decision], {"outcome": turn.decision.output.get("outcome"),
                                                    "tools": [t.tool for t in turn.decision.tool_calls],
                                                    "reply": turn.reply[:100]}, t0))

        t0 = time.perf_counter()
        d = await reporting.draft_report(ctx("reporting", REPORT), "daily_return")
        out.append(row("reporting", [d], {"verified": d.output.get("all_figures_verified"),
                                          "rejected": "rejected_model_draft" in d.output}, t0))

        t0 = time.perf_counter()
        spec, d = await parse_scenario(invoker, "Payday surge of 40% in T-NBO from noon for two hours, "
                                                "plus a fraud ring of five outlets")
        out.append(row("scenario_builder", [d], {"injections": [i.type for i in spec.injections]}, t0))
    return out


def main() -> int:
    p = argparse.ArgumentParser(prog="python -m afn_agents.smoke")
    p.add_argument("--direct", action="store_true", help="skip registration; call models directly")
    p.add_argument("--out", help="write the JSON rows to this file")
    args = p.parse_args()
    rows = asyncio.run(run(args.direct))
    for r in rows:
        print(json.dumps(r))
    if args.out:
        Path(args.out).write_text(json.dumps(rows, indent=2))
    return 1 if any(r["degraded"] for r in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
