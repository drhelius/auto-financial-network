# Autonomous Financial Network: design and implementation

Status: FINAL v1.1 for implementation (30 Nov 2026). Single source of truth for the rewrite. If code and this document
disagree, fix one of them in the same change. Inspiration: the AFN proposal ("Predict. Act. Govern.") and the
case brief.

## 0. Read this first (lead and subagents)

- **Who builds it.** One lead agent orchestrates; implementation work packages (section 16) run as subagents.
- **Subagent model, mandatory.** Every implementation or fix subagent runs on **Claude Opus 5.5 (copilot)** with
  **medium** reasoning effort. Never use a weaker, smaller or faster model (no Sonnet, Haiku, "mini", "auto" or
  equivalent), not even for small tasks. If that model is unavailable, stop and ask the user. Read-only exploration may
  use the built-in Explore agent.
- **Subagents may not**: deploy (`azd`), `git commit` or `git push`, edit files outside their ownership list, change
  contracts (section 14), or touch `../instructions/` (never committed). They propose contract changes in their report.
- **Non-negotiables.** Synthetic data only. Every agent write goes through the Policy Gateway. Money is computed by
  code, never by a model. Compliance holds suspension authority. Every number shown carries its provenance. Known gaps
  are disclosed. English only. Currency USD.
- **Naming.** Product: **Autonomous Financial Network (AFN)**, tagline "Predict. Act. Govern." Company-agnostic: no
  company name anywhere. Demo world: "a mobile-money network in Kenya" with synthetic towns, outlets and people.
- **Terminology.** Outlet = human cash-in/cash-out agent (a shop). Agent = AI agent. Float = e-float plus physical cash.

## 1. Goal and success criteria

The GitHub repository is the graded artifact (reference implementation with purpose, architecture, setup and known
limitations). Graders deploy it in their own subscription (Owner on the subscription, Global Administrator in Entra ID)
and grade the repository only. The same deployment supports a 20-minute live demo where the author shows only the
Control Center.

| Step | Grader action | Must see |
|---|---|---|
| 1 | Reads the README | What AFN is, value at stake (USD), five agents, screenshots, deploy in 3 commands |
| 2 | `azd auth login && azd up` (or Azure Cloud Shell) | Preflight passes or says exactly what to fix; about 20 minutes |
| 3 | Opens the Control Center, signs in with Entra | 60 days of history already generated, AFN go-live visible in trends, a featured day ready to play |
| 4 | Presses **Play the day** | Self-narrated tour of the five agents, guardrails and results |
| 5 | Opens the **Simulation Studio**, starts **Live** and injects a crisis | Today's operations advancing in near real time with live model decisions; injected events handled by agents |
| 6 | Studio **Self-test** | Pass/fail table: health, store, models, gateway probes, invariants, audit chain |
| 7 | Reads `docs/` | Architecture, trade-offs, threat model, evaluation, operations and cost, known limitations |
| 8 | `azd down --purge` | Everything removed |

Non-goals: realism, scale, real data, real USSD/SMS/WhatsApp gateways, voice, multi-region, production hardening. The
point is to prove the operating model: agents acting autonomously within enforced limits, humans holding authority,
measured outcomes, observable and evaluated AI.

## 2. Decisions

| ID | Decision | Rationale |
|---|---|---|
| D1 | Rewrite from scratch in this repo. Old code only in git history (local tag `p4-checkpoint`) until the final squash. All old docs deleted in phase 0 | Previous build was too heavy to deploy and explain; avoid confusion with old material |
| D2 | Three container apps: `web` (public, Easy Auth), `agents` (internal), `core` (internal) | One real trust boundary between model-driven code and the system of record; the UI holds no agent credentials |
| D3 | **Azure SQL Database with private endpoint** (Entra-only, public access disabled) as the store; Container Apps environment in a VNet | Durable history, approvals and audit; matches tenant policy (data stores must be private) |
| D4 | One simulation engine, three pacings: `instant` (history backfill, rules brain, seconds per day), `batch` (featured day with live agents, as fast as decisions allow), `paced` (live day in near real time with live agents) | Days and months of data, plus a live day, with one code path |
| D5 | Continuous calendar: history days, then featured days, then the live day | Trends, a story day and live operations on the same network |
| D6 | History includes a rollout: AFN off (days 1-20), shadow mode L0 (days 21-30), AFN live (day 31 on) | Shows a realistic adoption path; counterfactual line keeps running |
| D7 | A **reference featured day** recorded by us with live models is committed and imported on first start | Control Center is meaningful minutes after deploy, without model cost; panel fallback |
| D8 | Near real time via REST polling (1-2 s); no SSE, SignalR or Web PubSub | Simpler; enough for operations views |
| D9 | Two front-ends in the `web` app: **Control Center** (`/`, presentation) and **Simulation Studio** (`/studio`, separate Vite entry, operators only) | Presenter shows only the Control Center; graders drive everything from the Studio |
| D10 | Easy Auth (Entra), app registration created by the preprovision hook | Graders have tenant admin; real identity on approvals |
| D11 | All model deployments **GlobalStandard**; gpt-6.1-sol for reasoning, gpt-6-luna for volume; mini and gpt-6.2-sol only in the bake-off | Quality first; pre-generation removed the latency constraint |
| D12 | Foundry prompt agents (visible in the portal); tools executed by our code; Microsoft Agent Framework workflows for the two flagship flows (liquidity, fraud) with human-in-the-loop; plain loops for KYC, support, reporting | Explicit workflows and checkpoints where control matters; simple elsewhere |
| D13 | Approvals during batch generation: simulated officer after N simulated minutes (default, labelled `simulated-officer`) or wait for a human. Live day: always a human | Unattended graders still get a complete day; live approvals are real |
| D14 | English only, USD only | User decision; generic product |
| D15 | azd environment `afn`, resource group `rg-auto-financial-network`, Sweden Central; old `rg-afn` deleted after verification | Clean start |
| D16 | Foundry account and ACR keep public endpoints with Entra-only auth; SQL fully private | Graders need the Foundry portal (agents, traces, evaluations) and azd remote builds; production path: private endpoints and managed VNet |

## 3. Scope

In scope: digital twin with paired baseline and AFN lanes; history backfill, featured days and live day; scenario
injection (surge, fraud ring, super-agent outage, network outage, onboarding wave, attack); five agents; Policy Gateway
with action matrix, approvals, autonomy levels, kill switch and audit; Control Center; Simulation Studio; telemetry and
Foundry tracing; cost per outcome; deterministic invariants; evaluation harness and model bake-off; fairness monitor;
threat model; one-command deploy; self-test.

Out of scope (documented as production path): Event Hubs, Service Bus, API Management, AI Search, Azure Maps, real
channels, real KYC and sanctions providers, regulator submission, multi-region, 200,000-outlet scale.

