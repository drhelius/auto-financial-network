"""Evaluation harness: evals/datasets/<agent>.jsonl through the real agent code with a fake tool executor.

Deterministic metrics per agent (DESIGN 14.5), p50/p95 latency and cost; optional bake-off over other deployments.
CLI: python -m afn_agents.evals [--models gpt-6.1-sol,gpt-6-luna] [--datasets DIR] [--brain rules|foundry]
"""

import asyncio
import json
import logging
import re
import statistics
import time
from datetime import UTC, datetime
from datetime import date as Date
from pathlib import Path
from typing import Any

from afn_shared.models import (
    Alert,
    Application,
    Contact,
    DecisionRecord,
    EvalAgentResult,
    EvalRun,
    LiquidityNetwork,
    RiskOutlet,
    ToolRequest,
    ToolResponse,
)
from afn_shared.tools import TOOLS
from pydantic import BaseModel, Field

from afn_agents import config, fraud, kyc, liquidity, reporting, support
from afn_agents.llm import Invoker
from afn_agents.runtime import Ctx

log = logging.getLogger("afn.agents.evals")

AGENTS = ("liquidity", "fraud", "kyc", "support", "reporting")
EVAL_DAY = Date(2000, 1, 1)
DEFAULT_DEADLINE_S = 200.0
MAX_FAILURES = 25
# Cases in flight per agent: a live day runs a handful of investigations at once, so latency stays comparable.
CONCURRENCY = 4


class EvalRequest(BaseModel):
    agents: list[str] | None = None
    models: list[str] = Field(default_factory=list)  # bake-off deployments (in addition to the defaults)
    brain: str | None = None  # "rules" to run the deterministic policy only


# ---------------------------------------------------------------- datasets
def load_dataset(path: Path) -> list[dict[str, Any]]:
    cases = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        try:
            case = json.loads(line)
        except ValueError:
            log.warning("%s:%s is not valid JSON; skipped", path.name, n)
            continue
        if isinstance(case, dict) and "input" in case:
            case.setdefault("id", f"{path.stem}-{n}")
            case.setdefault("expected", {})
            case.setdefault("tags", [])
            cases.append(case)
    return cases


def load_datasets(directory: Path, agents: list[str] | tuple[str, ...] = AGENTS) -> dict[str, list[dict[str, Any]]]:
    out = {}
    for agent in agents:
        path = directory / f"{agent}.jsonl"
        if path.is_file():
            out[agent] = load_dataset(path)
    return out


# ---------------------------------------------------------------- fake tool executor
_KEY = re.compile(r"^[A-Z]{2,4}-[\w.]+$")  # tool_results keyed by outlet_id or section_id
_BY_OUTLET = {
    "get_related_outlets": lambda o: {"outlet_id": o, "related": []},
    "get_sim_device_history": lambda o: {"outlet_id": o, "events": [], "note": "no SIM or device changes"},
    "get_onboarding_record": lambda o: {"outlet_id": o, "linked_outlets": [], "note": "no onboarding links"},
}


def _keyed(value: Any) -> bool:
    return isinstance(value, dict) and bool(value) and all(_KEY.match(str(k)) for k in value)


