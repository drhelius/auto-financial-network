import json

import httpx
import pytest
from afn_web import main as web
from fastapi.testclient import TestClient

CORE = "http://core.test"
AGENTS = "http://agents.test"
OPERATOR = "Op@Contoso.com"
VIEWER = "viewer@contoso.com"
AS_OPERATOR = {"x-ms-client-principal-name": OPERATOR}
AS_VIEWER = {"x-ms-client-principal-name": VIEWER}
CSRF = {"X-AFN-CSRF": "1"}


class _Stream(httpx.AsyncByteStream):
    """Unread body in small chunks, like a real network response (bytes content would be pre-read)."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    async def __aiter__(self):
        for i in range(0, len(self.data), 256):
            yield self.data[i : i + 256]


class FakeBackends:
    """Records every request from the BFF and answers from a route table keyed by (METHOD, service, path)."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.routes: dict[tuple[str, str, str], object] = {}

    def set(self, method: str, service: str, path: str, status: int = 200, body=None, **kw) -> None:
        self.routes[(method, service, path)] = (status, body, kw)

    def fail(self, method: str, service: str, path: str, exc: type[Exception]) -> None:
        self.routes[(method, service, path)] = exc

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        service = "core" if request.url.host == "core.test" else "agents"
        route = self.routes.get((request.method, service, request.url.path))
        if isinstance(route, type) and issubclass(route, Exception):
            raise route("simulated failure", request=request)
        if route is None:
            return httpx.Response(200, json={"service": service, "path": request.url.path, "method": request.method})
        status, body, kw = route
        if "content" in kw:
            return httpx.Response(status, stream=_Stream(kw["content"]), headers=kw.get("headers"))
        return httpx.Response(status, json=body, headers=kw.get("headers"))

    def find(self, method: str, service: str, path: str) -> list[httpx.Request]:
        host = "core.test" if service == "core" else "agents.test"
        return [c for c in self.calls if c.method == method and c.url.host == host and c.url.path == path]

    def body(self, request: httpx.Request) -> dict:
        return json.loads(request.content or b"null")


@pytest.fixture
def fake(monkeypatch) -> FakeBackends:
    monkeypatch.setenv("AFN_CORE_URL", CORE)
    monkeypatch.setenv("AFN_AGENTS_URL", AGENTS)
    monkeypatch.setenv("AFN_KEY_WEB", "web-secret")
    monkeypatch.setenv("AFN_OPERATORS", "op@contoso.com, other@contoso.com")
    monkeypatch.setenv("REQUIRE_EASY_AUTH", "true")
    monkeypatch.setenv("AFN_MODELS_AVAILABLE", "gpt-6.1-sol,gpt-6-luna")
    for var in ("CONTAINER_APP_NAME", "WEBSITE_AUTH_ENABLED", "AFN_MODEL_REASONING", "AFN_MODEL_VOLUME"):
        monkeypatch.delenv(var, raising=False)
    web.chat_limiter.reset()
    return FakeBackends()


@pytest.fixture
def client(fake: FakeBackends):
    web.app.state.transport = httpx.MockTransport(fake.handler)
    with TestClient(web.app, raise_server_exceptions=False) as c:
        yield c
    web.app.state.transport = None
