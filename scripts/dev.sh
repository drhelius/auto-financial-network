#!/usr/bin/env bash
# Local development: core :8101, agents :8102, web :8100, Vite control/studio :5173.
# AFN_STORE=sqlite and AFN_BRAIN=rules need no Azure. AFN_BRAIN=foundry needs `az login` plus
# AZURE_AI_PROJECT_ENDPOINT (taken from the azd environment when available).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
[ -d .venv ] || python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements-dev.txt

export AFN_STORE=${AFN_STORE:-sqlite}
export AFN_SQLITE_PATH=${AFN_SQLITE_PATH:-$ROOT/.local/afn.sqlite}
export AFN_BRAIN=${AFN_BRAIN:-rules}
export AFN_CORE_URL=http://localhost:8101
export AFN_AGENTS_URL=http://localhost:8102
export AFN_OPERATORS=${AFN_OPERATORS:-dev@localhost}
for a in WEB LIQUIDITY FRAUD KYC SUPPORT REPORTING; do export "AFN_KEY_$a=${a,,}-dev-key"; done
if [ "$AFN_BRAIN" = foundry ] && [ -z "${AZURE_AI_PROJECT_ENDPOINT:-}" ] && command -v azd >/dev/null; then
  if v=$(azd env get-value AZURE_AI_PROJECT_ENDPOINT 2>/dev/null); then export AZURE_AI_PROJECT_ENDPOINT=$v; fi
  if v=$(azd env get-value AFN_MODELS_AVAILABLE 2>/dev/null); then export AFN_MODELS_AVAILABLE=$v; fi
fi
export AFN_MODEL_REASONING=${AFN_MODEL_REASONING:-gpt-6.1-sol}
export AFN_MODEL_VOLUME=${AFN_MODEL_VOLUME:-gpt-6-luna}
export AFN_MODELS_AVAILABLE=${AFN_MODELS_AVAILABLE:-gpt-6.1-sol,gpt-6-luna}
mkdir -p .local

export PYTHONPATH=$ROOT/src/shared
pids=()
(cd src/core && AFN_SERVICE=core uvicorn afn_core.main:app --port 8101 --reload) & pids+=($!)
(cd src/agents && AFN_SERVICE=agents uvicorn afn_agents.main:app --port 8102 --reload) & pids+=($!)
(cd src/web && AFN_SERVICE=web uvicorn afn_web.main:app --port 8100 --reload) & pids+=($!)
(cd src/web/console && { [ -d node_modules ] || npm ci; } && AFN_WEB_URL=http://localhost:8100 npx vite --port 5173) &
pids+=($!)
trap 'kill "${pids[@]}" 2>/dev/null' EXIT INT TERM
echo "Control Center http://localhost:5173/   Studio http://localhost:5173/studio.html"
wait