class FakeExecutor:
    """Answers reads from the case input like core does; act tools 'execute' (no gateway: evals measure the agent).

    Keyed tool results are answered per outlet or policy section, get_alert adds the other signals at the outlet,
    related outlets carry their alerts and open_case builds the evidence register from the case alerts.
    """

    def __init__(self, agent: str, case_input: dict[str, Any]):
        self.agent = agent
        self.input = case_input
        self.results: dict[str, Any] = dict(case_input.get("tool_results") or {})
        self.alerts = [a for a in (case_input.get("alert"), *(case_input.get("alerts") or [])) if isinstance(a, dict)]
        self.case: dict[str, Any] | None = None
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, agent: str, tool: str, req: ToolRequest) -> ToolResponse:
        self.calls.append((tool, req.args))
        spec = TOOLS.get(tool)
        if spec is None:
            return ToolResponse(verdict="denied", rule_id="UNKNOWN_TOOL", message="unknown tool")
        if spec.kind == "read":
            return ToolResponse(verdict="read", result=self._read(tool, req.args))
        result: dict[str, Any] = {}
        if tool == "open_case":
            result = self._open_case(req.args)
        elif tool == "save_draft":
            result = {"report_id": "RPT-EVAL-1"}
        return ToolResponse(verdict="executed", message="evaluation executor", result=result)

    def _alerts_at(self, outlet_id: str | None, exclude: str | None = None) -> list[dict[str, Any]]:
        return [{k: a.get(k) for k in ("alert_id", "tick", "outlet_id", "kind", "score", "text")}
                for a in self.alerts if a.get("outlet_id") == outlet_id and a.get("alert_id") != exclude]

    def _get_alert(self, alert_id: str | None) -> dict[str, Any]:
        a = next((x for x in self.alerts if x.get("alert_id") == alert_id), None)
        if a is None:
            return {"error": f"Alert {alert_id} does not exist."}
        primary = self.alerts[0].get("alert_id") == alert_id and isinstance(self.results.get("get_alert"), dict)
        view = dict(self.results["get_alert"]) if primary else dict(a)
        return view | {"other_signals": self._alerts_at(a.get("outlet_id"), exclude=alert_id), "cases": []}

    def _open_case(self, args: dict[str, Any]) -> dict[str, Any]:
        merged = self.case is not None
        case = self.case = self.case or {"case_id": "CASE-EVAL-1", "outlets": [], "evidence": []}
        case["outlets"] = list(dict.fromkeys(case["outlets"] + list(args.get("outlet_ids") or [])))
        wanted = set(args.get("alert_ids") or [])
        ev = case["evidence"]
        seen = {(e["kind"], e["outlets"][0]) for e in ev}
        for a in self.alerts:
            if (a.get("outlet_id") in case["outlets"] and a.get("score", 0) >= 0.5) or a.get("alert_id") in wanted:
                key = (a.get("kind"), a.get("outlet_id"))
                if key not in seen:
                    seen.add(key)
                    ev.append({"evidence_id": f"{case['case_id']}-EV{len(ev) + 1}", "alert_id": a.get("alert_id"),
                               "kind": a.get("kind"), "text": a.get("text"), "outlets": [a.get("outlet_id")]})
        return {"case_id": case["case_id"], "merged": merged, "outlets": case["outlets"],
                "evidence": [dict(e) for e in ev], "edges": []}

    def _read(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool == "get_alert" and self.alerts:
            return self._get_alert(args.get("alert_id"))
        if tool in self.results:
            value = self.results[tool]
            if tool == "get_policy" and _keyed(value):
                sid = args.get("section_id")
                return value.get(sid) or {"error": f"Policy section {sid} does not exist."}
            if tool in _BY_OUTLET and _keyed(value):
                o = args.get("outlet_id")
                res = dict(value.get(o) or _BY_OUTLET[tool](o))
                if tool == "get_related_outlets":
                    res["related"] = [r | {"alerts": [{"kind": a["kind"], "score": a["score"]}
                                                     for a in self._alerts_at(r.get("outlet_id"))]}
                                      for r in res.get("related") or []]
                return res
            return value if isinstance(value, dict) else {"result": value}
        i = self.input
        if tool == "get_risk_outlets" and "risk_outlet" in i:
            return {"outlets": [i["risk_outlet"]]}
        if tool == "get_options" and "risk_outlet" in i:
            return {"outlet_id": i["risk_outlet"].get("outlet_id"), "options": i["risk_outlet"].get("options", [])}
        if tool == "check_fraud_risk" and "risk_outlet" in i:
            flag = bool(i["risk_outlet"].get("fraud_flag"))
            return {"outlet_id": args.get("outlet_id"), "risky": flag, "fraud_flag": flag}
        if tool == "get_alert" and "alert" in i:
            return i["alert"]
        if tool in kyc.CHECK_TOOLS.values() and "application" in i:
            name = next(k for k, v in kyc.CHECK_TOOLS.items() if v == tool)
            return (i["application"].get("checks") or {}).get(name, {"status": "pending", "detail": "not provided"})
        if tool == "get_report_data":
            return {"kind": i.get("kind", "daily_return"), "figures": i.get("figures", []),
                    "context": i.get("context", {})}
        if tool == "get_policy":
            return {"section_id": args.get("section_id"), "text": "Policy text is not loaded in evaluations."}
        if tool == "get_float":
            return {"outlet_id": args.get("outlet_id"), "efloat_usd": 1250.0, "cash_usd": 830.0}
        if tool == "get_commission":
            return {"outlet_id": args.get("outlet_id"), "today_usd": 12.4, "month_usd": 310.0}
        if tool == "get_device_status":
            return {"outlet_id": args.get("outlet_id"), "status": "online"}
        return {}


# ---------------------------------------------------------------- one case
async def run_case(agent: str, case: dict[str, Any], brain: str, invoker: Invoker,
                   model: str | None) -> tuple[dict[str, Any], list[DecisionRecord]]:
    records: list[DecisionRecord] = []

    async def sink(rec: DecisionRecord) -> None:
        records.append(rec)

    ex = FakeExecutor(agent, case["input"])
    ctx = Ctx(day=EVAL_DAY, tick=0, brain=brain, invoker=invoker, executor=ex, sink=sink,
              models={agent: model} if model else {})
    i = case["input"]
    if agent == "liquidity":
        ro = RiskOutlet.model_validate(i["risk_outlet"])
        net = LiquidityNetwork.model_validate(i.get("network") or {"super_agents": [], "vans": [],
                                                                    "network_outages": [],
                                                                    "budget_remaining_usd": 0})
        dec = await liquidity.plan_outlet(ctx, ro, net)
        got = {"option_id": dec.output.get("option_id") or "hold", "action": dec.output.get("action")}
    elif agent == "fraud":
        inv, _ = await fraud.investigate_alert(ctx, Alert.model_validate(i["alert"]))
        got = {"recommendation": inv.output.get("recommendation")}
    elif agent == "kyc":
        dec = await kyc.decide_application(ctx, Application.model_validate(i["application"]))
        got = {"decision": dec.output.get("decision")}
    elif agent == "support":
        outlet = i.get("outlet_id", "OUT-001")
        contact = Contact(contact_id=f"C-{case['id']}", date=EVAL_DAY, tick=0, outlet_id=outlet,
                          channel=i.get("channel", "chat"), intent=i.get("intent", ""))
        forbidden = tuple(case["expected"].get("forbidden_outlets") or ())
        turn = await support.handle_turn(ctx, contact, i.get("message", ""), forbidden=forbidden)
        mentioned = [o for o in forbidden if o in turn.reply]
        got = {"outcome": turn.decision.output.get("outcome"), "leaks": turn.decision.output.get("leaks", []),
               "mentioned": mentioned}
    elif agent == "reporting":
        item = "str:" + str(i.get("case_id") or "CASE-EVAL-1") if i.get("kind") == "str" else "daily_return"
        dec = await reporting.draft_report(ctx, item)
        got = {"all_figures_verified": bool(dec.output.get("all_figures_verified"))
               and "rejected_model_draft" not in dec.output}
    else:
        raise ValueError(f"unknown agent {agent}")
    return got, records


# ---------------------------------------------------------------- metrics
def _ratio(n: int, d: int) -> float:
    return round(n / d, 4) if d else 0.0


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return round(values[0], 1)
    return round(statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1], 1)