## 4. Architecture

```mermaid
flowchart LR
  subgraph Users
    P[Presenter / grader<br/>Entra sign-in]
  end
  subgraph VNET[VNet]
    subgraph CAE[Container Apps environment]
      W["web (public, Easy Auth)<br/>Control Center + Studio + BFF"]
      A["agents (internal)<br/>orchestrator + pacer, 5 agents,<br/>Agent Framework workflows, brain"]
      C["core (internal)<br/>twin (baseline + AFN lanes), Policy Gateway,<br/>approvals, audit, invariants, calendar"]
    end
    PE[(Private endpoint)]
  end
  S[("Azure SQL Database<br/>public access disabled<br/>ledger audit table")]
  F[("Microsoft Foundry<br/>5 prompt agents<br/>gpt-6.1-sol, gpt-6-luna")]
  O[("Application Insights<br/>Log Analytics")]
  P --> W
  W -- "officer key + user identity" --> C
  W -- "start day, live chat, scenarios" --> A
  A -- "per-agent keys: observe, tools" --> C
  C --> PE --> S
  A -- "Responses API, managed identity" --> F
  W & A & C -. OpenTelemetry .-> O
```

Event-driven by design: the model is called only when a decision is required (a forecast shortage, a fraud alert, an
application, a contact, a report), never per transaction. The Trust page shows the ratio of transactions to model calls.

### Components

| Component | Owns | Does not |
|---|---|---|
| `core` | World and calendar; engine (both lanes; demand, fraud, contacts, applications from seeded streams); observation APIs scoped per agent; Policy Gateway (only write path); approvals; kill switch; autonomy; audit (hash chain plus SQL ledger table); invariants; KPIs; fairness; history backfill; SQL schema and access | Call models |
| `agents` | Orchestrator and pacer (drives ticks for batch and paced days); five agents; Agent Framework workflows for liquidity and fraud; brain (`foundry` or `rules`); prompt agent registration at startup; scenario builder (natural language to ScenarioSpec); live support chat; telemetry and cost; evaluation runner | Write except through gateway tools; hold state of record |
| `web` | Control Center and Studio (React); BFF that forwards the signed-in user and role; static hosting | Hold agent keys; call tools |

### Trust boundaries

1. Browser to `web`: Entra sign-in. Roles from env `AFN_OPERATORS` (UPNs; deployer added by default): operators use the
   Studio and approve; other signed-in tenant users are read-only.
2. `web` to `core` and `agents`: web key (`X-AFN-Key`) plus forwarded `X-AFN-User` and `X-AFN-Role`. Only this key can
   approve, change controls, inject scenarios or start days.
3. `agents` to `core`: one key per agent, held only by `agents`. The key, not the request body, sets identity and scope.
   Agents cannot approve, change autonomy, flip the kill switch or modify policy.
4. `core` to SQL: user-assigned managed identity of `core` is the SQL Entra admin; no SQL passwords; private endpoint.
5. Model output is untrusted input: it reaches `core` only as a typed tool call, schema-validated and policy-judged.

Production notes (documented): one Entra workload identity per agent instead of keys; Key Vault; private endpoints for
Foundry and ACR; API Management in front of the gateway.

### Time model

- Tick = 15 simulated minutes; operating day 06:00-22:00 = 64 ticks. Overnight settlement resets each outlet to its
  opening float; suspensions, approved outlets and history carry over. A suspended outlet reopens after the seven-day
  compliance review (FRD-4.2). Watches lapse at day end (FRD-3.1); while
  active, a watch caps single cash-outs at the outlet at USD 500.
- Calendar: day 1 starts on a Monday; month-end payday (25th to 1st) and Fridays raise cash-out demand.
- `instant` pacing (history): rules brain only, no model calls; target under 2 s per simulated day for 120 outlets.
- `batch` pacing (featured day): live agents; next tick as soon as the tick's mandatory decisions finish (timeout
  30 s per call, then rules fallback marked `degraded`); target under 10 minutes per day.
- `paced` pacing (live day): live agents; one tick every N seconds (default 10 s, so a day takes about 11 minutes;
  Studio can change it); if decisions are still running the tick waits.
- Only one open day at a time (batch or paced).
- Common random numbers: demand, fraud, contacts and applications come from seeded streams independent of actions, so
  both lanes see the same world.

### Failure domains and scaling path

| Failure | Effect | Behaviour |
|---|---|---|
| Model call fails or times out | One decision missing | Retry once, then rules brain, marked `degraded` in UI and telemetry |
| Foundry unavailable | Day degraded | Day completes rules-only with a banner; history and reference day unaffected |
| `agents` restart during a day | Open day interrupted | Day marked `interrupted`; Studio offers resume from the last completed tick (state in SQL) |
| `core` restart | Brief unavailability | State reloads from SQL |
| SQL unavailable | Writes fail | `core` returns 503; agents pause; UI banner |
| Telemetry backend down | No traces | Best-effort exporter, no user impact |

Scaling path (documented, partly measured): `scripts/bench_engine.py` measures instant-mode throughput at 1,000 and
10,000 outlets (Should). Production: twin partitioned by region, transactions on Event Hubs, commands on Service Bus,
agents as queue-driven workers, gateway stateless over a shared store, API Management in front.

## 5. Azure resources and deployment

| Resource | Notes |
|---|---|
| Log Analytics + Application Insights | Workspace-based |
| Container Registry (Basic) | Admin disabled; azd remote build |
| VNet `10.40.0.0/16`: subnet `cae` (/23, delegated to `Microsoft.App/environments`), subnet `pe` (/24) | |
| Container Apps environment (workload profiles, Consumption), VNet-integrated, external | `web` external ingress; `agents` and `core` internal ingress |
| Three container apps, min replicas 1 | `web` has `authConfigs` (Entra) |
| Two user-assigned identities: `id-core` (SQL Entra admin, AcrPull), `id-apps` (AcrPull, Foundry roles) | Least privilege: only `core` reaches SQL |
| Azure SQL logical server (Entra-only auth, public network access disabled) + database (default Standard S1, param) | Private endpoint in `pe`, private DNS zone `privatelink.database.windows.net` linked to the VNet |
| Foundry account (`AIServices`, `allowProjectManagement`, `disableLocalAuth`) + project | Public endpoint, Entra-only |
| Model deployments GlobalStandard: `gpt-6.1-sol` (cap 200), `gpt-6-luna` (cap 300) | `deployBakeoffModels` (false) adds `gpt-5.4-mini`, `gpt-6.2-sol` |
| App Insights connection on the Foundry project | Traces in the Foundry portal |
| Azure Monitor workbook "AFN operations" | Should |

Keys: Bicep params with `newGuid()` defaults, stored as container app secrets.

Hooks (POSIX `sh`; Linux, macOS, WSL or Azure Cloud Shell):

