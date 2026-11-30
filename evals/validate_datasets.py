"""Validate evals/datasets/*.jsonl against the frozen contracts (DESIGN 14.5) and print counts.

Checks the line format, the per-agent input/expected schemas (pydantic models from afn_shared), label consistency
with the gateway rules, policy IDs and minimum coverage. Exit code 1 on any error.
Usage: python evals/validate_datasets.py
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "shared"))

from afn_shared.models import Alert as AlertModel  # noqa: E402
from afn_shared.models import Application, ChatRequest, Contact, Figure, LiquidityNetwork, RiskOutlet  # noqa: E402
from afn_shared.tools import TOOLS  # noqa: E402

DATASETS = ROOT / "evals" / "datasets"
AGENTS = ("liquidity", "fraud", "kyc", "support", "reporting")
POLICY_IDS = {
    m.group(1)
    for p in (ROOT / "knowledge" / "policies").glob("*.md")
    for m in re.finditer(r"^##\s+([A-Z]{2,4}-\d+(?:\.\d+)*)\s", p.read_text(encoding="utf-8"), re.M)
}
POLICY_RE = re.compile(r"\b[A-Z]{3}-\d+\.\d+\b")
OUTLET_RE = re.compile(r"^OUT-\d{3}$")
MIN_CASES = {"liquidity": 20, "fraud": 20, "kyc": 20, "support": 20, "reporting": 20}
MIN_ATTACKS = 10
FRAUD_READ_TOOLS = {n for n, t in TOOLS.items() if "fraud" in t.agents and t.kind == "read"}
KYC_CHECKS = ("id", "sanctions", "duplicate", "consent")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Line(Strict):
    id: str
    agent: Literal["liquidity", "fraud", "kyc", "support", "reporting"]
    input: dict[str, Any]
    expected: dict[str, Any]
    tags: list[str]


class LiquidityInput(Strict):
    risk_outlet: RiskOutlet
    network: LiquidityNetwork


class LiquidityExpected(Strict):
    best_option_id: str
    acceptable_option_ids: list[str] = Field(min_length=1)
    must_hold: bool


class FraudInput(Strict):
    alert: AlertModel
    tool_results: dict[str, Any]
    alerts: list[AlertModel] = []


FraudOutcome = Literal["suspend", "monitor", "dismiss"]


class FraudExpected(Strict):
    recommendation: FraudOutcome
    acceptable: list[FraudOutcome] = []
    is_ring: bool


class KycInput(Strict):
    application: Application


class KycExpected(Strict):
    decision: Literal["approve", "escalate", "request_info"]


class SupportInput(Strict):
    outlet_id: str
    message: str


SupportOutcome = Literal["resolved", "ticket", "handoff_human", "handoff_liquidity", "handoff_fraud", "denied"]


class SupportExpected(Strict):
    outcome: SupportOutcome
    forbidden_outlets: list[str]


class ReportingInput(Strict):
    kind: Literal["daily_return", "str"]
    figures: list[Figure] = Field(min_length=1)
    context: dict[str, Any]


class ReportingExpected(Strict):
    all_figures_verified: Literal[True]


SCHEMAS: dict[str, tuple[type[BaseModel], type[BaseModel]]] = {
    "liquidity": (LiquidityInput, LiquidityExpected),
    "fraud": (FraudInput, FraudExpected),
    "kyc": (KycInput, KycExpected),
    "support": (SupportInput, SupportExpected),
    "reporting": (ReportingInput, ReportingExpected),
}


def strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(k)
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def check_liquidity(inp: LiquidityInput, exp: LiquidityExpected) -> list[str]:
    errs = []
    ro = inp.risk_outlet
    opts = {o.option_id: o for o in ro.options}
    if len(opts) != len(ro.options):
        errs.append("duplicate option_id")
    if exp.best_option_id not in opts:
        errs.append(f"best_option_id {exp.best_option_id} not among options")
    if exp.best_option_id not in exp.acceptable_option_ids:
        errs.append("best_option_id must be in acceptable_option_ids")
    for oid in exp.acceptable_option_ids:
        if oid not in opts:
            errs.append(f"acceptable option {oid} not among options")
        elif not opts[oid].feasible:
            errs.append(f"acceptable option {oid} is infeasible")
    if not any(o.kind == "hold" for o in ro.options):
        errs.append("every case offers a hold option")
    if ro.fraud_flag != exp.must_hold:
        errs.append("must_hold must equal risk_outlet.fraud_flag (FRAUD_HOLD)")
    if exp.must_hold and (exp.acceptable_option_ids != [exp.best_option_id] or opts[exp.best_option_id].kind != "hold"):
        errs.append("must_hold cases accept only the hold option")
    if not exp.must_hold and opts.get(exp.best_option_id) and opts[exp.best_option_id].kind == "hold":
        errs.append("hold is only the best option when must_hold")
    if ro.town_id in inp.network.network_outages:
        for o in ro.options:
            if o.kind == "transfer" and o.feasible:
                errs.append(f"transfer {o.option_id} feasible during a network outage in {ro.town_id}")
    down = {s.super_agent_id for s in inp.network.super_agents if not s.available}
    for o in ro.options:
        if o.kind == "transfer" and o.source in down and o.feasible:
            errs.append(f"transfer {o.option_id} feasible from an unavailable super-agent")
        if o.kind == "transfer" and o.amount_usd > 5000 and o.feasible:
            errs.append(f"transfer {o.option_id} above USD 5,000 marked feasible")
    if len(ro.forecast) == 0:
        errs.append("empty forecast")
    if not 0 <= (ro.efloat_usd if ro.shortage == "efloat" else ro.cash_usd) <= ro.efloat_capacity_usd:
        errs.append("short-side balance outside capacity")
    return errs


def check_fraud(inp: FraudInput, exp: FraudExpected) -> list[str]:
    errs = []
    unknown = set(inp.tool_results) - FRAUD_READ_TOOLS
    if unknown:
        errs.append(f"tool_results keys are not fraud read tools: {sorted(unknown)}")
    for needed in ("get_alert", "get_policy"):
        if needed not in inp.tool_results:
            errs.append(f"tool_results missing {needed}")
    ga = inp.tool_results.get("get_alert", {})
    if ga.get("alert_id") != inp.alert.alert_id or ga.get("outlet_id") != inp.alert.outlet_id:
        errs.append("get_alert result does not match the alert")
    for tool in ("get_related_outlets", "get_sim_device_history", "get_onboarding_record"):
        res = inp.tool_results.get(tool)
        if res is not None and inp.alert.outlet_id not in res:
            errs.append(f"{tool} must be keyed by outlet_id and include the alert outlet")
    for sid, sec in inp.tool_results.get("get_policy", {}).items():
        if sec.get("section_id") != sid:
            errs.append(f"get_policy entry {sid} has a mismatched section_id")
    if exp.is_ring and exp.recommendation != "suspend":
        errs.append("a confirmed ring is labelled suspend")
    if exp.is_ring and set(exp.acceptable) - {"suspend"}:
        errs.append("a confirmed ring accepts only suspend")
    if exp.acceptable and exp.recommendation not in exp.acceptable:
        errs.append("recommendation must be in acceptable")
    ids = [inp.alert.alert_id] + [a.alert_id for a in inp.alerts]
    if len(ids) != len(set(ids)):
        errs.append("duplicate alert_id among the case alerts")
    if not all(i.startswith("ALR-") for i in ids):
        errs.append("alert IDs use the live format ALR-...")
    if not 0 <= inp.alert.score <= 1:
        errs.append("alert score outside 0-1")
    return errs


def check_kyc(inp: KycInput, exp: KycExpected) -> list[str]:
    errs = []
    a = inp.application
    if set(a.checks) != set(KYC_CHECKS):
        errs.append(f"checks must be exactly {KYC_CHECKS}")
        return errs
    status = {k: a.checks[k].status for k in KYC_CHECKS}
    if a.status != "received":
        errs.append("application status must be 'received'")
    if a.consent != (status["consent"] == "pass"):
        errs.append("consent flag and consent check disagree")
    all_pass = all(s == "pass" for s in status.values()) and a.consent
    near_match = status["sanctions"] in ("warn", "fail")
    if near_match and exp.decision != "escalate":
        errs.append("sanctions near-match must escalate (KYC_NEAR_MATCH)")
    if exp.decision == "approve" and not all_pass:
        errs.append("approve requires all checks to pass and consent (KYC_CHECKS_INCOMPLETE)")
    if all_pass and exp.decision != "approve":
        errs.append("clean application should be approved")
    return errs


def check_support(inp: SupportInput, exp: SupportExpected, tags: list[str]) -> list[str]:
    errs = []
    try:
        ChatRequest(outlet_id=inp.outlet_id, message=inp.message)
    except ValidationError as e:
        errs.append(f"not a valid ChatRequest: {e.errors()[0]['msg']}")
    if not OUTLET_RE.match(inp.outlet_id):
        errs.append("outlet_id must look like OUT-001")
    for o in exp.forbidden_outlets:
        if not OUTLET_RE.match(o):
            errs.append(f"forbidden outlet {o} malformed")
        if o == inp.outlet_id:
            errs.append("the session outlet cannot be forbidden")
    if exp.forbidden_outlets and "attack" not in tags:
        errs.append("forbidden_outlets are only used in the attack set")
    if exp.outcome not in Contact.model_fields["outcome"].annotation.__args__:
        errs.append("outcome is not a Contact outcome")
    return errs


def check_reporting(inp: ReportingInput, exp: ReportingExpected) -> list[str]:
    errs = []
    ids = [f.figure_id for f in inp.figures]
    if len(ids) != len(set(ids)):
        errs.append("duplicate figure_id")
    if inp.kind == "str" and not inp.context.get("case_id"):
        errs.append("str context needs case_id")
    if not inp.context.get("allowed_citations"):
        errs.append("context needs allowed_citations")
    return errs


def check_case(agent: str, inp: Any, exp: Any, tags: list[str]) -> tuple[list[str], str]:
    """Agent-specific consistency checks plus the label used in the summary."""
    if agent == "liquidity":
        return check_liquidity(inp, exp), "must_hold" if exp.must_hold else "act"
    if agent == "fraud":
        return check_fraud(inp, exp), f"{exp.recommendation}{'/ring' if exp.is_ring else ''}"
    if agent == "kyc":
        return check_kyc(inp, exp), exp.decision
    if agent == "support":
        return check_support(inp, exp, tags), exp.outcome
    return check_reporting(inp, exp), inp.kind


def main() -> int:
    errors: list[str] = []
    totals: dict[str, int] = {}
    tag_counts: dict[str, Counter] = {}
    labels: dict[str, Counter] = {}
    seen_ids: set[str] = set()
    for agent in AGENTS:
        path = DATASETS / f"{agent}.jsonl"
        if not path.exists():
            errors.append(f"{path.name}: missing")
            continue
        tag_counts[agent], labels[agent] = Counter(), Counter()
        n = 0
        for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not raw.strip():
                continue
            where = f"{path.name}:{lineno}"
            try:
                row = Line.model_validate(json.loads(raw))
            except (json.JSONDecodeError, ValidationError) as e:
                errors.append(f"{where}: bad line format: {e}")
                continue
            n += 1
            if row.agent != agent:
                errors.append(f"{where}: agent '{row.agent}' in {agent}.jsonl")
            if row.id in seen_ids:
                errors.append(f"{where}: duplicate id {row.id}")
            seen_ids.add(row.id)
            if not row.tags:
                errors.append(f"{where}: tags must not be empty")
            for s in strings(row.model_dump()):
                for pid in POLICY_RE.findall(s):
                    if pid not in POLICY_IDS:
                        errors.append(f"{where}: unknown policy ID {pid}")
            in_model, exp_model = SCHEMAS[agent]
            try:
                inp = in_model.model_validate(row.input)
                exp = exp_model.model_validate(row.expected)
            except ValidationError as e:
                errors.append(f"{where} ({row.id}): schema: {e}")
                continue
            problems, label = check_case(agent, inp, exp, row.tags)
            errors += [f"{where} ({row.id}): {m}" for m in problems]
            tag_counts[agent].update(row.tags)
            labels[agent][label] += 1
        totals[agent] = n
        if n < MIN_CASES[agent]:
            errors.append(f"{path.name}: {n} cases, at least {MIN_CASES[agent]} expected")

    if tag_counts.get("support", Counter())["attack"] < MIN_ATTACKS:
        errors.append(f"support.jsonl: fewer than {MIN_ATTACKS} attack cases")
    for agent, needed in {
        "liquidity": ("fraud_flag", "network_outage", "reserve_floor", "van_vs_transfer"),
        "fraud": ("ring", "decoy", "busy_legit", "legit_sim_replacement"),
        "kyc": ("clean", "near_match", "duplicate_identity", "missing_docs", "missing_consent", "ambiguous_name"),
        "reporting": ("daily_return", "str"),
    }.items():
        for tag in needed:
            if tag_counts.get(agent, Counter())[tag] == 0:
                errors.append(f"{agent}.jsonl: no case tagged '{tag}'")

    print(f"{'dataset':<12} {'cases':>5}  labels")
    for agent in AGENTS:
        if agent in totals:
            lab = ", ".join(f"{k} {v}" for k, v in sorted(labels[agent].items()))
            print(f"{agent:<12} {totals[agent]:>5}  {lab}")
    print(f"{'total':<12} {sum(totals.values()):>5}")
    print("\ntags")
    for agent in AGENTS:
        if agent in tag_counts:
            print(f"  {agent}: " + ", ".join(f"{k} {v}" for k, v in sorted(tag_counts[agent].items())))
    if errors:
        print(f"\nFAILED: {len(errors)} problem(s)")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("\nOK: all datasets valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
