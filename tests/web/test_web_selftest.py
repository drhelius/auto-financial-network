import httpx

from .conftest import AS_OPERATOR

CORE_HEALTH = {"service": "core", "status": "ok", "store": "sql", "store_ok": True}
AGENTS_HEALTH = {"service": "agents", "status": "ok", "brain": "foundry"}
CORE_PROBES = {
    "ok": True,
    "checks": [
        {"name": "gateway: kill switch", "ok": True, "detail": "denied KILL_SWITCH"},
        {"name": "audit verify", "ok": True, "detail": "1200 entries"},
    ],
}
MODELS = {
    "ok": True,
    "models": [
        {"model": "gpt-6.1-sol", "ok": True, "latency_ms": 812},
        {"model": "gpt-6-luna", "ok": True, "latency_ms": 301},
    ],
}


def _healthy(fake) -> None:
    fake.set("GET", "core", "/healthz", body=CORE_HEALTH)
    fake.set("GET", "agents", "/healthz", body=AGENTS_HEALTH)
    fake.set("POST", "core", "/selftest", body=CORE_PROBES)
    fake.set("POST", "agents", "/selftest/models", body=MODELS)


def _checks(body: dict) -> dict:
    return {c["name"]: c for c in body["checks"]}


def test_selftest_all_green(client, fake):
    _healthy(fake)
    body = client.get("/api/selftest", headers=AS_OPERATOR).json()
    assert body["ok"] is True
    checks = _checks(body)
    assert list(checks)[:4] == ["web", "core", "store", "agents"]
    assert checks["store"]["detail"] == "SQL reachable via private endpoint"
    assert checks["gateway: kill switch"]["ok"] is True
    assert checks["model gpt-6.1-sol"]["detail"] == "812 ms"
    assert all(set(c) == {"name", "ok", "detail"} for c in body["checks"])
    probes = fake.find("POST", "core", "/selftest") + fake.find("POST", "agents", "/selftest/models")
    assert all(p.headers["X-AFN-Key"] == "web-secret" for p in probes)


def test_selftest_sqlite_store_is_ok_locally(client, fake):
    _healthy(fake)
    fake.set("GET", "core", "/healthz", body=CORE_HEALTH | {"store": "sqlite"})
    checks = _checks(client.get("/api/selftest", headers=AS_OPERATOR).json())
    assert checks["store"]["ok"] is True
    assert "sqlite" in checks["store"]["detail"]


def test_selftest_failures_are_reported(client, fake):
    _healthy(fake)
    fake.set("GET", "core", "/healthz", body=CORE_HEALTH | {"store": "initialising", "store_ok": False})
    fake.set(
        "POST",
        "agents",
        "/selftest/models",
        body={
            "ok": False,
            "models": [
                {"model": "gpt-6.1-sol", "ok": True, "latency_ms": 900},
                {"model": "gpt-6-luna", "ok": False, "error": "DeploymentNotFound"},
            ],
        },
    )
    body = client.get("/api/selftest", headers=AS_OPERATOR).json()
    assert body["ok"] is False
    checks = _checks(body)
    assert checks["store"]["ok"] is False
    assert checks["model gpt-6-luna"] == {"name": "model gpt-6-luna", "ok": False, "detail": "DeploymentNotFound"}
    assert checks["model gpt-6.1-sol"]["ok"] is True


def test_selftest_unreachable_agents(client, fake):
    _healthy(fake)
    fake.fail("GET", "agents", "/healthz", httpx.ConnectError)
    fake.fail("POST", "agents", "/selftest/models", httpx.ConnectError)
    body = client.get("/api/selftest", headers=AS_OPERATOR).json()
    assert body["ok"] is False
    checks = _checks(body)
    assert checks["agents"] == {"name": "agents", "ok": False, "detail": "unreachable"}
    assert checks["model ping"] == {"name": "model ping", "ok": False, "detail": "agents unreachable"}
    assert checks["core"]["ok"] is True


def test_selftest_core_probe_error(client, fake):
    _healthy(fake)
    fake.set("POST", "core", "/selftest", status=500, body={"detail": "boom"})
    checks = _checks(client.get("/api/selftest", headers=AS_OPERATOR).json())
    assert checks["core probes"] == {"name": "core probes", "ok": False, "detail": "core error (500)"}
