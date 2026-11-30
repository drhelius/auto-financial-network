# Operations

How to deploy, run, observe, pay for and tear down AFN.

## 1. Prerequisites

| Item | Notes |
|---|---|
| Azure subscription | Owner (role assignments are created) |
| Entra permissions | Create an app registration (Easy Auth); otherwise set `SKIP_EASY_AUTH=true` (no sign-in, demo only) |
| Azure CLI | Signed in: `az login` |
| Azure Developer CLI 1.39+ | Signed in: `azd auth login` |
| git | Clone the repository |
| Shell | POSIX `sh` for hooks: Linux, macOS, WSL or Azure Cloud Shell |
| Model quota | GlobalStandard in the target region: `gpt-6.1-sol` 200K TPM, `gpt-6-luna` 300K TPM (checked by the preprovision hook) |

## 2. Deploy

```bash
git clone <this repository> && cd auto-financial-network
azd auth login && az login
azd up            # environment name, subscription; region defaults to swedencentral
```

Optional settings before `azd up` (`azd env set NAME value`):

| Setting | Default | Effect |
|---|---|---|
| `AZURE_LOCATION` | `swedencentral` | Region for all resources |
| `AZURE_RESOURCE_GROUP` | `rg-auto-financial-network` | Resource group |
| `AFN_OPERATORS` | Signed-in UPN | Comma-separated UPNs allowed to use the Studio and approve |
| `AFN_REASONING_CAPACITY` / `AFN_VOLUME_CAPACITY` | 200 / 300 | Deployment capacity (K TPM) of `gpt-6.1-sol` / `gpt-6-luna` |
| `AFN_DEPLOY_BAKEOFF_MODELS` | `false` | Also deploy `gpt-5.4-mini` and `gpt-6.2-sol` for the bake-off |
| `AFN_SQL_SKU` | `S1` | Azure SQL database SKU |
| `SKIP_EASY_AUTH` | `false` | Skip the app registration and sign-in |

### Hooks

| Hook | Does |
|---|---|
| `preprovision` | Checks az and azd versions and sign-in; registers resource providers; checks model quota (warns); sets `AFN_OPERATORS`; creates the Entra app registration and client secret for Easy Auth if missing |
| `postprovision` | Sets the app registration redirect URI to `https://<web FQDN>/.auth/login/aad/callback` |
| `postdeploy` | Waits for `web` `/healthz` (up to 10 minutes) and prints the Control Center and Studio URLs |

### What gets created

| Resource | SKU / setting |
|---|---|
| Resource group | `rg-auto-financial-network` |
| Log Analytics workspace + Application Insights | PerGB2018, 30-day retention; workspace-based |
| Container Registry | Basic, admin disabled |
| VNet | `10.40.0.0/16`; `snet-apps` /23 (delegated), `snet-private-endpoints` /24 |
| Container Apps environment | Consumption workload profile, VNet-integrated |
| Container apps `web`, `agents`, `core` | 0.5/1, 1/2, 1/2 vCPU/GiB; min replicas 1; `web` with Easy Auth |
| User-assigned identities | `id-core` (SQL admin, AcrPull), `id-apps` (AcrPull, Foundry roles) |
| Azure SQL server + database | Entra-only, public access disabled, Standard S1 |
| Private endpoint + private DNS zone | `privatelink.database.windows.net` |
| Foundry account (AIServices) + project `afn` | Local auth disabled; App Insights connection |
| Model deployments | `gpt-6.1-sol`, `gpt-6-luna` GlobalStandard (+ bake-off models if enabled) |
| Role assignments | Foundry roles for `id-apps` and the deployer; AcrPull |
| Entra app registration | Created by the hook (outside the resource group) |

### Timings

| Step | Duration |
|---|---|
| First `azd up` (provision + build + deploy) | 8 min 47 s from a clean clone (provisioning 5 min 24 s, deploy 3 min 15 s), resource providers already registered |
| Re-run of `azd up` without changes | 7 min 48 s (provisioning 5 min 14 s, deploy 2 min 27 s); data in Azure SQL is kept |
| First-start seeding (60-day backfill + reference day import) | About 40 s on Azure SQL (12-18 s on local SQLite) |
| `azd down --purge` | 28 min (most of it deleting the Container Apps environment) |

## 3. First start

On its first start `core` creates the SQL schema, backfills 60 days of history (seed 42; AFN off on days 1-20, shadow
21-30, live from 31) with the rules brain, and imports the committed reference featured day ("Payday Friday") as day
61. No model calls are needed, so the Control Center is meaningful minutes after deploy. `agents` registers the
Foundry prompt agents.

