#!/bin/sh
# Run core, agents and web on this machine. Agents use Foundry when AZURE_AI_PROJECT_ENDPOINT is set, rules otherwise.
set -eu
cd "$(dirname "$0")/.."
[ -d src/web/ui/dist ] || (cd src/web/ui && npm ci --no-audit --no-fund && npm run build)
mkdir -p .local
PYTHONPATH=src/shared:src/core uvicorn afn_core.main:app --port 8001 > .local/core.log 2>&1 &
PYTHONPATH=src/shared:src/agents uvicorn afn_agents.main:app --port 8002 > .local/agents.log 2>&1 &
AFN_DEV_USER="${AFN_DEV_USER:-dev}" PYTHONPATH=src/web uvicorn afn_web.main:app --port 8000 > .local/web.log 2>&1 &
echo "Control Center: http://localhost:8000   Studio: http://localhost:8000/studio   (logs in .local/)"
wait