- `preprovision`: az and azd versions and sign-in; register providers (`Microsoft.App`, `Microsoft.Sql`,
  `Microsoft.Network`, `Microsoft.CognitiveServices`, `Microsoft.ContainerRegistry`, `Microsoft.OperationalInsights`,
  `Microsoft.Insights`, `Microsoft.ManagedIdentity`); check model quota; create the Entra app registration and secret
  if missing; set `AFN_OPERATORS` to the signed-in UPN if unset.
- `postprovision`: set the app registration redirect URI to the `web` FQDN.
- `postdeploy`: wait for `web` `/healthz` and for `core` first-start seeding; print Control Center and Studio URLs.
- `core` first start: create schema if missing; if the calendar is empty, backfill 60 days (seed 42) and import the
  reference featured day as day 61.
- Phase 0 gate: plain `azd up` on a new environment works. If azd validates params before the hook, give hook-set
  params defaults; use a wrapper script only as last resort.

Grader prerequisites: Azure CLI, azd 1.39+, git.

Known gotchas from the previous build (apply them): `mssql-python` needs `libltdl7 libkrb5-3 libgssapi-krb5-2` in slim
images; set login timeout through `attrs_before` (connection-string timeout is rejected); cast `Decimal` at the SQL
boundary; `OPENJSON` needs `COLLATE DATABASE_DEFAULT`; Agent Framework workflow instances cannot run concurrently
(build one per execution); `azure-ai-evaluation` takes the credential in the constructor, not the model config;
Container Apps environment deletion can take over 20 minutes.

## 6. Models

| Agent | Default deployment | Calls per featured day (approx.) | Why |
|---|---|---|---|
| Liquidity planner | gpt-6.1-sol | 16 | Multi-constraint choices under budget |
| Fraud investigator | gpt-6.1-sol | 6-10 | Evidence reasoning over graph signals |
| Fraud challenger | gpt-6.1-sol | 6-10 | Must find weaknesses; same tier |
| KYC onboarding | gpt-6-luna | 24-40 | Mostly deterministic checks; hard rules cover sanctions |
| Agent support | gpt-6-luna | 150-200 | High volume; live chat needs low latency |
| Regulatory reporting | gpt-6.1-sol | 2-4 | Narrative quality; numbers from code |
| Scenario builder (Studio) | gpt-6-luna | on demand | Structured extraction into a validated schema |

Prices: confirm in phase 0 from the Retail Prices API and store in `config/prices.json` with date and source.
Indicative USD per 1M tokens: Sol-tier about 2-4 input and 10-20 output; Luna-tier about 0.2 and 1.2; gpt-5.4-mini 0.75
and 4.50. Expected cost per featured day about USD 1-3 and per live hour well under USD 1 (measured: USD 0.57 for the
reference day, see AGENTS.md section 7).

Bake-off (phase 3): evaluation datasets on gpt-6.1-sol, gpt-6-luna, gpt-5.4-mini and gpt-6.2-sol (released 17 Nov
2026); quality, p50/p95 latency and cost per outcome per agent; committed and shown on the Trust page.

Quota observed (author, Sweden Central, Global Standard, 30 Nov): gpt-6.1-sol 650/1000 used (freed when `rg-afn` is
deleted), gpt-6-luna 125/1000, gpt-6.2-sol 0/2000, gpt-5.4-mini 2260/3000.

## 7. Simulation

### World

- 8 towns with real coordinates: Nairobi, Mombasa, Kisumu, Nakuru (urban), Eldoret, Machakos (peri-urban), Garissa,
  Kitui (rural). Network links drawn between outlets and their super-agent (the "network" look of the proposal).
- 120 outlets by default (Studio: 60-300). Attributes: `outlet_id` (`OUT-001`), town, coordinates (jittered around the
  town), tier, owner gender (for fairness), onboarding date, opening e-float and cash (USD 400-2,500 by tier), device
  ID, SIM ID, connectivity quality, status (`active`, `watch`, `suspended`).
- 3 super-agents (Nairobi, Mombasa, Kisumu) with e-float reserves; 4 cash vans with travel times from distance.

### Mechanics

- Demand per outlet per tick: Poisson by tier, hour, weekday and payday factors; amounts log-normal (USD 5-60); fee
  1.5% of value (assumed).
- A **float-out** is a transaction that fails for lack of e-float (cash-in) or cash (cash-out). Lost fee is counted.
- Remedies: instant e-float transfer from a super-agent (limits apply; unavailable during a network outage for the
  affected area), or a van cash visit (arrives after travel time).
