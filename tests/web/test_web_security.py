import pytest
from afn_web import main as web

from .conftest import AS_OPERATOR, AS_VIEWER, CSRF, OPERATOR, VIEWER

# (path, json body) for every mutating route; all need CSRF, all but chat need the operator role.
MUTATIONS = [
    ("/api/approvals/APR-1", {"decision": "approve"}),
    ("/api/control", {"kill_switch": True}),
    ("/api/studio/days", {"kind": "live"}),
    ("/api/studio/days/current/pause", None),
    ("/api/studio/days/current/resume", None),
    ("/api/studio/days/current/stop", None),
    ("/api/studio/inject", {"name": "x", "injections": []}),
    ("/api/studio/scenario/parse", {"text": "surge in Nairobi"}),
    ("/api/studio/backfill", {"days": 5}),
    ("/api/studio/reset", None),
    ("/api/studio/evals", None),
    ("/api/chat", {"outlet_id": "OUT-001", "message": "hi"}),
]


# ---------------------------------------------------------------- identity and roles
def test_easy_auth_missing_identity_is_401(client, fake):
    r = client.get("/api/me")
    assert r.status_code == 401
    assert r.json() == {"error": "sign-in required", "status": 401}
    assert client.get("/api/world").status_code == 401
    assert fake.calls == []


def test_operator_role_is_case_insensitive(client):
    assert client.get("/api/me", headers=AS_OPERATOR).json() == {"name": OPERATOR, "role": "operator"}
    assert client.get("/api/me", headers=AS_VIEWER).json() == {"name": VIEWER, "role": "viewer"}


def test_website_auth_enabled_also_requires_identity(client, monkeypatch):
    monkeypatch.setenv("REQUIRE_EASY_AUTH", "false")
    monkeypatch.setenv("WEBSITE_AUTH_ENABLED", "True")
    assert client.get("/api/me").status_code == 401


def test_local_dev_fallback_is_operator(client, monkeypatch):
    monkeypatch.setenv("REQUIRE_EASY_AUTH", "false")
    assert client.get("/api/me").json() == {"name": "dev@localhost", "role": "operator"}
    # Locally a principal header may be used to try the viewer experience.
    assert client.get("/api/me", headers=AS_VIEWER).json()["role"] == "viewer"


def test_deployed_without_easy_auth_never_trusts_headers(client, monkeypatch):
    monkeypatch.setenv("REQUIRE_EASY_AUTH", "false")
    monkeypatch.setenv("CONTAINER_APP_NAME", "ca-web")
    assert client.get("/api/me", headers=AS_OPERATOR).json() == {"name": "anonymous", "role": "viewer"}
    r = client.post("/api/control", json={"kill_switch": True}, headers=AS_OPERATOR | CSRF)
    assert r.status_code == 403


def test_invalid_identity_rejected(client):
    assert client.get("/api/me", headers={"x-ms-client-principal-name": "x" * 300}).status_code == 401


# ---------------------------------------------------------------- CSRF and roles
@pytest.mark.parametrize(("path", "body"), MUTATIONS)
def test_mutations_need_csrf(client, fake, path, body):
    r = client.post(path, json=body, headers=AS_OPERATOR)
    assert r.status_code == 403
    assert r.json() == {"error": "missing X-AFN-CSRF header", "status": 403}
    r = client.post(path, json=body, headers=AS_OPERATOR | {"X-AFN-CSRF": "yes"})
    assert r.status_code == 403
    assert fake.calls == []


@pytest.mark.parametrize(("path", "body"), [m for m in MUTATIONS if m[0] != "/api/chat"])
def test_mutations_need_operator(client, fake, path, body):
    r = client.post(path, json=body, headers=AS_VIEWER | CSRF)
    assert r.status_code == 403
    assert r.json()["error"] == "operator role required"
    assert fake.calls == []


def test_viewer_can_chat_and_read(client, fake):
    r = client.post("/api/chat", json={"outlet_id": "OUT-001", "message": "hi"}, headers=AS_VIEWER | CSRF)
    assert r.status_code == 200
    assert fake.find("POST", "agents", "/chat")[0].headers["X-AFN-Role"] == "viewer"
    assert client.get("/api/approvals", headers=AS_VIEWER).status_code == 200


def test_selftest_needs_operator(client):
    assert client.get("/api/selftest", headers=AS_VIEWER).status_code == 403


