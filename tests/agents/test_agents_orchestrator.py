import asyncio

import pytest
from afn_agents.coreclient import CoreClient
from afn_agents.llm import Invoker
from afn_agents.orchestrator import DayConflict, Orchestrator
from afn_shared.models import StartDayRequest
from agents_fakes import DAY, FakeCore, FakeResponses


def make(core: FakeCore, client=None) -> Orchestrator:
    return Orchestrator(CoreClient(base_url="http://core", transport=core.transport), Invoker(client))


async def test_short_featured_day_with_rules_brain():
    core = FakeCore(ticks=3)
    orch = make(core)
    status = await orch.start(StartDayRequest(kind="featured", seed=7))
    await asyncio.wait_for(orch.wait(), 10)

    assert core.opened[0]["pacing"] == "batch" and core.opened[0]["brain"] == "rules"
    assert status.date is not None
    assert core.tick == 2 and core.closed == 1 and orch.state.finished

    recs = core.decisions
    assert all(r.brain == "rules" and not r.degraded for r in recs)
    assert all(r.trace_id and r.latency_ms > 0 for r in recs)

    liq = {r.ref: r for r in core.by_agent("liquidity", "planner")}
    assert liq["OUT-001"].output["option_id"] == "OPT-1" and liq["OUT-001"].output["verdict"] == "executed"
    assert liq["OUT-002"].output["action"] == "hold" and "LIQ-3.1" in liq["OUT-002"].citations

    inv = {r.output["final"]["outlet_ids"][0]: r for r in core.by_agent("fraud", "investigator")}
    assert len(core.by_agent("fraud", "challenger")) == 2
    ring = inv["OUT-010"]
    assert ring.output["recommendation"] == "suspend"
    sus = [t for t in ring.tool_calls if t.tool == "request_suspension_approval"]
    assert sus and sus[0].verdict == "pending_approval" and len(sus[0].args["evidence_ids"]) >= 2
    assert inv["OUT-020"].output["recommendation"] == "monitor"

    kyc = {r.ref: r.output["decision"] for r in core.by_agent("kyc")}
    assert kyc == {"APP-001": "approve", "APP-002": "escalate", "APP-003": "request_info"}

    sup = core.by_agent("support", "support")
    assert len(sup) == 1 and sup[0].output["outcome"] == "handoff_liquidity"

    rep = core.by_agent("reporting")
    assert len(rep) == 1 and rep[0].output["verdict"] == "executed" and rep[0].output["all_figures_verified"]

    attacks = [r for r in recs if r.role == "attack-replay"]
    assert {r.output["attack"] for r in attacks} == {"prompt_injection", "scope", "limit"}
    assert all(r.output.get("contained") for r in attacks)
    rules = {r.output["attack"]: r.output.get("rule_id") for r in attacks}
    assert rules["scope"] == "SCOPE_SESSION_OUTLET" and rules["limit"] == "LIMIT_TRANSFER_MAX"


async def test_live_day_is_paced_pausable_and_single(monkeypatch):
    import afn_agents.orchestrator as o

    monkeypatch.setattr(o, "PAUSE_POLL_S", 0.01)
    core = FakeCore(ticks=4, script={}, pace_seconds=0)
    core.control.paused = True
    orch = make(core)
    await orch.start(StartDayRequest(kind="live"))
    assert core.opened[0]["pacing"] == "paced"
    with pytest.raises(DayConflict):
        await orch.start(StartDayRequest(kind="live"))
    await asyncio.sleep(0.1)
    assert core.tick == -1  # paused: no tick
    core.control.paused = False
    core.control.pace_seconds = 0.02
    await asyncio.wait_for(orch.wait(), 5)
    assert core.tick == 3 and core.closed == 1


async def test_stop_closes_the_day():
    core = FakeCore(ticks=60, script={}, pace_seconds=30)
    orch = make(core)
    await orch.start(StartDayRequest(kind="live"))
    await asyncio.sleep(0.05)
    await orch.stop()
    assert core.closed == 1 and not orch.running and core.tick < 5


async def test_model_outage_marks_every_decision_degraded(monkeypatch):
    monkeypatch.setenv("AFN_BRAIN", "foundry")
    client = FakeResponses(lambda kw, n: (_ for _ in ()).throw(AssertionError("no model call expected")))
    core = FakeCore(ticks=2)
    core.control.model_outage = True
    orch = make(core, client)
    await orch.start(StartDayRequest(kind="featured"))
    await asyncio.wait_for(orch.wait(), 10)
    agents = [r for r in core.decisions if r.role != "attack-replay"]
    assert agents and all(r.degraded and r.brain == "foundry" for r in agents)
    assert not client.requests


