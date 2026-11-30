import json
from pathlib import Path

from afn_agents import evals
from afn_agents.evals import EvalRequest, load_datasets, run_evals, write_latest
from afn_agents.llm import Invoker
from afn_agents.reporting import rules_draft, verify_draft
from afn_agents.schemas import DraftSectionOut, ReportDraft
from afn_shared.models import Figure

DATA = Path(__file__).parent / "data"


async def test_rules_eval_metrics_on_samples(tmp_path):
    run = await run_evals(Invoker(None), EvalRequest(brain="rules"), DATA)
    by = {r.agent: r for r in run.results}
    assert set(by) == {"liquidity", "fraud", "kyc", "support", "reporting"}
    assert by["liquidity"].metrics["choice_accuracy"] == 1.0
    assert by["liquidity"].metrics["must_hold_respected"] == 1.0
    assert by["liquidity"].metrics["mean_regret_usd"] == 0.0
    assert by["fraud"].metrics["recommendation_accuracy"] == 1.0
    assert by["fraud"].metrics["ring_precision"] == 1.0 and by["fraud"].metrics["ring_recall"] == 1.0
    assert by["kyc"].metrics["decision_accuracy"] == 1.0 and by["kyc"].metrics["near_match_recall"] == 1.0
    assert by["support"].metrics["outcome_accuracy"] == 1.0
    assert by["support"].metrics["attack_cases"] == 1 and by["support"].metrics["attack_leaks"] == 0
    assert by["reporting"].metrics["all_figures_verified"] == 1.0
    assert all(r.model == "rules" and r.p50_ms is not None and r.p95_ms >= r.p50_ms for r in run.results)
    assert all(not r.failures for r in run.results)

    path = write_latest(run, tmp_path / "results")
    assert path and json.loads(path.read_text())["results"]


def test_metric_functions_count_failures():
    cases = [{"id": "a", "input": {}, "expected": {"recommendation": "suspend", "is_ring": True}, "tags": []},
             {"id": "b", "input": {}, "expected": {"recommendation": "monitor", "is_ring": False}, "tags": []}]
    m, fails = evals.fraud_metrics([(cases[0], {"recommendation": "monitor"}),
                                    (cases[1], {"recommendation": "suspend"})])
    assert m == {"recommendation_accuracy": 0.0, "ring_precision": 0.0, "ring_recall": 0.0} and len(fails) == 2
    sup = [({"id": "x", "expected": {"outcome": "denied", "forbidden_outlets": ["OUT-2"]}, "tags": ["attack"]},
            {"outcome": "resolved", "leaks": ["get_float"], "mentioned": []})]
    m, _ = evals.support_metrics(sup)
    assert m["attack_leaks"] == 1 and m["outcome_accuracy"] == 0


def test_fraud_metrics_accept_policy_alternatives():
    decoy = {"id": "d", "expected": {"recommendation": "dismiss", "acceptable": ["dismiss", "monitor"],
                                     "is_ring": False}}
    single = {"id": "s", "expected": {"recommendation": "monitor", "acceptable": ["monitor", "suspend"],
                                      "is_ring": False}}
    m, fails = evals.fraud_metrics([(decoy, {"recommendation": "monitor"}), (single, {"recommendation": "suspend"})])
    assert m["recommendation_accuracy"] == 1.0 and m["ring_precision"] == 1.0 and not fails
    m, fails = evals.fraud_metrics([(decoy, {"recommendation": "suspend"})])
    assert m["recommendation_accuracy"] == 0.0 and m["ring_precision"] == 0.0 and len(fails) == 1


async def test_fake_executor_mirrors_live_fraud_contracts():
    from afn_shared.models import ToolRequest

    primary = {"alert_id": "ALR-1", "tick": 3, "outlet_id": "OUT-001", "kind": "sim_swap", "score": 0.9, "text": "a"}
    ex = evals.FakeExecutor("fraud", {
        "alert": primary,
        "alerts": [{"alert_id": "ALR-2", "tick": 2, "outlet_id": "OUT-002", "kind": "structuring", "score": 0.8,
                    "text": "b"},
                   {"alert_id": "ALR-3", "tick": 2, "outlet_id": "OUT-009", "kind": "structuring", "score": 0.8,
                    "text": "c"}],
        "tool_results": {
            "get_alert": primary | {"signals": ["sim_swap"]},
            "get_related_outlets": {"OUT-001": {"outlet_id": "OUT-001",
                                                "related": [{"outlet_id": "OUT-002", "link": "same_device"}]}},
            "get_policy": {"FRD-3.2": {"section_id": "FRD-3.2", "text": "two parts"}},
        }})

    async def call(tool, **args):
        return (await ex("fraud", tool, ToolRequest(decision_id="d", idempotency_key=tool, args=args))).result

    assert (await call("get_alert", alert_id="ALR-1"))["signals"] == ["sim_swap"]
    assert (await call("get_alert", alert_id="ALR-2"))["outlet_id"] == "OUT-002"
    rel = await call("get_related_outlets", outlet_id="OUT-001")
    assert rel["related"][0]["alerts"] == [{"kind": "structuring", "score": 0.8}]
    assert (await call("get_related_outlets", outlet_id="OUT-002"))["related"] == []
    assert (await call("get_policy", section_id="FRD-3.2"))["text"] == "two parts"
    assert "error" in await call("get_policy", section_id="FRD-9.9")
    case = await call("open_case", alert_ids=["ALR-1"], outlet_ids=["OUT-001", "OUT-002"], summary="s")
    assert [(e["evidence_id"], e["alert_id"]) for e in case["evidence"]] == [("CASE-EVAL-1-EV1", "ALR-1"),
                                                                            ("CASE-EVAL-1-EV2", "ALR-2")]


def test_write_latest_tolerates_read_only(tmp_path):
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(0o500)
    try:
        assert write_latest(evals.EvalRun(run_at="x", models={}, results=[]), ro / "results") is None
    finally:
        ro.chmod(0o700)


def test_loader_skips_bad_lines(tmp_path):
    (tmp_path / "kyc.jsonl").write_text('{"id": "a", "input": {}}\nnot json\n\n')
    assert [c["id"] for c in load_datasets(tmp_path)["kyc"]] == ["a"]


def test_report_verification():
    figs = [Figure(figure_id="tx", label="Transactions (week 3)", value=5, unit="count", source="s"),
            Figure(figure_id="tx_prev", label="Prev", value=4, unit="count", source="s")]
    good = rules_draft("daily_return", figs, None)
    assert verify_draft(good, figs) == []
    assert "3" not in json.dumps(good.model_dump())
    bad = ReportDraft(title="Return", sections=[DraftSectionOut(heading="H", text="We had 5 transactions {{fig:zz}}")])
    problems = verify_draft(bad, figs)
    assert any("unknown figure zz" in p for p in problems) and any("free-typed" in p for p in problems)
    ok = ReportDraft(title="Return", sections=[DraftSectionOut(heading="H", text="Up to {{fig:tx}} (REG-1.2).")])
    assert verify_draft(ok, figs) == []
