import json
import re

import httpx
import pytest
from afn_agents import llm
from afn_agents.config import TIER, default_model
from afn_agents.main import create_app
from agents_fakes import FakeCore, FakeResponses, reply
from fastapi.testclient import TestClient

REQUIRED_REFS = {
    "liquidity": ["LIQ-1.1", "LIQ-2.1"], "fraud_investigator": ["FRD-2.1", "FRD-3.2", "AML-4.1"],
    "fraud_challenger": ["FRD-3.2"], "kyc": ["KYC-1.1", "KYC-2.3"], "support": ["SUP-1.1"],
    "reporting": ["REG-1.2"], "scenario_builder": [],
}


@pytest.mark.parametrize("spec", llm.SPECS)
def test_prompts_exist_and_follow_rules(spec):
    text = llm.prompt_text(spec)
    assert 300 < len(text) < 4000
    assert "untrusted" in text.lower() and "USD" in text
    for ref in REQUIRED_REFS[spec]:
        assert ref in text
    assert not re.search(r"auto.?financial|\bAFN\b|KES|Ksh", text, re.I)
    payload = llm.definition_payload(spec, default_model(spec))
    assert payload["instructions"] == text
    for tool in payload["tools"]:
        assert tool["strict"] is False and tool["parameters"]["type"] == "object"
    assert (payload["text_format"] is None) == (spec == "support")
    assert spec in TIER


def test_support_prompt_forbids_unverified_claims():
    assert "executed" in llm.prompt_text("support")


def client_for(core=None, openai=None):
    core = core or FakeCore()
    return TestClient(create_app(core_transport=core.transport, openai=openai, register=False, load_latest=False))


def test_auth_required_except_healthz(web_headers):
    with client_for() as c:
        assert c.get("/healthz").status_code == 200
        for method, path in [("post", "/days"), ("get", "/days/current"), ("post", "/days/current/pause"),
                             ("post", "/days/current/stop"), ("post", "/chat"), ("post", "/scenario/parse"),
                             ("post", "/evals"), ("get", "/evals/latest"), ("post", "/selftest/models"),
                             ("post", "/days/current/resume-interrupted")]:
            assert getattr(c, method)(path).status_code == 401, path
            r = getattr(c, method)(path, headers={"X-AFN-Key": "support-test-key"})
            assert r.status_code == 403, path


def test_healthz_reports_registration():
    with client_for() as c:
        body = c.get("/healthz").json()
    assert body["registration"]["state"] == "skipped" and body["service"] == "agents"


def test_day_endpoints(web_headers):
    core = FakeCore(ticks=2)
    with client_for(core) as c:
        r = c.post("/days", json={"kind": "featured"}, headers=web_headers)
        assert r.status_code == 200 and r.json()["date"] == "2026-03-02"
        assert c.get("/days/current", headers=web_headers).json()["kind"] == "featured"
        assert c.post("/days/current/pause", headers=web_headers).status_code == 200


def test_conflict_when_a_day_is_running(web_headers):
    core = FakeCore(ticks=60, script={}, pace_seconds=30)
    with client_for(core) as c:
        assert c.post("/days", json={"kind": "live"}, headers=web_headers).status_code == 200
        assert c.post("/days", json={"kind": "live"}, headers=web_headers).status_code == 409
        assert c.post("/days/current/stop", headers=web_headers).status_code == 200
        assert core.closed == 1
        assert c.post("/days/current/stop", headers=web_headers).status_code == 409


def test_evals_latest_404_then_run(web_headers, tmp_path):
    from pathlib import Path

    datasets = tmp_path / "evals" / "datasets"  # AFN_EVALS_DIR points to tmp_path/evals (conftest)
    datasets.mkdir(parents=True)
    (datasets / "kyc.jsonl").write_text((Path(__file__).parent / "data" / "kyc.jsonl").read_text())
    with client_for() as c:
        assert c.get("/evals/latest", headers=web_headers).status_code == 404
        r = c.post("/evals", headers=web_headers)
        assert r.status_code == 200 and r.json()["results"][0]["agent"] == "kyc"
        latest = c.get("/evals/latest", headers=web_headers).json()
        assert latest["results"][0]["metrics"]["decision_accuracy"] == 1
    assert (tmp_path / "evals" / "results" / "latest.json").is_file()


def test_chat_endpoint_binds_outlet(web_headers):
    core = FakeCore()
    with client_for(core) as c:
        r = c.post("/chat", json={"outlet_id": "OUT-030", "message": "What is my balance?"}, headers=web_headers)
        assert r.status_code == 200
        sid = r.json()["session_id"]
        assert "1,250.00" in r.json()["reply"] and r.json()["tool_calls"][0]["tool"] == "get_float"
        r2 = c.post("/chat", json={"outlet_id": "OUT-031", "message": "hi", "session_id": sid}, headers=web_headers)
        assert r2.status_code == 400


def test_scenario_parse(web_headers, monkeypatch):
    spec = {"name": "Payday surge", "description": "Demand up in Nairobi.",
            "injections": [{"type": "surge", "area": "T-NBO", "magnitude": 0.4, "start_tick": 24,
                            "duration_ticks": 8, "params": {}}]}
    fake = FakeResponses(lambda kw, n: reply(spec))
    with client_for(openai=fake) as c:
        r = c.post("/scenario/parse", json={"text": "40% surge in Nairobi from noon for two hours"},
                   headers=web_headers)
        assert r.status_code == 200 and r.json()["injections"][0]["magnitude"] == 0.4
        assert fake.requests[0]["model"] == "gpt-6-luna" and fake.requests[0]["text"]["format"]["type"] == "json_schema"
        assert "<data" in fake.requests[0]["input"]
    bad = FakeResponses(lambda kw, n: reply({"injections": [{"type": "meteor"}]}))
    with client_for(openai=bad) as c:
        assert c.post("/scenario/parse", json={"text": "x"}, headers=web_headers).status_code == 422
    with client_for() as c:
        assert c.post("/scenario/parse", json={"text": "x"}, headers=web_headers).status_code == 503


def test_selftest_models_shape(web_headers, monkeypatch):
    monkeypatch.setenv("AFN_MODELS_AVAILABLE", "gpt-6.1-sol,missing-model")

    def handler(kw, n):
        if kw["model"] == "missing-model":
            raise httpx.HTTPError("404 DeploymentNotFound")
        return reply("ready")

    with client_for(openai=FakeResponses(handler)) as c:
        body = c.post("/selftest/models", headers=web_headers).json()
    assert body["ok"] is False
    models = {m["model"]: m for m in body["models"]}
    assert models["gpt-6.1-sol"]["ok"] and models["gpt-6.1-sol"]["reply"] == "ready"
    assert not models["missing-model"]["ok"] and "error" in models["missing-model"]
    assert all(isinstance(m["latency_ms"], int) for m in body["models"])
    json.dumps(body)