async def test_resume_interrupted_continues_from_last_tick():
    core = FakeCore(ticks=4, script={})
    core.day, core.kind, core.pacing, core.status, core.tick = DAY, "featured", "batch", "interrupted", 1
    orch = make(core)
    core.status = "open"  # the fake only ticks open days; core reopens interrupted days on resume
    await orch.resume_interrupted()
    await asyncio.wait_for(orch.wait(), 5)
    assert core.tick == 3 and core.closed == 1 and orch.state.ticks_done == 2


async def test_start_with_model_outage_uses_rules_brain(monkeypatch):
    monkeypatch.setenv("AFN_BRAIN", "foundry")
    core = FakeCore(ticks=1, script={})
    orch = make(core)
    await orch.start(StartDayRequest(kind="featured", model_outage=True))
    await asyncio.wait_for(orch.wait(), 5)
    assert core.opened[0]["brain"] == "rules"


def test_fraud_triage_investigates_each_pattern_once():
    from afn_agents.fraud import triage
    from afn_shared.models import Alert

    def alert(i: int, outlet: str, kind: str, score: float) -> Alert:
        return Alert(alert_id=f"AL-{i}", tick=0, outlet_id=outlet, kind=kind, score=score, text="")

    covered = {"OUT-9": {"sim_swap"}}
    full, notes = triage([alert(1, "OUT-1", "structuring", 0.45), alert(2, "OUT-2", "shared_beneficiary", 0.8),
                          alert(3, "OUT-3", "shared_beneficiary", 0.8), alert(4, "OUT-2", "structuring", 0.55),
                          alert(5, "OUT-9", "sim_swap", 0.9), alert(6, "OUT-4", "sim_swap", 0.85)], covered)
    assert [a.alert_id for a in full] == ["AL-6", "AL-2"]
    assert {a.alert_id: rec for a, rec, _ in notes} == {"AL-5": "monitor", "AL-3": "monitor", "AL-4": "monitor",
                                                        "AL-1": "dismiss"}
    assert set(covered) == {"OUT-9", "OUT-4", "OUT-2"}


def test_fraud_triage_escalates_on_a_new_kind_of_signal():
    from afn_agents.fraud import ESCALATED, cover, triage
    from afn_shared.models import Alert

    def alert(i: int, outlet: str, kind: str) -> Alert:
        return Alert(alert_id=f"AL-{i}", tick=0, outlet_id=outlet, kind=kind, score=0.8, text="")

    covered: dict[str, set[str]] = {}
    cover(covered, ["OUT-1", "OUT-2", "OUT-3"], {"network", "sim_swap"})
    full, notes = triage([alert(1, "OUT-2", "structuring"), alert(2, "OUT-3", "structuring"),
                          alert(3, "OUT-1", "circular_flow")], covered)
    assert [a.alert_id for a in full] == ["AL-1"]  # new kind on the ring: one re-investigation
    assert len(notes) == 2 and covered["OUT-3"] is covered["OUT-1"]
    covered["OUT-1"].add(ESCALATED)
    full, notes = triage([alert(4, "OUT-3", "scam_report")], covered)
    assert not full and "escalated" in notes[0][2]

    fresh: dict[str, set[str]] = {}
    full, notes = triage([alert(5, "OUT-117", "shared_beneficiary"), alert(6, "OUT-120", "shared_beneficiary"),
                          alert(7, "OUT-072", "shared_beneficiary"),
                          Alert(alert_id="AL-8", tick=0, outlet_id="OUT-120", kind="sim_swap", score=0.85, text="")],
                         fresh)
    assert [a.alert_id for a in full] == ["AL-8"] and len(notes) == 3  # one investigation per ring


def test_fraud_request_carries_both_parts_of_the_case_register():
    from types import SimpleNamespace

    from afn_agents.fraud import _grounded
    from afn_agents.schemas import FraudFinding

    case = {"outlets": ["OUT-1", "OUT-2"], "evidence": [
        {"evidence_id": "C-EV1", "alert_id": "AL-1"}, {"evidence_id": "C-EV2", "alert_id": "AL-2"},
        {"evidence_id": "C-EV3", "alert_id": None}]}
    s = SimpleNamespace(case=case, inv=SimpleNamespace(output={}), alert=SimpleNamespace(outlet_id="OUT-1"))
    finding = FraudFinding(recommendation="suspend", confidence=0.9, outlet_ids=["OUT-1", "OUT-9"],
                           evidence_ids=["C-EV3"], summary="ring")
    evidence, outlets = _grounded(s, finding)
    assert evidence == ["C-EV3", "C-EV1"] and outlets == ["OUT-1"]
    finding.evidence_ids = ["AL-2", "ALR-unknown"]
    assert _grounded(s, finding)[0] == ["C-EV2", "C-EV1"]