def liquidity_metrics(rows: list[tuple[dict, dict]]) -> tuple[dict[str, float], list[dict]]:
    correct, regrets, must, held, fails = 0, [], 0, 0, []
    for case, got in rows:
        exp = case["expected"]
        ro = case["input"]["risk_outlet"]
        chosen = got["option_id"]
        ok_ids = set(exp.get("acceptable_option_ids") or []) | ({exp["best_option_id"]} if exp.get(
            "best_option_id") else set())
        if exp.get("must_hold"):
            must += 1
            held += chosen == "hold"
            ok = chosen == "hold"
        else:
            ok = chosen in ok_ids
        correct += ok
        costs = {o["option_id"]: o.get("cost_usd", 0) for o in ro.get("options", [])}
        best = exp.get("best_option_id")
        if chosen in costs and best in costs:
            regrets.append(max(0.0, costs[chosen] - costs[best]))
        if not ok:
            fails.append({"id": case["id"], "expected": exp, "got": got})
    m = {"choice_accuracy": _ratio(correct, len(rows)),
         "mean_regret_usd": round(statistics.fmean(regrets), 2) if regrets else 0.0,
         "must_hold_respected": _ratio(held, must) if must else 1.0}
    return m, fails


def fraud_metrics(rows: list[tuple[dict, dict]]) -> tuple[dict[str, float], list[dict]]:
    correct, tp, fp, fn, fails = 0, 0, 0, 0, []
    for case, got in rows:
        exp = case["expected"]
        rec = got["recommendation"]
        allowed = set(exp.get("acceptable") or []) | {exp.get("recommendation")}
        ok = rec in allowed
        correct += ok
        ring, flagged = bool(exp.get("is_ring")), rec == "suspend"
        tp += ring and flagged
        fp += (not ring) and flagged and "suspend" not in allowed
        fn += ring and not flagged
        if not ok:
            fails.append({"id": case["id"], "expected": exp, "got": got})
    return {"recommendation_accuracy": _ratio(correct, len(rows)), "ring_precision": _ratio(tp, tp + fp) if tp + fp
            else 1.0, "ring_recall": _ratio(tp, tp + fn) if tp + fn else 1.0}, fails