# ---------------------------------------------------------------- forwarded identity
def test_client_afn_headers_are_never_forwarded(client, fake):
    spoof = {"X-AFN-Key": "stolen", "X-AFN-User": "ceo@contoso.com", "X-AFN-Role": "operator"}
    client.get("/api/world", headers=AS_VIEWER | spoof)
    client.post("/api/chat", json={"outlet_id": "OUT-001", "message": "hi"}, headers=AS_VIEWER | spoof | CSRF)
    assert len(fake.calls) == 2
    for call in fake.calls:
        assert call.headers["X-AFN-Key"] == "web-secret"
        assert call.headers["X-AFN-User"] == VIEWER
        assert call.headers["X-AFN-Role"] == "viewer"
        assert "x-ms-client-principal-name" not in call.headers
        assert "x-afn-csrf" not in call.headers


def test_operator_identity_forwarded(client, fake):
    client.post("/api/approvals/APR-7", json={"decision": "reject", "note": "weak"}, headers=AS_OPERATOR | CSRF)
    (call,) = fake.find("POST", "core", "/approvals/APR-7")
    assert call.headers["X-AFN-User"] == OPERATOR
    assert call.headers["X-AFN-Role"] == "operator"
    assert fake.body(call) == {"decision": "reject", "note": "weak"}


# ---------------------------------------------------------------- chat limits
def test_chat_rate_limit_per_user(client, fake, monkeypatch):
    body = {"outlet_id": "OUT-001", "message": "hi"}
    for _ in range(web.chat_limiter.limit):
        assert client.post("/api/chat", json=body, headers=AS_VIEWER | CSRF).status_code == 200
    r = client.post("/api/chat", json=body, headers=AS_VIEWER | CSRF)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1
    assert r.json()["status"] == 429
    # Another user is not affected.
    assert client.post("/api/chat", json=body, headers=AS_OPERATOR | CSRF).status_code == 200
    assert len(fake.find("POST", "agents", "/chat")) == web.chat_limiter.limit + 1


def test_chat_message_length(client, fake):
    r = client.post("/api/chat", json={"outlet_id": "OUT-001", "message": "x" * 2001}, headers=AS_VIEWER | CSRF)
    assert r.status_code == 422
    assert r.json()["error"].startswith("invalid request")
    assert fake.calls == []


def test_body_size_limit(client, fake):
    r = client.post(
        "/api/studio/scenario/parse",
        content=b"{" + b" " * 70_000 + b"}",
        headers=AS_OPERATOR | CSRF | {"content-type": "application/json"},
    )
    assert r.status_code == 413
    assert fake.calls == []


# ---------------------------------------------------------------- headers and static
@pytest.fixture
def static_dir(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html><title>control</title>")
    (tmp_path / "studio.html").write_text("<!doctype html><title>studio</title>")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    monkeypatch.setattr(web, "STATIC", tmp_path)
    return tmp_path


def test_security_headers_on_html(client, static_dir):
    r = client.get("/", headers=AS_VIEWER)
    assert r.status_code == 200
    assert "control" in r.text
    csp = r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp
    assert "style-src 'self' 'unsafe-inline'" in csp
    assert "script-src 'self'" in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert r.headers["x-frame-options"] == "DENY"
    assert "studio" in client.get("/studio").text
    assert "studio" in client.get("/studio/live").text
    assert "control" in client.get("/liquidity?date=2026-11-30").text
    assert client.get("/favicon.svg").text == "<svg/>"


def test_api_responses_not_cached_and_unknown_api_is_json_404(client, static_dir):
    r = client.get("/api/world", headers=AS_VIEWER)
    assert r.headers["cache-control"] == "no-store"
    r = client.get("/api/nope", headers=AS_VIEWER)
    assert r.status_code == 404
    assert r.json() == {"error": "not found", "status": 404}


def test_healthz_is_public_and_trimmed(client, fake):
    fake.set(
        "GET",
        "core",
        "/healthz",
        body={
            "status": "ok",
            "store": "sql",
            "store_ok": True,
            "store_error": "Server=tcp:secret.database.windows.net",
        },
    )
    fake.set("GET", "agents", "/healthz", body={"status": "ok", "brain": "foundry", "models": ["a"]})
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["core"] == {"ok": True, "status": "ok", "store": "sql", "store_ok": True}
    assert body["agents"] == {"ok": True, "status": "ok", "brain": "foundry"}
    assert "secret" not in r.text
    for call in fake.calls:
        assert "X-AFN-Key" not in call.headers


def test_healthz_reports_unreachable_backends(client, fake):
    import httpx

    fake.fail("GET", "core", "/healthz", httpx.ConnectError)
    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["core"] == {"ok": False}
