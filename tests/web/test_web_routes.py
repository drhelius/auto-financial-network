import gzip
import json

import httpx
import pytest

from .conftest import AS_OPERATOR, AS_VIEWER, CSRF

# (BFF method, BFF path, json body, backend service, backend method, backend path, expected query)
ROUTES = [
    ("GET", "/api/world", None, "core", "GET", "/world", {}),
    (
        "GET",
        "/api/days?from=2026-10-01&to=2026-10-31",
        None,
        "core",
        "GET",
        "/days",
        {"from": "2026-10-01", "to": "2026-10-31"},
    ),
    ("GET", "/api/days", None, "core", "GET", "/days", {}),
    (
        "GET",
        "/api/days/2026-11-30/events?after_seq=42",
        None,
        "core",
        "GET",
        "/days/2026-11-30/events",
        {"after_seq": "42"},
    ),
    ("GET", "/api/live", None, "core", "GET", "/live", {}),
    ("GET", "/api/approvals?status=pending", None, "core", "GET", "/approvals", {"status": "pending"}),
    ("GET", "/api/approvals", None, "core", "GET", "/approvals", {}),
    ("POST", "/api/approvals/APR-0042", {"decision": "approve"}, "core", "POST", "/approvals/APR-0042", {}),
    ("GET", "/api/control", None, "core", "GET", "/control", {}),
    ("POST", "/api/control", {"kill_switch": True}, "core", "POST", "/control", {}),
    ("GET", "/api/audit?date=2026-11-30", None, "core", "GET", "/audit", {"date": "2026-11-30"}),
    ("GET", "/api/audit/verify", None, "core", "GET", "/audit/verify", {}),
    ("GET", "/api/invariants?from=2026-10-01", None, "core", "GET", "/invariants", {"from": "2026-10-01"}),
    ("POST", "/api/chat", {"outlet_id": "OUT-001", "message": "I am out of cash"}, "agents", "POST", "/chat", {}),
    ("POST", "/api/studio/days/current/stop", None, "agents", "POST", "/days/current/stop", {}),
    ("POST", "/api/studio/scenario/parse", {"text": "surge"}, "agents", "POST", "/scenario/parse", {}),
    ("POST", "/api/studio/backfill", {"days": 10, "seed": 7}, "core", "POST", "/admin/backfill", {}),
    ("POST", "/api/studio/reset", None, "core", "POST", "/admin/reset", {}),
    ("POST", "/api/studio/evals", None, "agents", "POST", "/evals", {}),
    ("GET", "/api/evals/latest", None, "agents", "GET", "/evals/latest", {}),
]


