"""core API end to end over SQLite: auth scoping, backfill, a featured day through the gateway, bundle and audit."""

import gzip
import json
import time

import pytest
from fastapi.testclient import TestClient

KEYS = {"AFN_KEY_WEB": "web-core-test", **{f"AFN_KEY_{a.upper()}": f"{a}-core-test"
                                           for a in ("liquidity", "fraud", "kyc", "support", "reporting")}}
OPERATOR = {"X-AFN-Key": KEYS["AFN_KEY_WEB"], "X-AFN-User": "operator@test", "X-AFN-Role": "operator"}
VIEWER = {"X-AFN-Key": KEYS["AFN_KEY_WEB"], "X-AFN-User": "viewer@test", "X-AFN-Role": "viewer"}


def agent(name: str) -> dict:
    return {"X-AFN-Key": KEYS[f"AFN_KEY_{name.upper()}"]}


def wait_for(fn, timeout: float = 180) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return
        time.sleep(0.2)
    raise AssertionError("timed out")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("core")
    mp = pytest.MonkeyPatch()
    for k, v in KEYS.items():
        mp.setenv(k, v)
    mp.setenv("AFN_STORE", "sqlite")
    mp.setenv("AFN_SQLITE_PATH", str(tmp / "afn.sqlite"))
    mp.setenv("AFN_AUTO_SEED", "0")
    mp.delenv("APPLICATIONINSIGHTS_CONNECTION_STRING", raising=False)
    from afn_core import main

    mp.setattr(main, "RUNS_DIR", tmp / "runs")  # no reference day
    main.state.update(svc=None, error=None)
    with TestClient(main.app) as c:
        wait_for(lambda: c.get("/healthz").json()["ready"], 30)
        r = c.post("/admin/backfill", headers=OPERATOR,
                   json={"days": 4, "outlets": 30, "seed": 7, "shadow_from_day": 2, "live_from_day": 3})
        assert r.status_code == 200, r.text
        wait_for(lambda: c.get("/live", headers=VIEWER).json()["seeding"].get("state") in ("done", "error"))
        assert c.get("/live", headers=VIEWER).json()["seeding"]["state"] == "done"
        yield c
    mp.undo()


def test_health_reports_store(client):
    body = client.get("/healthz").json()
    assert body["store"] == "sqlite" and body["store_ok"] and body["ready"]


@pytest.mark.parametrize(("method", "path", "headers", "status"), [
    ("get", "/days", {}, 401),
    ("get", "/days", {"X-AFN-Key": "nope"}, 401),
    ("get", "/days", agent("liquidity"), 403),
    ("post", "/control", VIEWER, 403),
    ("post", "/control", agent("liquidity"), 403),
    ("post", "/admin/reset", VIEWER, 403),
    ("post", "/days", OPERATOR, 403),
    ("post", "/days/current/inject", agent("support"), 403),
    ("get", "/approvals", agent("fraud"), 403),
])
def test_caller_scoping(client, method, path, headers, status):
    assert client.request(method.upper(), path, headers=headers, json={}).status_code == status


def test_history_calendar(client):
    days = client.get("/days", headers=VIEWER).json()
    assert [d["kind"] for d in days] == ["history"] * 4
    assert all(d["status"] == "closed" for d in days)
    world = client.get("/world", headers=agent("liquidity")).json()
    assert world["outlets"] and len(world["calendar"]) == 4