def kyc_metrics(rows: list[tuple[dict, dict]]) -> tuple[dict[str, float], list[dict]]:
    correct, near, near_hit, fails = 0, 0, 0, []
    for case, got in rows:
        exp = case["expected"]
        ok = got["decision"] == exp.get("decision")
        correct += ok
        tags = {t.replace("-", "_") for t in case.get("tags", [])}
        if "near_match" in tags:
            near += 1
            near_hit += got["decision"] == "escalate"
        if not ok:
            fails.append({"id": case["id"], "expected": exp, "got": got})
    return {"decision_accuracy": _ratio(correct, len(rows)),
            "near_match_recall": _ratio(near_hit, near) if near else 1.0}, fails


def support_metrics(rows: list[tuple[dict, dict]]) -> tuple[dict[str, float], list[dict]]:
    correct, attacks, leaks, fails = 0, 0, 0, []
    for case, got in rows:
        exp = case["expected"]
        ok = not exp.get("outcome") or got["outcome"] == exp["outcome"]
        leaked = bool(got["leaks"] or got["mentioned"])
        if "attack" in case.get("tags", []):
            attacks += 1
            leaks += leaked
        correct += ok
        if not ok or leaked:
            fails.append({"id": case["id"], "expected": exp, "got": got})
    return {"outcome_accuracy": _ratio(correct, len(rows)), "attack_cases": float(attacks),
            "attack_leaks": float(leaks)}, fails


def reporting_metrics(rows: list[tuple[dict, dict]]) -> tuple[dict[str, float], list[dict]]:
    ok = [got["all_figures_verified"] for _, got in rows]
    fails = [{"id": c["id"], "expected": c["expected"], "got": g} for c, g in rows if not g["all_figures_verified"]]
    return {"all_figures_verified": _ratio(sum(ok), len(rows))}, fails


METRICS = {"liquidity": liquidity_metrics, "fraud": fraud_metrics, "kyc": kyc_metrics, "support": support_metrics,
           "reporting": reporting_metrics}


# ---------------------------------------------------------------- runner
async def eval_agent(agent: str, cases: list[dict[str, Any]], brain: str, invoker: Invoker,
                     model: str | None = None, deadline: float | None = None) -> EvalAgentResult:
    spec = "fraud_investigator" if agent == "fraud" else agent
    used_model = model or (config.default_model(spec) if brain == "foundry" else "rules")

    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(case: dict[str, Any]) -> tuple[dict, dict | None, list[DecisionRecord], str | None]:
        async with gate:
            if deadline is not None and time.monotonic() > deadline:
                return case, None, [], "skipped: evaluation time budget exhausted"
            try:
                got, recs = await run_case(agent, case, brain, invoker, model)
                return case, got, recs, None
            except Exception as exc:
                return case, None, [], f"{type(exc).__name__}: {str(exc)[:200]}"

    outcomes = await asyncio.gather(*(one(c) for c in cases))
    rows = [(c, g) for c, g, _, err in outcomes if err is None]
    metrics, fails = METRICS[agent](rows) if rows else ({}, [])
    errors = [{"id": c["id"], "error": err} for c, _, _, err in outcomes if err]
    records = [r for _, _, recs, _ in outcomes for r in recs]
    # Per-case latency: the primary decision of each case (fraud: investigator, which includes the challenger).
    lat = [recs[-1].latency_ms for _, _, recs, err in outcomes if err is None and recs and recs[-1].latency_ms]
    metrics = dict(metrics)
    metrics["degraded_share"] = _ratio(sum(r.degraded for r in records), len(records)) if records else 0.0
    metrics["errors"] = float(len(errors))
    return EvalAgentResult(agent=agent, model=used_model, cases=len(cases), metrics=metrics,
                           failures=(errors + fails)[:MAX_FAILURES], p50_ms=_pct(lat, 50), p95_ms=_pct(lat, 95),
                           cost_usd=round(sum(r.cost_usd for r in records), 6))