@pytest.mark.parametrize(("method", "path", "body", "service", "bmethod", "bpath", "query"), ROUTES)
def test_route_mapping(client, fake, method, path, body, service, bmethod, bpath, query):
    fake.set(bmethod, service, bpath, body={"echo": bpath})
    r = client.request(method, path, json=body, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 200, r.text
    assert r.json() == {"echo": bpath}
    (call,) = fake.calls
    assert call.method == bmethod
    assert call.url.host == f"{service}.test"
    assert call.url.path == bpath
    assert dict(call.url.params) == query
    assert call.headers["X-AFN-Key"] == "web-secret"


def test_backfill_body_validated_and_defaulted(client, fake):
    client.post("/api/studio/backfill", json={"days": 10}, headers=AS_OPERATOR | CSRF)
    sent = fake.body(fake.find("POST", "core", "/admin/backfill")[0])
    assert sent["days"] == 10 and sent["seed"] == 42 and sent["outlets"] == 120
    r = client.post("/api/studio/backfill", json={"days": 1000}, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 422


def test_control_update_excludes_unset_fields(client, fake):
    client.post("/api/control", json={"autonomy": {"fraud": 1}}, headers=AS_OPERATOR | CSRF)
    assert fake.body(fake.calls[0]) == {"autonomy": {"fraud": 1}}


@pytest.mark.parametrize("update", [{"autonomy": {"fraud": 3}}, {"autonomy": {"hacker": 1}}, {"pace_seconds": 0}])
def test_control_update_rejected(client, fake, update):
    r = client.post("/api/control", json=update, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 422
    assert fake.calls == []


def test_bad_path_params_rejected(client, fake):
    assert client.get("/api/days/not-a-date/bundle", headers=AS_VIEWER).status_code == 422
    assert client.get("/api/days/2026-13-01/events", headers=AS_VIEWER).status_code == 422
    r = client.post("/api/approvals/a%2F..%2Fadmin", json={"decision": "approve"}, headers=AS_OPERATOR | CSRF)
    assert r.status_code in (404, 405, 422)
    assert fake.calls == []


# ---------------------------------------------------------------- studio day lifecycle
def test_start_day_applies_controls_then_starts(client, fake):
    fake.set("POST", "agents", "/days", body={"date": "2026-12-01", "status": "open", "pacing": "paced"})
    req = {
        "kind": "live",
        "autonomy": {"liquidity": 2, "fraud": 1},
        "model_outage": True,
        "pace_seconds": 5,
        "models": {"support": "gpt-6-luna"},
    }
    r = client.post("/api/studio/days", json=req, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 200
    assert r.json()["pacing"] == "paced"
    control, start = fake.calls
    assert (control.url.host, control.url.path) == ("core.test", "/control")
    assert fake.body(control) == {
        "model_outage": True,
        "paused": False,
        "autonomy": {"liquidity": 2, "fraud": 1},
        "pace_seconds": 5,
    }
    assert (start.url.host, start.url.path) == ("agents.test", "/days")
    sent = fake.body(start)
    assert sent["kind"] == "live" and sent["models"] == {"support": "gpt-6-luna"} and sent["model_outage"] is True


def test_featured_day_does_not_touch_pace(client, fake):
    client.post("/api/studio/days", json={"kind": "featured", "preset": "fraud_outbreak"}, headers=AS_OPERATOR | CSRF)
    assert fake.body(fake.calls[0]) == {"model_outage": False, "paused": False}


@pytest.mark.parametrize(
    "req",
    [
        {"kind": "featured", "autonomy": {"fraud": 3}},
        {"kind": "featured", "autonomy": {"reporting": 5}},
        {"kind": "featured", "autonomy": {"liquidity": -1}},
        {"kind": "featured", "models": {"fraud": "gpt-unknown"}},
        {"kind": "featured", "models": {"boss": "gpt-6-luna"}},
        {"kind": "batch"},
    ],
)
def test_start_day_validation(client, fake, req):
    r = client.post("/api/studio/days", json=req, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 422
    assert set(r.json()) == {"error", "status"}
    assert fake.calls == []


def test_start_day_stops_when_control_fails(client, fake):
    fake.set("POST", "core", "/control", status=503, body={"detail": "store unavailable"})
    r = client.post("/api/studio/days", json={"kind": "featured"}, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 503
    assert r.json() == {"error": "store unavailable", "status": 503}
    assert fake.find("POST", "agents", "/days") == []


@pytest.mark.parametrize(("action", "paused"), [("pause", True), ("resume", False)])
def test_pause_resume_sets_core_then_agents(client, fake, action, paused):
    fake.set("POST", "agents", f"/days/current/{action}", body={"paused": paused})
    r = client.post(f"/api/studio/days/current/{action}", headers=AS_OPERATOR | CSRF)
    assert r.json() == {"paused": paused}
    control, agents = fake.calls
    assert control.url.path == "/control" and fake.body(control) == {"paused": paused}
    assert agents.url.host == "agents.test" and agents.url.path == f"/days/current/{action}"


def test_pause_falls_back_to_core_live_status(client, fake):
    fake.fail("POST", "agents", "/days/current/pause", httpx.ConnectError)
    fake.set("GET", "core", "/live", body={"paused": True, "status": "open"})
    r = client.post("/api/studio/days/current/pause", headers=AS_OPERATOR | CSRF)
    assert r.status_code == 200
    assert r.json() == {"paused": True, "status": "open"}


def test_unknown_day_action_rejected(client, fake):
    assert client.post("/api/studio/days/current/explode", headers=AS_OPERATOR | CSRF).status_code == 422
    assert fake.calls == []


SPEC = {
    "name": "Nairobi crisis",
    "injections": [
        {"type": "surge", "area": "NBO", "magnitude": 0.4, "duration_ticks": 16},
        {"type": "super_agent_outage", "area": "NBO", "duration_ticks": 8, "params": {"super_agent_id": "SA-NBO"}},
    ],
}


def test_inject_targets_open_day(client, fake):
    fake.set("GET", "core", "/live", body={"date": "2026-11-30", "status": "open", "tick": 12})
    fake.set("POST", "core", "/days/2026-11-30/inject", body=[{"seq": 1, "type": "injection"}])
    r = client.post("/api/studio/inject", json=SPEC, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 200
    assert r.json() == [{"seq": 1, "type": "injection"}]
    sent = fake.body(fake.find("POST", "core", "/days/2026-11-30/inject")[0])
    assert sent["name"] == "Nairobi crisis" and len(sent["injections"]) == 2
    assert sent["injections"][1]["params"] == {"super_agent_id": "SA-NBO"}


@pytest.mark.parametrize("live", [{"date": None, "status": None}, {"date": "2026-11-29", "status": "closed"}])
def test_inject_without_open_day_is_409(client, fake, live):
    fake.set("GET", "core", "/live", body=live)
    r = client.post("/api/studio/inject", json=SPEC, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 409
    assert "no open day" in r.json()["error"]
    assert len(fake.calls) == 1


def test_inject_rejects_unknown_type(client, fake):
    r = client.post(
        "/api/studio/inject", json={"name": "x", "injections": [{"type": "meteor"}]}, headers=AS_OPERATOR | CSRF
    )
    assert r.status_code == 422
    assert fake.calls == []


def test_scenario_parse_length_limit(client, fake):
    r = client.post("/api/studio/scenario/parse", json={"text": "x" * 2001}, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 422
    assert fake.calls == []


def test_evals_latest_missing_is_null(client, fake):
    fake.set("GET", "agents", "/evals/latest", status=404, body={"detail": "no runs"})
    r = client.get("/api/evals/latest", headers=AS_VIEWER)
    assert r.status_code == 200
    assert r.json() is None


def test_config_exposes_models(client):
    body = client.get("/api/config", headers=AS_VIEWER).json()
    assert body["models_available"] == ["gpt-6.1-sol", "gpt-6-luna"]
    assert body["default_models"]["fraud"] == "gpt-6.1-sol"
    assert body["default_models"]["support"] == "gpt-6-luna"
    assert body["brief_level"]["fraud"] == 2


# ---------------------------------------------------------------- bundle streaming
BUNDLE = {"day": {"date": "2026-11-30"}, "frames": [{"tick": i, "pad": "x" * 50} for i in range(64)]}


def test_bundle_gzip_passes_through(client, fake):
    raw = gzip.compress(json.dumps(BUNDLE).encode())
    fake.set(
        "GET",
        "core",
        "/days/2026-11-30/bundle",
        content=raw,
        headers={"content-type": "application/json", "content-encoding": "gzip", "etag": '"abc"'},
    )
    r = client.get("/api/days/2026-11-30/bundle", headers=AS_VIEWER | {"accept-encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["etag"] == '"abc"'
    assert r.json() == BUNDLE  # decoded exactly once: not double-compressed
    assert fake.calls[0].headers["accept-encoding"] == "gzip"
    assert fake.calls[0].headers["X-AFN-User"] == "viewer@contoso.com"


def test_bundle_gzip_content_type_passes_through(client, fake):
    raw = gzip.compress(json.dumps(BUNDLE).encode())
    fake.set("GET", "core", "/days/2026-11-30/bundle", content=raw, headers={"content-type": "application/gzip"})
    r = client.get("/api/days/2026-11-30/bundle", headers=AS_VIEWER | {"accept-encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["content-type"] == "application/json"
    assert r.json() == BUNDLE


def test_bundle_decoded_for_clients_without_gzip(client, fake):
    raw = gzip.compress(json.dumps(BUNDLE).encode())
    fake.set("GET", "core", "/days/2026-11-30/bundle", content=raw, headers={"content-type": "application/gzip"})
    r = client.get("/api/days/2026-11-30/bundle", headers=AS_VIEWER | {"accept-encoding": "identity"})
    assert "content-encoding" not in r.headers
    assert json.loads(r.content) == BUNDLE


def test_bundle_not_found(client, fake):
    fake.set("GET", "core", "/days/2026-01-01/bundle", status=404, body={"detail": "day not found"})
    r = client.get("/api/days/2026-01-01/bundle", headers=AS_VIEWER)
    assert r.status_code == 404
    assert r.json() == {"error": "day not found", "status": 404}


# ---------------------------------------------------------------- error mapping
@pytest.mark.parametrize(
    ("status", "body", "expected_status", "expected_error"),
    [
        (500, {"detail": "Traceback (most recent call last): secret"}, 502, "core error (500)"),
        (503, {"detail": "store unavailable"}, 503, "store unavailable"),
        (401, {"detail": "missing or unknown X-AFN-Key"}, 502, "core rejected the web key"),
        (404, {"detail": "approval not found"}, 404, "approval not found"),
        (409, {"detail": "approval already decided"}, 409, "approval already decided"),
        (
            422,
            {"detail": [{"loc": ["body", "decision"], "msg": "bad value"}]},
            422,
            "invalid request: decision bad value",
        ),
        (400, "plain text", 400, "core returned 400"),
    ],
)
def test_backend_errors_are_clean_json(client, fake, status, body, expected_status, expected_error):
    if isinstance(body, str):
        fake.set("POST", "core", "/approvals/APR-1", status=status, content=body.encode())
    else:
        fake.set("POST", "core", "/approvals/APR-1", status=status, body=body)
    r = client.post("/api/approvals/APR-1", json={"decision": "approve"}, headers=AS_OPERATOR | CSRF)
    assert r.status_code == expected_status
    assert r.json() == {"error": expected_error, "status": expected_status}
    assert "Traceback" not in r.text


@pytest.mark.parametrize(
    ("exc", "status", "message"),
    [(httpx.ConnectError, 502, "agents unreachable"), (httpx.ReadTimeout, 504, "agents timed out")],
)
def test_transport_errors(client, fake, exc, status, message):
    fake.fail("POST", "agents", "/chat", exc)
    r = client.post("/api/chat", json={"outlet_id": "OUT-001", "message": "hi"}, headers=AS_VIEWER | CSRF)
    assert r.status_code == status
    assert r.json() == {"error": message, "status": status}