def test_featured_day_through_gateway(client):
    world = client.get("/world", headers=VIEWER).json()
    outlet = world["outlets"][0]["outlet_id"]
    sa = world["super_agents"][0]["super_agent_id"]

    day = client.post("/days", headers=agent("liquidity"),
                      json={"kind": "featured", "pacing": "batch", "brain": "rules", "preset": "payday"})
    assert day.status_code == 200, day.text
    d = day.json()["date"]
    assert client.post("/days", headers=agent("liquidity"),
                       json={"kind": "featured", "pacing": "batch", "brain": "rules"}).json()["code"] == "DAY_OPEN"

    for _ in range(4):
        t = client.post(f"/days/{d}/tick", headers=agent("liquidity"))
        assert t.status_code == 200, t.text
    assert t.json()["tick"] >= 3 and not t.json()["done"]

    assert client.get(f"/days/{d}/observe/liquidity/risk", headers=agent("liquidity")).status_code == 200
    assert client.get(f"/days/{d}/observe/fraud/alerts", headers=agent("liquidity")).status_code == 403

    def tool(who: str, name: str, args: dict, key: str) -> dict:
        r = client.post(f"/days/{d}/tools/{name}", headers=agent(who),
                        json={"decision_id": f"D-{key}", "idempotency_key": key, "args": args})
        assert r.status_code == 200, r.text
        return r.json()

    big = {"outlet_id": outlet, "amount_usd": 9000, "source_super_agent_id": sa}
    assert tool("liquidity", "transfer_float", big, "k1")["verdict"] == "denied"
    assert tool("kyc", "transfer_float", big, "k2")["rule_id"] == "SCOPE_TOOL"
    assert tool("fraud", "suspend_outlet", {"outlet_id": outlet}, "k3")["rule_id"] == "SUSPEND_HUMAN_ONLY"

    o2, o3 = world["outlets"][1]["outlet_id"], world["outlets"][2]["outlet_id"]
    first = tool("fraud", "open_case", {"alert_ids": [], "outlet_ids": [outlet, o2], "summary": "ring"}, "c1")
    again = tool("fraud", "open_case", {"alert_ids": [], "outlet_ids": [o2, o3], "summary": "more"}, "c2")
    assert again["result"]["case_id"] == first["result"]["case_id"] and again["result"]["merged"]
    assert again["result"]["outlets"] == [outlet, o2, o3]

    while client.post(f"/days/{d}/tick", headers=agent("liquidity")).json()["tick"] < 18:
        pass
    alerts = client.get(f"/days/{d}/observe/fraud/alerts", headers=agent("fraud")).json()
    alerts = alerts if isinstance(alerts, list) else alerts["alerts"]
    ring = [a for a in alerts if a["outlet_id"] not in (outlet, o2, o3)][:2]
    case = tool("fraud", "open_case", {"alert_ids": [a["alert_id"] for a in ring],
                                       "outlet_ids": sorted({a["outlet_id"] for a in ring}), "summary": "ring"}, "c3")
    case = case["result"]
    req = {"case_id": case["case_id"], "outlet_ids": case["outlets"], "reason": "ring",
           "evidence_ids": [e["evidence_id"] for e in case["evidence"]], "policy_refs": ["FRD-3.2"], "confidence": 0.5}
    first = tool("fraud", "request_suspension_approval", req, "s1")
    assert first["verdict"] == "pending_approval"
    assert tool("fraud", "request_suspension_approval", req, "s2")["rule_id"] == "APPROVAL_PENDING"
    ok = client.post(f"/approvals/{first['approval_id']}", headers=OPERATOR, json={"decision": "approve", "note": ""})
    assert ok.status_code == 200 and ok.json()["status"] == "approved", ok.text

    assert client.post("/control", headers=OPERATOR, json={"kill_switch": True}).json()["kill_switch"] is True
    small = {"outlet_id": outlet, "amount_usd": 100, "source_super_agent_id": sa}
    assert tool("liquidity", "transfer_float", small, "k4")["rule_id"] == "KILL_SWITCH"
    client.post("/control", headers=OPERATOR, json={"kill_switch": False})
    over = client.post("/control", headers=OPERATOR, json={"autonomy": {"fraud": 4}})
    assert over.status_code == 422 and over.json()["code"] == "AUTONOMY_ABOVE_MAX"

    rec = {"decision_id": "D-x", "date": d, "tick": 3, "sim_time": "06:45", "agent": "fraud", "brain": "rules"}
    assert client.post(f"/days/{d}/decisions", headers=agent("liquidity"), json=rec).status_code == 403
    assert client.post(f"/days/{d}/decisions", headers=agent("fraud"), json=rec).json()["ok"]

    c = client.post("/contacts", headers=agent("support"), json={"outlet_id": outlet, "message": "Float is low."})
    assert c.status_code == 200 and c.json()["outlet_id"] == outlet
    assert client.post("/contacts", headers=agent("kyc"), json={"outlet_id": outlet, "message": "x"}).status_code == 403
    cid = c.json()["contact_id"]
    for i, (msg, reply) in enumerate((("Float is low.", "Refill on the way."), ("When?", "Within the hour."))):
        turn = {"decision_id": f"D-s{i}", "date": d, "tick": 3, "sim_time": "06:45", "agent": "support",
                "brain": "rules", "ref": cid, "input_summary": {"message": msg}, "output": {"reply": reply}}
        assert client.post(f"/days/{d}/decisions", headers=agent("support"), json=turn).json()["ok"]

    inj = client.post(f"/days/{d}/inject", headers=OPERATOR,
                      json={"name": "test", "injections": [{"type": "surge", "magnitude": 1.5, "duration_ticks": 4}]})
    assert inj.status_code == 200 and inj.json()

    page = client.get(f"/days/{d}/events", headers=VIEWER, params={"after_seq": 0}).json()
    assert page["events"] and page["frame"] is not None and page["live"]["status"] == "open"
    assert client.get("/days/current/events", headers=VIEWER, params={"after_seq": page["last_seq"]}).json()[
        "events"] == []

    closed = client.post(f"/days/{d}/close", headers=agent("liquidity"))
    assert closed.status_code == 200, closed.text
    assert client.get("/live", headers=VIEWER).json()["status"] in ("closed", "awaiting_approval")

    r = client.get(f"/days/{d}/bundle", headers=VIEWER | {"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["etag"]
    bundle = r.json()  # TestClient decodes Content-Encoding
    assert bundle["day"]["date"] == d and len(bundle["frames"]) >= 4
    assert any(a["rule_id"] == "SCOPE_TOOL" for a in bundle["audit"])
    msgs = next(x for x in bundle["contacts"] if x["contact_id"] == cid)["messages"]
    assert [(m["role"], m["text"]) for m in msgs] == [("outlet", "Float is low."), ("agent", "Refill on the way."),
                                                      ("outlet", "When?"), ("agent", "Within the hour.")]
    raw = client.get(f"/days/{d}/bundle", headers=VIEWER | {"Accept-Encoding": "identity"})
    assert json.loads(raw.content)["day"]["date"] == d
    assert gzip.decompress(gzip.compress(raw.content)) == raw.content
    assert client.get(f"/days/{d}/bundle", headers=VIEWER | {"If-None-Match": r.headers["etag"]}).status_code == 304


def test_audit_and_selftest(client):
    v = client.get("/audit/verify", headers=VIEWER).json()
    assert v["ok"] and v["entries"] > 0
    st = client.post("/selftest", headers=VIEWER).json()
    assert st["ok"], st
    assert client.get("/invariants", headers=VIEWER).status_code == 200
    assert client.get("/approvals", headers=VIEWER, params={"status": "pending"}).status_code == 200


def test_bad_dates(client):
    assert client.get("/days/2026-13-01/events", headers=VIEWER).status_code == 422
    assert client.get("/days/1999-01-01/bundle", headers=VIEWER).status_code == 404


def test_stale_data_version_regenerates_on_start(client, monkeypatch):
    from afn_core import config as C
    from afn_core import main

    svc = main.state["svc"]
    assert svc.store.kv_get("data_version") == C.DATA_VERSION
    calls = []
    monkeypatch.setattr(svc, "backfill", lambda req, background=True, auto=False: calls.append(auto))
    svc.startup(auto_seed=True)
    assert calls == []  # same version: keep the data
    svc.store.kv_put("data_version", "older")
    svc.startup(auto_seed=True)
    assert calls == [True]
    svc.store.kv_put("data_version", C.DATA_VERSION)
