# Operations

## Deploy

Prerequisites: an Azure subscription with quota for `gpt-6.1-sol` (200K TPM) and `gpt-6-luna` (300K TPM) in Sweden
Central, the Azure CLI and the Azure Developer CLI (1.39 or later). No local Docker: images build in Azure Container
Registry.

```sh
az login
azd up
```

About ten minutes. The pre-provision hook checks quota, registers resource providers, names you as operator
(`AFN_OPERATORS`) and creates the Microsoft Entra app registration for sign-in (`SKIP_EASY_AUTH=true` to skip it).
It deploys:

| Resource | Purpose |
|---|---|
| Container Apps environment (VNet) | `web` (external), `agents` and `core` (internal), one replica each |
| Microsoft Foundry account and project | `gpt-6.1-sol`, `gpt-6-luna` and, for the bake-off, `gpt-5.4-mini`, `gpt-6.2-sol`; six prompt agents registered by the agents app |
| Azure SQL (private endpoint, Entra-only) | Decisions, approvals, frames and the `afn.audit` ledger table |
| Log Analytics + Application Insights | Logs, traces, metrics; connected to the Foundry project |
| Container Registry, managed identities | Image pulls, SQL and Foundry access without passwords |

Settings: `azd env set AFN_OPERATORS a@x.com,b@x.com` (operators), `AFN_REASONING_CAPACITY`, `AFN_VOLUME_CAPACITY`,
`AFN_DEPLOY_BAKEOFF_MODELS=false`, `AFN_SQL_SKU`.

## Run the demo

Open `https://<web>/studio` (operators only):

1. **Pre-flight**: core, agents and models answer.
2. **Start** the live payday (Friday 27 November) at 1×, or **run fast to 09:45** and pause.
3. Drive it with **cues**: payday rush in Kisumu, a fraud ring near Nairobi, a Swahili WhatsApp message, a KYC wave,
   a prompt injection, a network outage.
4. Approve the fraud suspension on the **Fraud** page; the STR draft appears on **Reports**.
5. **Model outage** drill, then the **kill switch**.
6. **Replay recorded day** plays the payday recorded by the evidence run, if live models are not wanted.

`docs/DEMO.md` has the 15-minute script.

## Run it on a laptop

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e src/shared -r src/core/requirements.txt -r src/agents/requirements.txt -r src/web/requirements.txt
scripts/dev.sh
```

`http://localhost:8000` (Control Center) and `/studio`. Core uses SQLite in `.local/`. Without
`AZURE_AI_PROJECT_ENDPOINT` the agents decide with rules and say so; with it (and `az login`) they use Foundry.

## Evidence and evaluations

```sh
python scripts/evidence.py --core http://localhost:8001   # 61 days, three lanes → evidence/
python scripts/evals.py --models gpt-6.1-sol,gpt-6-luna,gpt-5.4-mini   # → evidence/evals.json
```

The evidence run takes about two hours with models (a few minutes with rules). Commit `evidence/` to update the
Twin and Trust pages and the numbers in the README.

## Observe

Application Insights receives one trace per decision: `agent.<name>` with `model.<spec>` (tokens, attempt) and
`tool.<name>` (verdict) children. Useful queries:

```kusto
dependencies | where name startswith "model." | summarize calls=count(), p95=percentile(duration, 95) by name
dependencies | where name startswith "tool." | summarize count() by name, tostring(customDimensions["afn.verdict"])
requests | where name startswith "agent." | summarize fallbacks=countif(customDimensions["afn.fallback"] == "True") by name
```

Container logs: `az containerapp logs show -n <app> -g rg-afn --tail 50`.

## Runbook

| Situation | Action |
|---|---|
| A model misbehaves | Studio → lower that agent's autonomy (L0 = shadow), or turn on the model outage drill to run on rules |
| Anything looks wrong | Studio → kill switch: every action is refused, the network keeps running on today's process |
| Prompt agents show as not registered | They retry every minute; calls meanwhile send the same instructions inline |
| SQL connection errors at start | Serverless resume or private DNS; core retries with back-off |
| A live run was lost on restart | Start it again from the Studio; recorded runs and audit entries are kept |

## Cost

Idle: Container Apps (three small replicas), Azure SQL S1 and the registry, roughly USD 3–4 a day. Models are pay per
token: the simulated payday cost USD 0.17 in model calls and the whole 61-day evidence run USD 1.98, at list prices
([evidence/evidence.json](../evidence/evidence.json)).
Remove everything with `azd down --purge`.
