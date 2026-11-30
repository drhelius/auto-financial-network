import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from agents_fakes import KEYS  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    for k, v in KEYS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AZURE_AI_PROJECT_ENDPOINT", raising=False)
    monkeypatch.delenv("APPLICATIONINSIGHTS_CONNECTION_STRING", raising=False)
    monkeypatch.setenv("AFN_EVALS_DIR", str(tmp_path / "evals"))
    monkeypatch.setenv("AFN_MODEL_REASONING", "gpt-6.1-sol")
    monkeypatch.setenv("AFN_MODEL_VOLUME", "gpt-6-luna")
    monkeypatch.setenv("AFN_BRAIN", "rules")
    yield


@pytest.fixture(scope="session", autouse=True)
def _tracing():
    from afn_agents.foundry import setup_tracing

    setup_tracing()


@pytest.fixture
def web_headers():
    return {"X-AFN-Key": KEYS["AFN_KEY_WEB"], "X-AFN-User": "tester", "X-AFN-Role": "operator"}
