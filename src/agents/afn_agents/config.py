"""Runtime settings, model routing and token prices."""

import json
import os
from functools import lru_cache
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parent
# src/agents/afn_agents -> repo root (local development); containers use /app/<dir>.
_REPO_DIR = _PKG_DIR.parents[min(2, len(_PKG_DIR.parents) - 1)]


def _dir(env: str, container: str, local: Path) -> Path:
    if value := os.environ.get(env):
        return Path(value)
    return Path(container) if Path(container).exists() else local


def prompts_dir() -> Path:
    return _dir("AFN_PROMPTS_DIR", "/app/prompts", _PKG_DIR.parent / "prompts")


def evals_dir() -> Path:
    return _dir("AFN_EVALS_DIR", "/app/evals", _REPO_DIR / "evals")


def config_dir() -> Path:
    return _dir("AFN_CONFIG_DIR", "/app/config", _REPO_DIR / "config")


def core_url() -> str:
    return os.environ.get("AFN_CORE_URL", "http://localhost:8101").rstrip("/")


def project_endpoint() -> str:
    return os.environ.get("AZURE_AI_PROJECT_ENDPOINT", "")


def brain_env() -> str:
    return "rules" if os.environ.get("AFN_BRAIN", "foundry").lower() == "rules" else "foundry"


def model_reasoning() -> str:
    return os.environ.get("AFN_MODEL_REASONING", "gpt-6.1-sol")


def model_volume() -> str:
    return os.environ.get("AFN_MODEL_VOLUME", "gpt-6-luna")


def models_available() -> list[str]:
    return [m.strip() for m in os.environ.get("AFN_MODELS_AVAILABLE", "").split(",") if m.strip()]


# Prompt agent -> model tier (DESIGN section 6)
TIER: dict[str, str] = {
    "liquidity": "reasoning",
    "fraud_investigator": "reasoning",
    "fraud_challenger": "reasoning",
    "kyc": "volume",
    "support": "volume",
    "reporting": "reasoning",
    "scenario_builder": "volume",
}

# Prompt agent -> gateway agent (whose key and model override apply)
GATEWAY_AGENT: dict[str, str] = {
    "liquidity": "liquidity",
    "fraud_investigator": "fraud",
    "fraud_challenger": "fraud",
    "kyc": "kyc",
    "support": "support",
    "reporting": "reporting",
    "scenario_builder": "support",
}


def default_model(spec: str) -> str:
    return model_reasoning() if TIER.get(spec) == "reasoning" else model_volume()


@lru_cache(maxsize=1)
def prices() -> dict[str, dict[str, float]]:
    try:
        return json.loads((config_dir() / "prices.json").read_text())["models"]
    except (OSError, ValueError, KeyError):
        return {}


def cost_usd(model: str | None, tokens_in: int, tokens_out: int, cached: int = 0) -> float:
    p = prices().get(model or "")
    if not p:
        return 0.0
    cached = min(cached, tokens_in)
    usd = (tokens_in - cached) * p.get("input", 0) + cached * p.get("cached_input", 0) + tokens_out * p.get("output", 0)
    return round(usd / 1_000_000, 6)