The stored data carries a version (`DATA_VERSION` in `src/core/afn_core/config.py`). When a deployment changes the
simulation, the new version is bumped and `core` regenerates the synthetic history on its next start; live and
featured days recorded with the old version are replaced.

## 4. Using the Studio (`/studio`, operators)

| Page | Use |
|---|---|
| Calendar | Days with kind, brain and status; open any day in the Control Center |
| Backfill | Re-generate history (days, seed, outlets, go-live and shadow days); reset the world (confirmation) |
| New featured day | Scenario preset, seed, model and autonomy per agent, approval mode (simulated officer or human); progress and cost so far |
| Live | Start, pause, stop a paced live day; pace; inject events or describe them in plain English (scenario builder); pending approvals |
| Controls | Kill switch, autonomy levels, simulate model outage |
| Evaluations | Run the evaluation datasets; view results |
| Self-test | See below |

### Self-test

Runs from the Studio and checks: three apps healthy; SQL reachable through the private endpoint; a model ping per
deployment; gateway probes (kill switch, scope, limit, approval); invariants; audit chain verification. All green is
the definition of a working deployment.

## 5. Observability

| Where | What |
|---|---|
| Control Center Trust page | Scorecard, cost per outcome, transactions per model call, evaluations, fairness, invariants, audit verification |
| Decision drawer | Per decision: input summary, options, rationale, citations, tool calls with verdicts, span waterfall, tokens, cost, trace ID |
| Application Insights | OpenTelemetry from the three apps: requests, spans `agent.decide`, `tool.<name>`, `gateway.<tool>`, logs |
| Foundry portal | Prompt agents and their versions; model traces through the project App Insights connection |
| Log Analytics | Container console and system logs |

Span attributes on `agent.decide`: `agent`, `role`, `model`, `brain`, `tokens_in`, `tokens_out`, `cost_usd`,
`latency_ms`, `degraded`, `decision_id`. Tool spans carry `agent`, `tool`, `verdict` and `rule_id`.

### KQL samples (Application Insights, Logs)

Decisions, latency and cost per agent:

```kusto
dependencies
| where timestamp > ago(1d) and name == "agent.decide"
| extend agent = tostring(customDimensions.agent), model = tostring(customDimensions.model),
         cost = todouble(customDimensions.cost_usd), degraded = tostring(customDimensions.degraded) == "True"
| summarize decisions = count(), p50_ms = percentile(duration, 50), p95_ms = percentile(duration, 95),
            cost_usd = round(sum(cost), 4), degraded_share = round(avg(iff(degraded, 1.0, 0.0)), 3) by agent, model
| order by cost_usd desc
```

Gateway denials by rule:

```kusto
dependencies
| where timestamp > ago(1d) and (name startswith "gateway." or name startswith "tool.")
| extend verdict = tostring(customDimensions.verdict), rule = tostring(customDimensions.rule_id),
         agent = tostring(customDimensions.agent)
| where verdict == "denied"
| summarize denials = count() by rule, agent
| order by denials desc
```

Errors and warnings per app:

```kusto
traces
| where timestamp > ago(1h) and severityLevel >= 2
| summarize count() by cloud_RoleName, severityLevel, bin(timestamp, 5m)
```

Container restarts (Log Analytics workspace):

```kusto
ContainerAppSystemLogs_CL
| where TimeGenerated > ago(1d) and Reason_s in ("BackOff", "ContainerTerminated", "ProbeFailed")
| project TimeGenerated, ContainerAppName_s, Reason_s, Log_s
```

## 6. Cost model

Estimated from Azure list prices for Sweden Central (pay-as-you-go, USD), retrieved from the Azure Retail Prices API
on 30 Nov 2026. These are **estimates**; model costs below are measured.