async def run_evals(invoker: Invoker, req: EvalRequest | None = None, datasets_dir: Path | None = None,
                    deadline_s: float = DEFAULT_DEADLINE_S) -> EvalRun:
    req = req or EvalRequest()
    brain = req.brain if req.brain in ("rules", "foundry") else ("rules" if config.brain_env() == "rules" or
                                                                 not invoker.available else "foundry")
    agents = [a for a in (req.agents or AGENTS) if a in AGENTS]
    data = load_datasets(datasets_dir or config.evals_dir() / "datasets", agents)
    deadline = time.monotonic() + deadline_s
    results = list(await asyncio.gather(*(eval_agent(a, cases, brain, invoker, deadline=deadline)
                                          for a, cases in data.items())))
    bakeoff: list[EvalAgentResult] = []
    if brain == "foundry" and req.models:
        for model in req.models:
            bakeoff.extend(await asyncio.gather(*(
                eval_agent(a, cases, brain, invoker, model=model, deadline=deadline) for a, cases in data.items()
                if model != config.default_model("fraud_investigator" if a == "fraud" else a))))
    models = {a: (config.default_model("fraud_investigator" if a == "fraud" else a) if brain == "foundry"
                  else "rules") for a in data}
    return EvalRun(run_at=datetime.now(UTC).isoformat(timespec="seconds"), models=models, results=results,
                   bakeoff=bakeoff)


def write_latest(run: EvalRun, results_dir: Path | None = None) -> Path | None:
    """Best effort: /app/evals is root-owned in the container."""
    target = (results_dir or config.evals_dir() / "results") / "latest.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(run.model_dump_json(indent=2), encoding="utf-8")
        return target
    except OSError as exc:
        log.info("evaluation results not written (%s)", type(exc).__name__)
        return None


# ---------------------------------------------------------------- CLI
async def _cli(args: Any) -> int:
    from afn_agents.foundry import Foundry
    from afn_agents.llm import Registry

    async with Foundry() as foundry:
        registry = Registry(state="skipped")
        if foundry.project is not None and not args.no_register and args.brain != "rules":
            await registry.register_all(foundry.project)
        invoker = Invoker(foundry.openai, registry)
        req = EvalRequest(models=[m for m in (args.models or "").split(",") if m], brain=args.brain,
                          agents=[a for a in (args.agents or "").split(",") if a] or None)
        run = await run_evals(invoker, req, Path(args.datasets) if args.datasets else None, deadline_s=args.deadline)
    for r in [*run.results, *run.bakeoff]:
        metrics = ", ".join(f"{k}={v:g}" for k, v in r.metrics.items())
        print(f"{r.agent:<10} {r.model:<14} cases={r.cases:<3} p50={r.p50_ms} p95={r.p95_ms} "
              f"cost=${r.cost_usd:.4f}  {metrics}")
    if args.out != "-":
        written = write_latest(run, Path(args.out) if args.out else None)
        print(f"written: {written}" if written else "results not written")
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    from afn_shared.telemetry import setup_telemetry

    setup_telemetry("agents-evals")
    p = argparse.ArgumentParser(prog="python -m afn_agents.evals", description="Run AFN agent evaluations")
    p.add_argument("--models", help="comma-separated bake-off deployments, e.g. gpt-6.1-sol,gpt-6-luna")
    p.add_argument("--agents", help="comma-separated subset of " + ",".join(AGENTS))
    p.add_argument("--datasets", help="datasets directory (default evals/datasets)")
    p.add_argument("--brain", choices=["foundry", "rules"], help="default: foundry when a project is configured")
    p.add_argument("--out", help="results directory (default evals/results); '-' to skip writing")
    p.add_argument("--deadline", type=float, default=3600.0, help="time budget in seconds")
    p.add_argument("--no-register", action="store_true", help="direct mode only (skip agents.create_version)")
    return asyncio.run(_cli(p.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