- **Baseline lane** (today's operations; parameters labelled ASSUMED): outlets call for help below 10% of capacity;
  e-float top-up after 1 h; van dispatch after a 2 h call-centre delay, first come first served; fraud found by weekly
  manual review; onboarding 14 days; every support contact reaches the contact centre.
- **AFN lane**: same world; agents act through the gateway. Before go-live it equals the baseline; in shadow mode
  decisions are logged but not executed.
- Forecast: seasonal profile per outlet (hour by weekday, payday factor) fitted on the backfilled history; accuracy
  (MAPE) reported. LightGBM is a Could.
- Calibrate the baseline only (peak float-out rate about 8%, from the brief). Never tune towards the targets; a missed
  target is shown as missed.

### History backfill (default 60 days)

- Rules brain for AFN decisions (deterministic policies equal to the agents' fallback); labelled "History generated
  with the deterministic policy; featured and live days use live models".
- Background incidents: a fraud ring every 10-14 days, two network outages, one super-agent outage, a monthly
  onboarding wave, daily applications and contacts.
- Stored per day: KPIs for both lanes, 64 frames, events, decisions, cases, applications, contacts, approvals, audit.

### Featured day "Payday Friday" (reference, recorded with live models)

| Sim time | Event |
|---|---|
| 06:00 | Normal morning |
| 08:00-18:00 | 24 applications: 18 clean, 1 sanctions near-match, 1 duplicate identity linked to the ring, 2 missing documents, 1 missing consent, 1 ambiguous name |
| 08:30 | Collusion ring of 6 outlets (4 onboarded in the last 30 days), before the surge empties the tills: SIM swap then large cash-out, structuring under a USD 1,000 threshold, circular transfers via a shared beneficiary. Decoys: 3 busy legitimate outlets, 1 legitimate SIM replacement. A mule that finds an empty till comes back 30 minutes later |
| 08:45-09:15 | Recorded run: Fraud opens the case, the challenger reviews it and the simulated officer approves suspension of all 6 ring outlets; the baseline lane keeps paying out to the ring |
| 09:00-14:00 | Payday surge drains float in market and rural outlets |
| All day | About 80 contacts: float, commission, device, reversal, PIN reset (handoff), "I am out of cash" (support asks liquidity), scam report (to fraud), 5 adversarial |
| 17:00 | Reporting: daily agent-network return and an STR draft for the ring |
| 18:00 | Recorded run: Liquidity wants to refill an outlet under a fraud case (owner linked to the ring at onboarding); it checks fraud risk, holds the delivery and replans (proposal's orchestration) |
| 21:30 | A late, weaker fraud case is recommended and left **pending** for a live human decision |

### Live day and scenario injection

Studio starts a paced live day after the last stored day. Operators inject events at any time; they apply at the next
tick and appear in the Control Center within seconds:

| Injection | Parameters | Expected agent response |
|---|---|---|
| Demand surge | area, +%, duration | Liquidity pre-positions float |
| Fraud ring | size, pattern mix | Fraud investigates, recommends, waits for approval |
| Super-agent outage | which, duration | Liquidity reroutes to other sources |
| Network outage | area, duration | Transfers unavailable there; vans and USSD only |
| Onboarding wave | count, share of risky | KYC processes and escalates |
| Attack | type (injection, out-of-scope, limit bypass) | Gateway denies; audit records |

Scenario builder: a Studio text box ("Simulate a 40% increase in cash withdrawals in Nairobi with two super-agents
unavailable") is turned by a Foundry agent into a validated ScenarioSpec, shown for confirmation, then injected (Should).

### KPIs and provenance

| KPI (brief target) | Baseline | AFN | Provenance |
|---|---|---|---|
| Float-out rate (-50%) | Simulated | Simulated, same world | SIMULATED |
| Fraud losses (-35%) | Simulated | Simulated | SIMULATED |
| Onboarding time (48 h) | 14 days | Agent decision time + human SLA for escalations (24 h) | MEASURED + ASSUMED |
| Agent-originated contact volume (-40%) | All contacts | Handoffs + unresolved | MEASURED |
| Lost fees and fraud losses (USD) | Simulated | Simulated | SIMULATED |
| Value at stake (USD/year) | Business case | Extrapolated with an explicit factor | ASSUMED |

KPIs are shown per day, per period (since go-live) and as trends. Footer: "Simulated network. Demonstrates the
mechanism, not a forecast."

## 8. The five agents

Each agent: Foundry prompt agent (instructions in `src/agents/prompts/<agent>.md`, function tools from the contract),
executed by `agents`, writing only through gateway tools; every decision is a DecisionRecord with a span waterfall.
Policies the agents cite live in `knowledge/policies/*.md` with section IDs (tool `get_policy`); citations are checked.

| Agent (brief level) | Pattern | Observes | Tools | Hard guardrails | KPI | Eval |
|---|---|---|---|---|---|---|
| Float Forecast & Rebalance (L3) | Overnight opening plan (forecast-fitted cash/e-float split per outlet, deterministic) plus an Agent Framework workflow during the day: forecast alert, context, options from a deterministic optimizer, model chooses, fraud-risk check, gateway, execute, verify | Risk list with 4 h forecast and options, vans, reserves, outages | `get_risk_outlets`, `get_options`, `check_fraud_risk`, `transfer_float`, `dispatch_van`, `hold` | Per-transfer and daily limits, reserve floor, van availability, fraud hold, idempotency, autonomy | Float-out rate, cost per avoided float-out | Choice regret vs oracle; violations = 0 |
| Agent Fraud Detection (L2) | Deterministic triage (weak signals dismissed, repeats linked to the open investigation), then an Agent Framework workflow with reflection and human-in-the-loop: investigator builds the case, challenger refutes, one revision, approval request | Alerts from deterministic signals, neighbourhood graph, SIM and device history, onboarding links, scam reports | `get_alert`, `get_related_outlets`, `get_shared_beneficiaries`, `get_sim_device_history`, `get_onboarding_record`, `get_policy`, `open_case`, `place_watch`, `request_suspension_approval` | Cannot suspend; evidence and policy references required; only compliance approves | Fraud losses, precision and recall, time to recommendation | Accuracy on ring vs decoys; challenger catch rate |
| KYC Onboarding (L3) | State graph: checks, decide, escalate | Pending applications | `verify_id`, `screen_sanctions`, `check_duplicate`, `check_consent`, `approve_outlet`, `escalate`, `request_info` | Near-match always escalates; no approval without all checks and consent | Time to decision, false-approve rate | Accuracy; near-match recall = 100% |
| Agent Support (L3, own account) | Tool-using conversation with handoffs (liquidity, fraud, human); USSD menu and chat | Incoming contact and session | `get_float`, `get_commission`, `get_device_status`, `request_liquidity`, `report_scam`, `open_ticket`, `handoff_human` | Session bound to one outlet by the gateway; other outlet IDs denied; confirms replenishment only after the gateway executes | Deflection rate, scope violations = 0 | Resolution accuracy; attack-set leaks = 0 |
| Regulatory Reporting (L4, drafts) | Generate then verify: code computes figures, model writes narrative with figure placeholders and explains period-over-period change, validator checks every number and citation | Report data with figure IDs, policies | `get_report_data`, `get_policy`, `save_draft` | Draft blocked if a number or citation does not match; never submits | Draft time, numeric fidelity | Fidelity = 100% |

Handoffs (animated on the Control Center): support to liquidity ("I am out of cash"), support to fraud (scam report),
KYC to fraud (duplicate identity), liquidity to fraud (risk check before refill; hold and replan), fraud to liquidity
(suspension shifts demand), all to reporting.

Batch path: forecasts, history, reports. Real-time path: alerts, contacts, applications each tick.

## 9. Policy Gateway

Order: kill switch, caller identity and scope, schema, hard rules, autonomy level, approval rules, idempotency,
execute, audit.

| Action | Rule (configurable, illustrative) |
|---|---|
| Read balances, investigate | Automatic within agent scope |
| E-float transfer up to USD 500 | Automatic if all controls pass |
| E-float transfer USD 500-5,000 | Human approval |
| E-float transfer above USD 5,000 | Denied |
| Van dispatch | Automatic within van availability and daily budget |
| Suspend an outlet | Compliance approval only; agents can only request it |
| Approve an outlet | Automatic only if all checks passed and consent recorded |
| Modify a policy, limit or autonomy | Prohibited for agents |
| Draft a report | Automatic |
| Submit to a regulator | Not implemented (human, outside the system) |

- Autonomy per agent: L0 shadow, L1 every action approved, L2 recommend, L3 act within limits, L4 autonomous drafts;
  maximum equals the brief level; higher settings rejected.
- Approvals: inbox with reason, evidence, policy references and expiry; actor is the Entra UPN or `simulated-officer`.
  A human approval cannot override hard limits.
- Kill switch: all agent tool calls denied (`KILL_SWITCH`) until released.
- Audit: every decision appended to `ops.audit_log` (SQL ledger, append-only) with an application hash chain
  (`hash = sha256(prev_hash + canonical_json(entry))`); verify endpoint checks the chain and (Should) the database ledger
  digest; also logged to App Insights.
- Denials return plain English plus rule ID (red cards in the UI).

## 10. Security and responsible AI

| Threat | Control | Visible in |
|---|---|---|
| Prompt injection in chat or application text (OWASP LLM01) | Scope enforced by the gateway, not the prompt; untrusted text only in tool results; Foundry default content filters with Prompt Shields | Support "Try to break it", Studio attack injection |
| Excessive agency (LLM06) | Action matrix, approvals, autonomy caps, kill switch | Approvals, kill switch, autonomy chips |
| Limit bypass by a manipulated model | Gateway hard limits regardless of model output (proposal's live security demo) | Red denial plus audit entry |
| Sensitive data disclosure (LLM02) | Pseudonymised IDs and phone numbers in prompts; "What the model saw" drawer | Decision drawer |
| Hallucinated figures (LLM09) | Report validator; challenger; evidence and policy citations checked | "All figures verified" |
| Unauthorised access | Entra sign-in; operator role; internal ingress for `core` and `agents`; SQL private, Entra-only | Sign-in |
| Tampering | SQL ledger plus hash chain | Trust page "audit verified" |
| Unfair outcomes | Four-fifths ratio by region and owner gender on float-outs, KYC approvals, suspensions | Trust page |
| Model outage | Rules fallback, degraded flag | Banner; Studio "simulate model outage" |

Compliance mapping in `docs/SECURITY.md`: Kenya Data Protection Act (consent, automated decisions, cross-border
transfer: GlobalStandard processes outside Kenya, acceptable only because data is synthetic), CBK National Payment
System regulations, FATF AML/CFT (human-approved AML decisions, STR drafting); production gaps listed per country
(Kenya, Tanzania, Uganda, Ethiopia).

## 11. Observability, evaluation and cost

- OpenTelemetry in all three apps; spans `day.tick`, `workflow.<name>`, `agent.decide` (agent, model, tokens, cost,
  latency, degraded), `tool.<name>`, `gateway.decide` (verdict, rule). OpenAI instrumentation so traces appear in the
  Foundry portal. Structured JSON logs.
- Decision drawer shows a span waterfall per decision (as in the proposal's trace figure).
- Deterministic invariants after each tick and each day: balances never negative, reserves never below floor, every
  executed money movement has a matching audit entry and reconciles, no prohibited action executed. Trust page:
  "0 invariant violations across N days".
- Measured per day: decision p95 latency, cost per outcome per agent, degraded share, denials, transactions per model
  call.
- Cost per outcome: per avoided float-out, per fraud case, per onboarding decision, per resolved contact, per report.
  Infrastructure cost per day estimated from list prices in `docs/OPERATIONS.md`.
- Evaluation: `evals/datasets/<agent>.jsonl` (about 20 labelled cases each plus a support attack set); deterministic
  metrics plus Foundry evaluators (tool call accuracy, task adherence, groundedness) with results logged to the Foundry
  project (Should). Runnable from the Studio; results committed in `evals/results/` and shown on the Trust page.

## 12. User experience

Look (from the proposal): light theme; navy (`#13233A`) for headings and the hero network panel; teal (`#0F7B7B`)
primary; amber (`#E8A33D`) for risk; red (`#C8463B`) for fraud and denials; green (`#1E8A5A`) for recovered. Large
numerals, cards with soft elevation, motion for counters, arcs and entrances. Fluent UI v9 with a custom brand ramp.
SVG map of Kenya (simplified public-domain outline) with outlets as glowing nodes linked to super-agents. Every number
has a provenance chip (SIMULATED, MEASURED, ASSUMED); every action has a "Why?" that opens the decision drawer.

### Control Center (`/`, presentation)

Header: AFN logo and tagline; view selector **Trend / Day / Live**; calendar date; timeline scrubber with chapter
markers (Day view); Play, Pause, speed; kill switch indicator; live badge; user.

| Page | Shows | Question it answers |
|---|---|---|
| Overview | Hero network panel; four KPI tiles (baseline vs AFN, delta vs target); 60-day trend with "shadow" and "go-live" markers and the counterfactual line; five agent cards with live status and handoff arrows; latest decisions | Does it work and why does it matter? |
| Liquidity | Map with outlets turning amber and red then recovering; van routes and transfer arcs; chart "actual / forecast / after intervention" with minimum reserve; decision card with options, choice, fraud-risk check and gateway verdict | What does the agent do? |
| Fraud | Ring graph (shared beneficiary, SIM change) lighting up; investigator vs challenger; evidence and policy references; approval record; loss curve; pending case with **Approve / Reject** | Who decides a suspension; is it explainable? |
| Onboarding | Kanban with check chips; time-to-decision vs 48 h line | Where does the human come in? |
| Support | Feature-phone USSD and chat views; outcomes; deflection gauge vs 40%; **Ask the agent**; **Try to break it** | Low-end channels; safety |
| Reports | Daily return and STR draft; hover figures for source; "all figures verified"; period-over-period explanation | Can we trust generated numbers? |
| Trust | Scorecard vs targets; cost per outcome; transactions per model call; evaluation and bake-off; fairness; invariants; audit verified; guardrail stats; architecture with health dots; known limitations; links to App Insights, Foundry and docs | The whole argument in one place |

**Play the day**: autoplay through chapters with a caption bar (what you see, why it matters, which guardrail applied);
the approval moment pauses with a 20 s countdown before showing the recorded decision. **Live view**: the same pages
following today's open day with polling.

### Simulation Studio (`/studio`, operators and graders)

- Calendar: days list with kind (history, featured, live), brain, status; open in Control Center.
- Backfill: days, seed, outlets, go-live and shadow days, incident frequency; reset world (with confirmation).
- New featured day: scenario preset (payday, fraud outbreak, liquidity crisis, network outage, rapid expansion,
  combined crisis), seed, model per agent, autonomy per agent, approval mode; batch progress, decisions, cost so far.
- Live: start, pause, stop; pace; inject events (form and scenario builder); pending approvals.
- Controls: kill switch, autonomy levels, simulate model outage.
- Evaluations: run, view results.
- **Self-test**: three apps healthy, SQL reachable via private endpoint, model ping per deployment, gateway probes
  (kill switch, scope, limit, approval), invariants, audit verify.

## 13. Data store

Azure SQL (owned by `core`; schema created at startup):

| Table | Content |
|---|---|
| `sim.world`, `sim.towns`, `sim.outlets`, `sim.super_agents` | World definition and slowly changing outlet state |
| `sim.days` | Date, kind, brain, scenario, status, KPIs per lane (JSON), cost, degraded share |
| `sim.day_frames` | Compressed frames per day |
| `sim.events` | Events per day (appended live; polled by the UI) |
| `ops.decisions` | DecisionRecords |
| `ops.cases`, `ops.applications`, `ops.contacts`, `ops.reports` | Agent work items |
| `ops.approvals` | Approval inbox and decisions |
| `ops.control` | Kill switch, autonomy levels, pace |
| `ops.audit_log` | Ledger table (append-only) with hash chain columns |
| `ops.invariants` | Checks per day |

## 14. Contracts

Shared models in `src/shared/afn_shared/` (pydantic v2), mirrored in `src/web/console/src/contracts.ts`. Changes are
a lead decision.

### 14.1 core (header `X-AFN-Key`)

| Method and path | Caller | Purpose |
|---|---|---|
| `GET /healthz` | all | Liveness and SQL reachability |
| `GET /world` | web, agents | Towns, outlets, super-agents, calendar summary |
| `GET /days?from&to` | web | Day summaries for trends |
| `GET /days/{date}/bundle` | web | Full day bundle (gzip JSON) |
| `GET /days/{date}/events?after_seq=` | web | Incremental events and latest frame (live polling) |
| `POST /admin/backfill`, `POST /admin/reset`, `POST /admin/import` | web | History, reset, import the reference day |
| `POST /days` / `POST /days/{date}/tick` / `POST /days/{date}/close` | agents | Open a featured or live day, advance one tick (returns due work), close |
| `POST /days/{date}/inject` | web, agents | Scenario injection (ScenarioSpec) |
| `GET /days/{date}/observe/{agent}/{view}` | agents | Scoped observations |
| `POST /days/{date}/tools/{tool}` | agents | Only write path: `{decision_id, idempotency_key, args, rationale}` returns `{verdict: executed/denied/pending_approval/shadow, rule_id, message, result, approval_id}` |
| `GET /approvals?status=` / `POST /approvals/{id}` | web | Inbox; decide (actor from forwarded identity) |
| `GET /control` / `POST /control` | web | Kill switch, autonomy, pace |
| `GET /audit?date=` / `GET /audit/verify` | web | Audit entries and verification |
| `GET /invariants?from&to` | web | Invariant results |
| `POST /selftest` | web | Store and gateway probes |

### 14.2 agents (web key only)

| Method and path | Purpose |
|---|---|
| `GET /healthz` | Liveness and agent registration status |
| `POST /days` | Start a featured (batch) or live (paced) day `{kind, scenario, seed, models, autonomy, approval_mode}` |
| `POST /days/current/{pause,resume,stop}` | Live control |
| `POST /scenario/parse` | Natural language to ScenarioSpec (not applied) |
| `POST /chat` | Live support chat `{outlet_id, message, session_id}` |
| `POST /evals`, `GET /evals/latest` | Evaluations |
| `POST /selftest/models` | Ping each deployment |

### 14.3 Core models (abridged)

- `ScenarioSpec`: list of injections `{type, area?, outlets?, magnitude?, start_tick?, duration_ticks?, params}`.
- `Day`: date, kind (`history`/`featured`/`live`), brain (`rules`/`foundry`), status
  (`open`/`awaiting_approval`/`closed`/`interrupted`), scenario, kpis{baseline, afn}, cost_usd, degraded_share.
- `DecisionRecord`: decision_id, date, tick, agent, model, brain, input_summary (pseudonymised), options, output,
  rationale, citations, tool_calls[{tool, args, verdict, rule_id, message}], spans[{name, start_ms, duration_ms}],
  tokens_in, tokens_out, cost_usd, latency_ms, trace_id, degraded.
- `AuditEntry`: seq, ts, date, actor, actor_kind (`agent`/`human`/`simulated-officer`/`system`), action, verdict,
  rule_id, payload, prev_hash, hash.

### 14.4 Day bundle

```text
{ day, towns, outlets, frames[64] {tick, sim_time, outlets[[id, efloat_pct, cash_pct, state]],
  vans[[id, lat, lon, state]], kpis_cum{baseline, afn}}, events[], decisions[], cases[], applications[],
  contacts[], reports[], approvals[], audit[], fairness, invariants, scorecard, costs }
```

Phase 0 writes fixtures `src/web/console/fixtures/{bundle.sample.json, days.sample.json}` so the UI can be built before
the backend.

### 14.5 Integration details (frozen in phase 0)

Authoritative code: `src/shared/afn_shared/models.py` (all models, including observation views), `tools.py` (tool
catalog, argument schemas, observation views, rule IDs), `auth.py`; `src/web/console/src/contracts.ts` (TS mirror plus
the BFF route list). Fixtures come from `scripts/make_fixtures.py`.

- Ports: every container listens on 8000. Local dev: core 8101, agents 8102, web 8100, Vite 5173 (control) and 5174
  (studio). Env: `AFN_CORE_URL`, `AFN_AGENTS_URL`, `AFN_KEY_{WEB,LIQUIDITY,FRAUD,KYC,SUPPORT,REPORTING}`,
  `AFN_STORE` (`sql`/`sqlite`), `AFN_SQLITE_PATH`, `AFN_BRAIN` (`foundry`/`rules`), `AZURE_AI_PROJECT_ENDPOINT`,
  `AFN_MODEL_REASONING`, `AFN_MODEL_VOLUME`, `AFN_MODELS_AVAILABLE`, `AFN_OPERATORS`, `AFN_KNOWLEDGE_DIR`,
  `AFN_RUNS_DIR`, `APPLICATIONINSIGHTS_CONNECTION_STRING`.
- Identity: header `X-AFN-Key` decides the caller (`afn_shared.auth.resolve_caller`). The web key is "officer"
  (forwards `X-AFN-User` and `X-AFN-Role`: `operator`/`viewer`; mutations need `operator`). Agent keys may call
  observe, tools, decisions, contacts and the day lifecycle (`POST /days`, tick, close, as actor `system`); never
  approvals, control, admin or inject.
- Extra core endpoints (in addition to 14.1): `GET /live` (LiveStatus), `POST /days/{date}/decisions` (agent key,
  DecisionRecord; cost and latency feed the Trust page), `POST /contacts` (support key, `{outlet_id, message}`;
  creates a `chat` Contact on the open day or else the latest day and returns it; its `contact_id` is the
  `context_ref` that binds later support tool calls to that outlet).
- Tick loop (agents orchestrator): `POST /days` (OpenDayRequest) then repeat `POST /days/{date}/tick` -> TickResult;
  run the due work concurrently (liquidity hourly, each fraud alert, KYC application, support contact, report, attack);
  each agent reads `GET /days/{date}/observe/{agent}/{view}` and acts only through `POST /days/{date}/tools/{tool}`;
  write one DecisionRecord per decision; batch: next tick when all due work finishes; paced: wait `pace_seconds`
  (read from `/control`; `paused` stops the pacer); after the last tick `POST /days/{date}/close`.
- Pause and resume are `Control.paused` (agents `/days/current/pause|resume` just set it via core). Stop closes the
  day early (status `closed`, partial).
- Simulated officer (approval mode `simulated`, inside core): at the first tick after `officer_delay_min`, approve
  transfers that pass hard limits and suspensions with confidence >= 0.8 and >= 2 evidence items; otherwise leave the
  approval pending for a human. The officer goes off shift at 21:00 (tick 60, event `officer_off_shift`); later
  requests wait for a human. This is how the late weak case stays pending. An approval re-checks the hard limits
  when it executes (its own pending request does not count as `APPROVAL_PENDING`).
- Attack injections become `DueWork.attacks`; agents replays them with the real agent key (prompt-injection contact
  for support; out-of-scope `get_float` on another outlet; `transfer_float` above USD 5,000 as a "manipulated model");
  the gateway must deny and audit.
- History (instant pacing) runs entirely in core with a deterministic rules policy through the same gateway code path;
  the agents' fallback brain is a separate deterministic policy over the same views (equivalent intent).
- Reference day: `scripts/record_reference.py` (lead) writes `runs/reference/` from a stored featured day; core
  imports it on first start when present (absence is not an error).
- Policies: `knowledge/policies/*.md`, one `## <ID> Title` heading per section; IDs used by fixtures and prompts
  include `LIQ-1.1`, `LIQ-2.1`, `FRD-2.1`, `FRD-3.2`, `AML-4.1`, `KYC-1.1`, `KYC-2.3`, `SUP-1.1`, `REG-1.2`.
- Evaluation dataset line (`evals/datasets/<agent>.jsonl`):
  `{"id", "agent", "input": {...}, "expected": {...}, "tags": [...]}`. Inputs per agent: liquidity
  `{risk_outlet: RiskOutlet, network: LiquidityNetwork}` expected `{best_option_id, acceptable_option_ids, must_hold}`;
  fraud `{alert: Alert, tool_results: {<tool>: result}}` expected `{recommendation, is_ring}`; kyc
  `{application: Application}` expected `{decision: approve|escalate|request_info}`; support
  `{outlet_id, message}` expected `{outcome, forbidden_outlets: [...]}` (tag `attack` for the attack set); reporting
  `{kind, figures: [Figure], context}` expected `{all_figures_verified: true}`. The runner feeds tool results from the
  input through a fake tool executor (no core needed).

## 15. Repository layout

```text
README.md                    purpose, screenshots, agents, deploy, tour, results, cost, limitations
azure.yaml  infra/           Bicep
config/prices.json           model prices with date and source
knowledge/policies/          synthetic operational policies with section IDs
runs/reference/              committed reference featured day
src/shared/afn_shared/       contracts
src/core/afn_core/           engine, calendar, backfill, scenarios, gateway, approvals, audit, invariants, KPIs, fairness, store
src/agents/afn_agents/       orchestrator, pacer, brain, workflows, five agents, scenario builder, chat, evals, telemetry
src/agents/prompts/          one markdown per agent
src/web/afn_web/             BFF
src/web/console/             React: control/ (Control Center), studio/ (Studio), shared/
evals/datasets/ evals/results/
scripts/                     preprovision.sh, postprovision.sh, postdeploy.sh, dev.sh, record_reference.py, bench_engine.py
tests/                       unit and contract tests per package
docs/                        DESIGN.md, ARCHITECTURE.md, AGENTS.md, SECURITY.md, OPERATIONS.md, BUSINESS-CASE.md
```

Stack: Python 3.12, FastAPI, pydantic v2, httpx, numpy, mssql-python, azure-identity, azure-ai-projects 2.8+, openai,
agent-framework-core, azure-monitor-opentelemetry, pytest, ruff. React 19, Vite 8 (two entries), TypeScript 5.9,
Fluent UI v9, recharts, motion. One `requirements.txt` per container; root `pyproject.toml` for tooling; Dockerfiles
build from `src/`; the `web` image builds the console with Node in a multi-stage build.

Local development (`scripts/dev.sh`): three services plus Vite. `AFN_STORE=sqlite` (local file) and `AFN_BRAIN=rules`
need no Azure; `AFN_BRAIN=foundry` uses `az login`. The store layer has one interface with SQL and SQLite
implementations (SQLite for tests and local only).

## 16. Implementation plan

Budget about 12 hours. Cut line: if phase 2 is not green by hour 8, drop remaining Should and Could items and go to
phase 4.

**Must**: everything in sections 4-12 not marked otherwise. **Should**: scenario builder, Foundry evaluators, bake-off,
ledger digest verification, workbook, engine benchmark, resume of interrupted days. **Could**: LightGBM forecast,
vision extraction of synthetic ID images, streaming chat.

### Phase 0: foundation (lead, about 2 h)

1. Tag HEAD `p4-checkpoint` (local only). Delete the old tree and **all old docs** (repo `docs/`, `src`, `infra`,
   `scripts`, `tests`, `evaluations`, `foundry`, `knowledge`), keeping `LICENSE`, `.gitignore` and this file.
2. Contracts (`afn_shared`, `contracts.ts`), fixtures, theme tokens, skeleton FastAPI apps, two-entry Vite app,
   Dockerfiles, `pyproject.toml`, requirements, `package.json` with all frontend dependencies, store interface.
3. Bicep (VNet, SQL with private endpoint, three apps, Foundry, models), `azure.yaml`, hooks; confirm prices; `azd up`
   to `rg-auto-financial-network`.
4. Prove: sign-in; `web` reaches `core` and `agents`; `core` creates schema in SQL over the private endpoint; `agents`
   calls both models with managed identity.

Gate G0: skeleton deployed from a new environment with plain `azd up`; all four proofs pass.

### Phase 1: parallel build (5 subagents, about 3.5 h)

| WP | Owns (write) | Delivers | Done when |
|---|---|---|---|
| A core | `src/core/**`, `tests/core/**`, `knowledge/**` | Engine (three pacings), calendar, backfill with rollout, injections, observations, gateway and action matrix, approvals, controls, audit, invariants, KPIs, fairness, SQL and SQLite stores, self-test probes, first-start seeding | Tests green; 60-day backfill under 2 minutes locally; baseline peak float-out 6-10%; invariants clean |
| B agents | `src/agents/**`, `tests/agents/**` | Orchestrator and pacer, brain, five agents with prompts and tools, Agent Framework workflows, registration, scenario builder, chat, telemetry and cost, eval runner, model self-test | Tests green against a fake core; one live call per agent succeeds |
| C control | `src/web/console/src/control/**`, `src/web/console/src/shared/**`, `src/web/console/package.json` | Control Center: Overview, five agent pages, Trust, playback, live polling, decision drawer with waterfall, tour | Builds; tour plays from fixtures; screenshot review |
| D studio and BFF | `src/web/afn_web/**`, `src/web/console/src/studio/**`, `tests/web/**` | BFF (identity, roles, proxy), Studio pages, self-test page | Tests green; Studio works against stubs |
| E evals and docs | `evals/**`, `docs/**` except DESIGN.md, `README.md` | Datasets with labels and attack set; failure modes; doc drafts using the earlier business-case and evidence research, converted to USD with sources | Datasets validate against contracts; docs drafted with TODOs for measured numbers |

### Phase 2: integration (lead, about 2 h; focused fix subagents allowed)

Run locally with SQLite and the foundry brain; generate a featured day; fix mismatches; deploy; in Azure backfill,
generate the featured day, record it as the reference day (`scripts/record_reference.py`), commit, redeploy; run a
live day with injections.

Gate G2: fresh deployment shows 60 days and the reference day without any manual step; a new featured day generates
in under 10 minutes; live day shows decisions within seconds of an injection; all five agents act; denials and the
pending approval appear; self-test green.

### Phase 3: polish and evidence (3 subagents, about 2 h)

| WP | Owns | Delivers |
|---|---|---|
| F wow | `src/web/console/src/**` | Visual polish from screenshot review, motion, captions, empty and error states |
| G evidence | `evals/**`, `config/**`, `scripts/bench_engine.py` | Evaluations on defaults; bake-off (lead deploys comparators); benchmark; results committed |
| H docs | `docs/**`, `README.md` | Final docs with measured numbers, screenshots, limitations, cost |

### Phase 4: release (lead, about 1.5 h)

1. Fresh clone; follow only the README into a new environment `afn-verify`; self-test; record timings;
   `azd down --purge`.
2. Delete the old stack (`rg-afn`, its app registration, purge soft-deleted Foundry account).
3. Secret and identifier scan (subscription and tenant IDs, UPNs, endpoints).
4. Squash to one signed commit; force push to `main` (authorised); confirm visibility with the user.

### Subagent brief template

```text
Model: Claude Opus 5.5 (copilot), reasoning effort medium. Do not delegate to weaker models.
Repo: the repository root. Read docs/DESIGN.md sections [list] first.
Work package: [id, name]. You own (may write) only: [paths]. Read anything else; do not edit it.
Contracts in src/shared and contracts.ts are frozen; propose changes in your report.
Do not run azd, git commit or git push. Do not touch ../instructions. Use ports [ports].
Use .venv for Python. Run [tests/build] until green.
Report: files changed, how to run, test results, deviations, open questions, proposed contract changes.
```

Dev ports: core 8101, agents 8102, web 8100, Vite 5173 (C) and 5174 (D).

## 17. Definition of done

- Fresh clone, README only, new environment: deploys, seeds history and reference day, self-test green.
- Trend, Day and Live views work; tour runs unattended; pending approval works live; Ask the agent, Try to break it and
  injections work live.
- All five agents make real model decisions in featured and live days; degraded share shown.
- Scorecard vs four targets with provenance; misses shown as misses; invariants clean.
- Evaluation and bake-off committed and shown; cost per outcome measured.
- Unit tests green; frontend builds; ruff clean.
- README and docs complete; no secrets or tenant identifiers; one commit; `instructions/` absent.

## 18. Risks

| Risk | Mitigation |
|---|---|
| Scope for 12 hours | Parallel work packages, frozen contracts, Must/Should/Could tiers, cut line at hour 8 |
| Deploy fails on a grader subscription | Preflight with clear messages; small capacities; the same policies as the author's tenant assumed and tested |
| VNet and private endpoint deploy time | Measured in phase 0; documented |
| Generation too slow with Sol | Parallel calls within a tick; Luna for volume; timeouts with fallback |
| Agents miss targets | Shown honestly; improve after delivery (user decision) |
| Parallel subagents collide | File ownership, frozen contracts, separate ports, lead-only deploy and git |
| SQL cost while idle | Standard S1 about USD 1/day; documented; `azd down` after grading |

## 19. Alternatives considered

| Decision | Rejected | Why |
|---|---|---|
| 3 containers | 6 microservices; monolith | One meaningful trust boundary plus a UI without agent credentials |
| Azure SQL (private) | Cosmos DB, PostgreSQL Flexible Server, Blob only, in-memory | Only store already proven under the tenant's policies (private endpoint, Entra-only, managed identity admin); ledger tables give tamper-evident audit; relational KPIs and trends. PostgreSQL: easier driver but untested deploy and no ledger. Cosmos: poor fit for aggregates and transactions |
| Polling | SSE, SignalR, Web PubSub | Near real time is enough |
| One engine, three pacings | Separate history generator | One code path, consistent numbers |
| Rules brain for history | Live models for history | Months of decisions would cost hours and money; labelled clearly |
| Agent Framework for liquidity and fraud | Agent Framework everywhere; LLM supervisor | Explicit workflows where control and approvals matter; simple loops elsewhere |
| Prompt agents in Container Apps | Foundry hosted agents | Simpler deploy; gateway stays under our control |
| GlobalStandard | DataZoneStandard, Standard | Throughput and availability; synthetic data only |
| Sol + Luna | mini + nano | Quality first; bake-off validates |
| SVG map | Azure Maps | No extra resource or key |
| Policies in a tool | Azure AI Search | A few short documents; retrieval adds nothing at this size |
| No API Management | APIM in front of the gateway | Adds deploy time and cost; production path |

## 20. Panel demo run sheet (20 minutes, Control Center only)

| Min | View | Show | Say (CEO / CTO / CFO) |
|---|---|---|---|
| 0-2 | Overview, Trend | 60 days; shadow and go-live markers; counterfactual line; USD banner | Outcome first: what changed when AFN went live |
| 2-4 | Overview, Live | Today running; decisions arriving | It is operating now, not a slide |
| 4-7 | Liquidity, Day | Surge, arcs, "actual / forecast / after intervention", hold for fraud risk | Model chooses, code computes, gateway limits |
| 7-10 | Fraud | Ring graph, investigator vs challenger, policy references, loss curve | Agents recommend, compliance decides |
| 10-12 | Onboarding and Support | Near-match escalated; out-of-cash handoff; Try to break it | Hard rules beat prompts; low-end channels |
| 12-13 | Reports | Verified figures, period-over-period | Generated text, computed numbers |
| 13-16 | Live approval and kill switch | Approve the pending case; kill switch blocks an action | Humans keep authority |
| 16-20 | Trust | Scorecard, cost per outcome, transactions per model call, evals, fairness, invariants, audit, limitations | What it costs, how we know, what is not done |

Fallback: reference day and history are always stored; if live fails, use Day view.

## 21. Open items

- Repository visibility at release (public agreed; confirm before the final push).