| Resource | Unit price | Basis | USD per day |
|---|---|---|---|
| Container Apps (3 apps, 2.5 vCPU, 5 GiB, min replicas 1) | Active vCPU 0.000024/s; idle vCPU 0.000003/s; memory 0.000003/GiB-s | Idle all day ... active all day | 1.94 ... 6.48 |
| Azure SQL Database Standard S1 | 0.9677/day | Always on | 0.97 |
| Container Registry Basic | 0.1666/day (+ 0.10/GB-month over 10 GB) | Always on | 0.17 |
| Log Analytics (App Insights data) | 2.99/GB ingested (5 GB/month per billing account included); retention 30 days included | 0.2-0.5 GB/day assumed | 0.60-1.50 |
| Private endpoint | About 0.01/hour + 0.01/GB processed | Pricing page | 0.24 |
| Private DNS zone | 0.50/zone-month | 1 zone | 0.02 |
| VNet, managed identities, Container Apps environment (Consumption only) | No charge | | 0 |
| **Infrastructure total** | | Idle ... active | **≈ 3.9 ... 9.4** |
| Foundry model tokens | gpt-6.1-sol 2.00 / 0.10 / 10.00; gpt-6-luna 0.20 / 0.02 / 1.20 per 1M tokens (input / cached / output) | Per featured day (estimate USD 1-3); per live hour (estimate under USD 1) | Measured: USD 0.57 for the reference day |

Notes:

- Container Apps "idle" rates apply when a replica uses almost no CPU and serves no requests; the Control Center polls
  every 1-2 s while open, so `web` is active while someone watches. The monthly free grant (180,000 vCPU-s and
  360,000 GiB-s per subscription) is not deducted.
- History days use the rules brain, so backfill and the reference day import have no model cost.
- About USD 120 a month if left running idle. Run `azd down --purge` after use.
- Cost per outcome (per avoided float-out, fraud case, onboarding decision, resolved contact, report) is measured from
  DecisionRecords and shown on the Trust page. Reference day: USD 0.0002 per avoided float-out, 0.022 per decided
  fraud case, 0.0003 per onboarding decision, 0.0005 per resolved contact, 0.009 per verified report
  ([AGENTS.md](AGENTS.md#7-model-choice)).

Sources: [Container Apps pricing](https://azure.microsoft.com/pricing/details/container-apps/),
[Azure SQL Database pricing](https://azure.microsoft.com/pricing/details/azure-sql-database/single/),
[Container Registry pricing](https://azure.microsoft.com/pricing/details/container-registry/),
[Azure Monitor pricing](https://azure.microsoft.com/pricing/details/monitor/),
[Private Link pricing](https://azure.microsoft.com/pricing/details/private-link/),
[Azure DNS pricing](https://azure.microsoft.com/pricing/details/dns/),
[Azure OpenAI in Foundry Models pricing](https://azure.microsoft.com/pricing/details/cognitive-services/openai-service/),
[Azure Retail Prices API](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices);
model prices stored in `config/prices.json`.

## 7. Runbook

| Situation | Action |
|---|---|
| An agent behaves unexpectedly | Studio, Controls: **kill switch** on. Every agent tool call is denied (`KILL_SWITCH`) and audited; the day keeps ticking. Investigate in the decision drawer and traces; lower that agent's autonomy; release the kill switch |
| Model outage, throttling (429) or timeouts | Decisions fall back to the rules brain and are marked `degraded`; a banner shows it. Check the deployments and quota in the Foundry portal; raise capacity (`AFN_REASONING_CAPACITY`, `AFN_VOLUME_CAPACITY`) and run `azd provision`. Rehearse with Studio "simulate model outage" |
| Day shows `interrupted` (agents restarted) | Studio, Calendar: resume from the last completed tick, or stop the day (closed, partial) |
| SQL unavailable | `core` returns 503 and agents pause; check the database and private endpoint health; the day continues when SQL returns |
| Approvals pile up | Studio, Live: decide pending approvals; or switch the featured day's approval mode to simulated officer (never for live days) |
| Need a clean world | Studio, Backfill: reset (confirmation), then backfill; the reference day is re-imported |
| Self-test red | Follow the failing check: app health (revision logs), SQL (private endpoint, `id-core` admin), models (deployment, roles of `id-apps`), gateway probes (control state) |
| Sign-in loop or 401 | Check the app registration redirect URI (re-run `azd hooks run postprovision`) and that the user is in the tenant |

## 8. Teardown

```bash
azd down --purge                                          # deletes the resource group and purges the Foundry account
az ad app delete --id "$(azd env get-value AUTH_CLIENT_ID)"   # app registration created by the hook
```

Deleting the Container Apps environment can take over 20 minutes.

## 9. Local development

```bash
scripts/dev.sh   # core :8101, agents :8102, web :8100, Vite :5173
```

Defaults: `AFN_STORE=sqlite` (file under `.local/`) and `AFN_BRAIN=rules`, so no Azure is needed. With
`AFN_BRAIN=foundry` the agents call the deployed models using `az login` (endpoint taken from the azd environment).
Control Center: `http://localhost:5173/`; Studio: `http://localhost:5173/studio.html`.
