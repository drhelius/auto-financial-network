# Autonomous Financial Network (AFN)

**Governed AI agents for mobile-money agent networks, on Microsoft Azure and Microsoft Foundry.**

A mobile-money provider serves its customers through thousands of small shops, called outlets, where cash becomes
mobile money and back again. When an outlet runs out of banknotes or e-float, the customer is turned away: a
float-out. Fraud rings exploit new outlets, onboarding takes weeks and outlet calls fill the contact centre, and all of
it grows with the network. AFN asks whether AI agents can run those routine decisions without taking control away from
people, and answers with a reference implementation built on three ideas:

1. **Code computes, models choose.** Code forecasts demand, scores risk and prices every option; a model only picks
   among the priced options and explains why. No amount, limit or reported number comes from a model.
2. **A Policy Gateway outside every prompt.** Every action an agent requests passes one deterministic checkpoint that
   enforces limits, autonomy levels and human approvals, and writes a hash-chained audit trail. People keep the kill
   switch and every irreversible decision.
3. **Autonomy earned with evidence.** Each agent is proven in a digital twin, then in shadow mode, then in a pilot,
   and gains authority only when its record supports it.

Five agents share the work: **Float** keeps cash and e-float where customers need it, **Fraud** investigates rings,
**KYC** onboards new outlets, **Support** answers owners and **Reporting** drafts regulatory reports.

The repository deploys with one command as three container apps on Azure, with Microsoft Foundry for the models and
Azure SQL Database for state and audit. A seeded digital twin of 120 outlets in Kenya runs two lanes on the same
simulated world, today's manual operations and AFN, so every result is a measured difference rather than a claim. The
provider is a representative scenario and all data is synthetic.

The **[white paper](https://drhelius.github.io/auto-financial-network/)** ([PDF](docs/whitepaper/AFN-White-Paper.pdf))
tells the story for a broad audience in eight parts: the business and its problem, the AI agents, governance and trust,
the digital twin, the economics, the architecture, the path from pilot to scale and an architect's playbook. This
README focuses on how the system is built, deployed and run.

![AFN Control Center: network map, KPI tiles, 60-day trend and the five agents at work](docs/img/control-center.jpg)

## Contents

- [Deploy](#deploy)
- [Try it: step-by-step guide](#try-it-step-by-step-guide)
- [How it works](#how-it-works)
  1. [Predict, act, govern](#1-predict-act-govern)
  2. [Architecture](#2-architecture)
  3. [Life of a decision](#3-life-of-a-decision)
  4. [The digital twin](#4-the-digital-twin)
  5. [The five agents](#5-the-five-agents)
  6. [Policy Gateway and human control](#6-policy-gateway-and-human-control)
  7. [Models and evaluation](#7-models-and-evaluation)
  8. [Observability and cost](#8-observability-and-cost)
  9. [Security and responsible AI](#9-security-and-responsible-ai)
  10. [Results](#10-results)
  11. [From demo to production](#11-from-demo-to-production)
- [Limitations](#limitations)
- [Repository layout](#repository-layout)
- [Documentation](#documentation)
- [License](#license)

## Deploy

### Prerequisites

| Item | Notes |
|---|---|
| Azure subscription | **Owner** role (the deployment creates role assignments) |
| Microsoft Entra ID | Permission to create an app registration, used for sign-in (Easy Auth) |
| Model quota | GlobalStandard in the target region: `gpt-6.1-sol` 200K TPM and `gpt-6-luna` 300K TPM |
| Tools | [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), [Azure Developer CLI](https://learn.microsoft.com/azure/developer/azure-developer-cli/install-azd) 1.39 or later, git |
| Shell | POSIX shell for the hooks: Linux, macOS, WSL or Azure Cloud Shell |

### Run

```bash
git clone https://github.com/drhelius/auto-financial-network.git
cd auto-financial-network
azd auth login
az login
azd up
```

`azd up` asks for an environment name and a subscription. The region defaults to Sweden Central; to use another one,
run `azd env set AZURE_LOCATION <region>` before `azd up`.

What happens:

1. The **preprovision** hook checks the tools, sign-in and model quota, registers the resource providers, creates the
   Entra app registration for sign-in and makes you an operator.
2. Bicep provisions the VNet, Azure SQL behind a private endpoint, the Container Apps environment, the Foundry account
   and project with both model deployments, Application Insights and the managed identities.
3. azd builds the three container images remotely in Azure Container Registry and deploys them.
4. The **postdeploy** hook waits until the web app is healthy and prints the **Control Center** and **Studio** URLs.

It takes about **9 minutes** from a clean clone (measured 8 min 47 s: 5 min 24 s provisioning, 3 min 15 s building and
deploying), plus a few minutes on a subscription where the resource providers are not registered yet. On its first
start the app backfills 60 days of history and imports a recorded reference day in about 40 seconds, without any model
calls, so the Control Center is meaningful right away.

Open the Control Center URL (`https://<web>/`) and sign in with the same account; operators also get the Simulation
Studio at `https://<web>/studio`.

### Options

Set before `azd up` with `azd env set NAME value`:

| Setting | Default | Effect |
|---|---|---|
| `AZURE_LOCATION` | `swedencentral` | Region for all resources |
| `AFN_OPERATORS` | Your UPN | Comma-separated UPNs allowed to use the Studio and approve actions; other signed-in users are viewers |
| `AFN_DEPLOY_BAKEOFF_MODELS` | `false` | Also deploy `gpt-5.4-mini` and `gpt-6.2-sol` for the model bake-off |
| `SKIP_EASY_AUTH` | `false` | Skip the app registration and sign-in (demo only) |

More settings, everything that gets created, hooks and troubleshooting: [docs/OPERATIONS.md](docs/OPERATIONS.md).

### Cost and teardown

The environment costs roughly **USD 4 a day idle and USD 9 a day active** at list prices, plus model tokens when you
generate a featured day or run a live day (the recorded reference day cost USD 0.57). Remove everything when done:

```bash
azd down --purge
az ad app delete --id "$(azd env get-value AUTH_CLIENT_ID)"
```

`azd down --purge` takes about 28 minutes, most of it deleting the Container Apps environment. The second command
deletes the app registration created by the hook, which lives outside the resource group.

### Run locally

`scripts/dev.sh` runs the three services and the console on your machine with SQLite and the deterministic rules brain,
so no Azure resources are needed: Control Center at `http://localhost:5173/`, Studio at
`http://localhost:5173/studio.html`. With `AFN_BRAIN=foundry` the agents call the deployed models through your
`az login`.

## Try it: step-by-step guide

**[docs/GUIDE.md](docs/GUIDE.md)** walks through everything the deployment can do, with screenshots:

- **Control Center**: the overview, the 60-day trend with shadow and go-live markers, a replay of the reference day and
  the guided tour.
- **Every decision explained**: the *Why?* drawer with what the model saw, the options, the rationale, policy
  citations, the gateway verdict, tokens, cost and a trace waterfall.
- **The five agent pages**: liquidity, fraud (including a suspension waiting for your decision), onboarding, support
  (chat with the agent and *Try to break it*) and reports.
- **Trust**: scorecard, cost per outcome, guardrails, evaluations, fairness and audit chain verification.
- **Simulation Studio**: generate a new featured day with live models, run a live day, inject events or describe them
  in plain English, approve or reject, pull the kill switch, change autonomy, rehearse a model outage, run the
  evaluations and the self-test.

## How it works

### 1. Predict, act, govern

AFN rests on a strict division of labour. **Code predicts**: it forecasts float, raises fraud alerts and prices every
remedy, because these are calculations with right answers. **Models act**: an agent reads a scoped view of the
situation, chooses among options that code has already priced and explains why, which is where judgement helps.
**Code and people govern**: the Policy Gateway enforces limits and autonomy, people approve what is irreversible, and
every verdict is audited. Models never compute money, never enforce a limit and never produce a reported number.

```mermaid
flowchart LR
  subgraph PREDICT["Predict · code"]
    direction TB
    P1["Float forecast<br/>4 hours ahead"]
    P2["Fraud alerts<br/>and triage"]
    P3["Optimizer prices<br/>every remedy"]
  end
  subgraph ACT["Act · models"]
    direction TB
    A1["Agent chooses an option<br/>and explains why"]
  end
  subgraph GOVERN["Govern · code and people"]
    direction TB
    G1{"Policy Gateway"}
    G2["Human approval"]
    G3[("Hash-chained<br/>audit trail")]
  end
  P1 --> P3
  P2 --> A1
  P3 --> A1 --> G1
  G1 -- "irreversible or large" --> G2
  G1 --> G3
  G2 --> G3
  G3 -. "outcomes feed the next forecast" .-> P1
```

Agents act on **events, not transactions**. Code watches the simulated transaction stream and raises work only when
something needs attention: an outlet heading for a float-out, a fraud pattern, a new application, a contact or a report
that is due. On the reference day about 175 simulated transactions flowed per model call.

### 2. Architecture

AFN runs as three container apps in a VNet-integrated Container Apps environment, with Microsoft Foundry for models,
Azure SQL Database for state and audit, and Application Insights for telemetry. The numbered edges are the trust
boundaries.

```mermaid
flowchart LR
  U["Operator or viewer<br/>Entra sign-in"]
  subgraph RG["Azure resource group"]
    subgraph VNET["VNet"]
      subgraph CAE["Container Apps environment"]
        W["<b>web</b> · public, Easy Auth<br/>Control Center, Studio, BFF"]
        A["<b>agents</b> · internal<br/>orchestrator, five agents,<br/>Agent Framework workflows"]
        C["<b>core</b> · internal<br/>digital twin, Policy Gateway,<br/>approvals, audit, KPIs"]
      end
      PE["Private endpoint"]
    end
    S[("Azure SQL Database<br/>Entra-only, ledger table")]
    F["Microsoft Foundry<br/>prompt agents<br/>gpt-6.1-sol · gpt-6-luna"]
    O["Application Insights<br/>Log Analytics"]
  end
  U -- "1" --> W
  W -- "2" --> C
  W -- "2" --> A
  A -- "3 · typed tool calls" --> C
  C -- "4" --> PE --> S
  A -- "5 · managed identity" --> F
  CAE -. "OpenTelemetry" .-> O
```

| Container | Role | Never |
|---|---|---|
| **web** (0.5 vCPU, 1 GiB, public) | Serves the React Control Center and Simulation Studio and a backend-for-frontend that forwards the signed-in user and role | Holds agent credentials or calls a model |
| **agents** (1 vCPU, 2 GiB, internal) | Orchestrator and pacer, the five agents and their workflows, the Foundry client, the rules fallback, the scenario builder, live chat, telemetry and the evaluation runner | Writes state except through gateway tools |
| **core** (1 vCPU, 2 GiB, internal) | The digital twin (both lanes), scoped observations, the Policy Gateway, approvals, controls, the audit chain, invariants, KPIs, fairness and all SQL access | Calls a model |

The split is the main security property: **the part that talks to models cannot change balances, and the part that
changes balances cannot be talked to by a model.** Only `web` has external ingress; `core` and `agents` are reachable
only inside the environment.

| # | Boundary | Control |
|---|---|---|
| 1 | Browser to `web` | Entra ID sign-in through Easy Auth; viewer and operator roles; every control change is audited |
| 2 | `web` to `core` and `agents` | Internal ingress and a web key, with the user identity and role forwarded; only this key can approve, change controls, inject scenarios or start days |
| 3 | `agents` to `core` | One key per agent: the key, not the request body, sets the agent's identity and scope; the tool API is the only write path |
| 4 | `core` to Azure SQL | User-assigned managed identity as the Entra admin, no passwords, private endpoint, public network access disabled |
| 5 | `agents` to Foundry | Managed identity, local auth disabled, default content filters with Prompt Shields; model output is treated as untrusted input |

Details, failure domains and alternatives considered: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### 3. Life of a decision

Every decision follows the same path, and only one step involves a model.

```mermaid
sequenceDiagram
  autonumber
  participant O as agents · orchestrator
  participant C as core · twin
  participant F as Foundry · prompt agent
  participant G as core · Policy Gateway
  participant S as Azure SQL
  O->>C: Advance one tick (15 simulated minutes)
  C-->>O: Due work: risk outlets, alerts, applications, contacts, reports
  O->>C: Observe: scoped, pseudonymised view with priced options
  O->>F: Responses API call with the agent reference
  F-->>O: Read tool calls, then a structured choice and rationale
  O->>G: Typed tool call with decision ID, idempotency key and rationale
  G->>G: Kill switch, scope, schema, hard limits, autonomy, approval, idempotency
  G->>S: Execute or queue, and append an audit entry
  G-->>O: Verdict: executed, pending approval, denied with rule ID, or shadow
  O->>C: Decision record: tokens, cost, latency, spans, trace ID
```

`core` exposes four kinds of API, which keep the roles apart. Agents use **Observe** for read-only, scoped views and
**Tool**, the only write path, for typed actions. The web app uses **Decision** to show what a model saw and why it
chose, and **Control** for approvals, autonomy levels and the kill switch. Function tools are declared in Foundry but
always executed by AFN code, so every write still passes the gateway.

**Designed to fail safe.** A model call that fails or exceeds 30 seconds is retried once, then the deterministic rules
brain takes the decision and marks it *degraded*. If Foundry is unavailable, the day completes on rules with a banner.
A denied action returns its reason and rule ID, and the agent re-plans or escalates. If every model disappeared, the
network would run on rules and every limit would still hold.

### 4. The digital twin

Autonomy cannot be tested on live outlets, so AFN runs in a seeded digital twin. The world has 120 outlets by default
(60 to 300 from the Studio) across eight Kenyan towns, from Nairobi to rural Garissa and Kitui, three super-agents
holding e-float reserves and four cash vans with travel times based on distance. Demand follows hour, weekday and
payday profiles; fraud rings, SIM swaps, scam calls, onboarding waves and rural network outages are part of the world.

The twin runs **two lanes** on the same seeded random streams. The baseline lane reproduces today's operations: an
outlet calls for help when it is nearly empty, a top-up arrives after an hour, vans follow a call-centre queue, fraud
is found by a weekly review, onboarding takes 14 days and every support contact reaches a person. The AFN lane lets the
agents act through the gateway. Both lanes see exactly the same customers, fraud attempts and contacts, so the
difference between them is caused by the agents.

```mermaid
flowchart LR
  SEED["Seeded random streams<br/>demand · fraud · contacts ·<br/>applications · outages"]
  SEED --> BL["Baseline lane<br/>today's manual operations"]
  SEED --> AL["AFN lane<br/>agents act through the gateway"]
  BL --> K["KPIs per lane<br/>float-outs · fraud losses ·<br/>onboarding time · contacts to humans"]
  AL --> K
  K --> D["Difference = effect of the agents"]
```

A simulated day runs from 06:00 to 22:00 in 64 ticks of 15 minutes. The calendar mirrors a real adoption path: AFN is
off for 20 days, decides in shadow mode for 10 (logged, not executed) and then acts.

```mermaid
flowchart LR
  D1["Days 1–20<br/>AFN off"] --> D2["Days 21–30<br/>shadow mode"] --> D3["Days 31–60<br/>live, rules brain"]
  D3 --> D4["Day 61 · 27 Nov 2026<br/>Payday Friday<br/>live models, recorded"]
  D4 --> D5["Day 62 onwards<br/>featured and live days<br/>run from the Studio"]
```

| Pacing | Used for | Brain | Speed |
|---|---|---|---|
| Instant | 60-day history backfill | Deterministic rules, no model cost | About 40 s for 60 days plus the reference day on Azure SQL |
| Batch | Featured days such as *Payday Friday* | Live models with rules fallback | About 7 minutes for the reference day (197 model calls) |
| Paced | Live day you watch and steer | Live models | One tick every few seconds, set in the Studio |

The reference day is a stress test on purpose: a payday surge, a six-outlet collusion ring hidden among busy
legitimate shops, a sanctions near-match, a rural network outage, adversarial chat messages and a suspension request
left waiting for you.

### 5. The five agents

AFN uses five narrow agents rather than one general assistant. A narrow job means a small toolset, a short prompt, a
focused evaluation dataset and a clear owner. Routing is deterministic: each kind of work maps to one agent, and
handoffs between agents are typed, audited tool calls. There is no LLM supervisor, which would add latency, cost and
another surface for prompt injection.

| Agent | Job | Pattern | Max autonomy | Model | Acts alone | Needs a person |
|---|---|---|---|---|---|---|
| **Float** · forecast and rebalance | Keep e-float and cash where demand is about to exceed it | Agent Framework workflow | L3 | gpt-6.1-sol | Transfers up to USD 500, van dispatch, hold | Transfers of USD 500–5,000 |
| **Fraud** · detection | Turn alerts into explainable cases | Agent Framework workflow: investigator, challenger, human in the loop | L2 | gpt-6.1-sol | Open a case, place a watch | Every suspension (compliance) |
| **KYC** · onboarding | Decide new outlet applications within 48 hours | State graph: checks, decide, escalate | L3 | gpt-6-luna | Approve when every check and consent passes | Sanctions near-matches, duplicates |
| **Support** · outlet owners | Answer outlet owners in English, Swahili and code-switched chat | Tool-using conversation with handoffs | L3, own outlet only | gpt-6-luna | Answer, open tickets, request a refill, report a scam | PIN resets, disputes |
| **Reporting** · regulatory | Draft the daily return and suspicious transaction reports | Generate, then verify every figure | L4, drafts only | gpt-6.1-sol | Save a verified draft | Submission, outside AFN |

**Autonomy ladder.** L0 *shadow*: the agent decides but nothing executes. L1: a person approves each action. L2: the
agent recommends and a person decides. L3: the agent acts within limits the gateway enforces. L4: the agent acts alone,
only on work that cannot leave AFN without a person. Operators can lower any agent's level at any time; the gateway
rejects anything above the agent's maximum.

```mermaid
flowchart LR
    SUP["Support"] -- "out of cash" --> LIQ["Float"]
  SUP -- "scam report" --> FRD["Fraud"]
  KYC["KYC"] -- "duplicate identity" --> FRD
  LIQ -- "risk check before refill" --> FRD
  LIQ & FRD & KYC & SUP --> REP["Reporting"]
  FRD -- "suspension request" --> H(("Compliance<br/>officer"))
  LIQ -- "transfer USD 500–5,000" --> H
  KYC -- "escalation" --> H
  SUP -- "handoff" --> H
```

**Float** (the `liquidity` agent in code) runs a fixed workflow. Before the day opens, a deterministic opening plan splits each outlet's float
between cash and e-float to match the forecast for that weekday. During the day, the forecast flags outlets at risk
within four hours, the optimizer prices the feasible remedies (a super-agent transfer, a van, or holding), the model
chooses and explains, a fraud-risk check runs, and the gateway judges the action. After execution, core verifies that
the balance recovered. The model never sizes money: it picks among priced options, and an infeasible pick is denied
with a rule such as `RESERVE_FLOOR`, `NETWORK_OUTAGE` or `FRAUD_HOLD`.

```mermaid
flowchart LR
  F["Forecast flags<br/>a float-out"] --> P["Optimizer prices<br/>transfer · van · hold"] --> M["Model chooses<br/>and explains"] --> R["Fraud-risk<br/>check"] --> G{"Gateway"} --> E["Execute"] --> V["Verify the<br/>balance recovered"]
```

**Fraud** pairs an investigator with a challenger. Code triages alerts first: weak single signals are dismissed and
repeats are linked to the open investigation, so only new strong patterns reach a model. The investigator builds a
case with evidence and policy citations and places the outlets on watch, which declines large cash-outs while the case
is reviewed. The challenger then looks for innocent explanations, such as a busy market shop that resembles a ring. A
suspension needs both a network link and an abuse signal, and only a compliance officer can approve it.

```mermaid
flowchart LR
  AL["Alert from code"] --> T{"Triage"}
  T -- "weak or repeat" --> N["Dismiss or link<br/>to the open case"]
  T -- "new strong pattern" --> I["Investigator<br/>evidence + policy citations"]
  I --> W["Open case,<br/>place watch"]
  I --> CH["Challenger<br/>innocent explanations?"]
  CH -- "weakened" --> I
  CH -- "holds" --> R["Request suspension"] --> H(("Compliance<br/>officer"))
```

**KYC** runs identity, sanctions, duplicate and consent checks, then decides. It approves only when every check and
consent passes; sanctions near-matches always escalate, and duplicate identities are handed to Fraud.

**Support** chats with outlet owners. Its session is bound to one outlet by the gateway, not by the prompt, so it
cannot reach another outlet's data however it is asked. It confirms a refill only after the gateway has executed it.

**Reporting** writes the narrative with figure placeholders; code fills every number and a validator checks every
figure and citation. A draft with an unverified number is blocked (`REPORT_UNVERIFIED`), and nothing is ever submitted.

**Foundry prompt agents.** At startup, the agents service registers one Foundry prompt agent per role (seven in total,
including the fraud challenger and the Studio's scenario builder) with its model, instructions, function tools
generated from the shared tool catalog and a JSON schema for the structured decision. A hash of each definition
prevents needless new versions. Details: [docs/AGENTS.md](docs/AGENTS.md).

### 6. Policy Gateway and human control

The prompt is not a control. Every agent write is a typed tool call to the Policy Gateway in `core`, which applies the
same checks in the same order, whatever the model said.

```mermaid
flowchart LR
  T["Typed tool call"] --> K{"Kill switch"} --> I{"Identity<br/>and scope"} --> S{"Schema"} --> H{"Hard limits"} --> A{"Autonomy"} --> P{"Approval<br/>rules"} --> D{"Idempotency"}
  D --> X["Executed"]
  P --> Q["Pending approval"]
  A --> SH["Shadow: logged only"]
  K & I & S & H --> N["Denied with rule ID"]
  X & Q & SH & N --> L[("Audit chain<br/>SQL ledger table")]
```

The kill switch comes first, so one action stops every agent write while the world keeps running. Identity and scope
decide whether this agent may use this tool for this outlet. Hard limits apply after the model and cannot be lifted by
any autonomy level or by a human approval. The idempotency key ensures a retry never executes twice. Every denial
carries plain English and a rule ID such as `KILL_SWITCH`, `SCOPE_SESSION_OUTLET`, `LIMIT_TRANSFER_MAX` or
`KYC_NEAR_MATCH`.

| Action | Agent acts alone | Human approval | Never |
|---|---|---|---|
| Float transfer | Up to USD 500 | USD 500–5,000 | Above USD 5,000, below the reserve floor or on fraud hold |
| Outlet suspension | — | Always, by compliance | Without evidence and policy citations |
| Outlet approval | All checks and consent pass | Near-match or duplicate | With any check missing |
| Regulatory report | Save a verified draft | Submission, outside AFN | With an unverified number |
| Policy, limit or autonomy change | — | Operators only | By an agent |

**Audit.** Every verdict, approval and control change is appended to an Azure SQL ledger table. Each entry also carries
the hash of the previous one, so changing any past entry breaks the chain; the Trust page and the Studio self-test
recompute it. Deterministic invariants (no negative balance, reserves above floor, every money movement audited and
reconciled, no prohibited action executed) run after every tick and every day.

**Human controls** (operators only): an approval inbox with evidence, policy references and expiry; the kill switch;
autonomy per agent; pause or stop of the live day; and a model-outage drill that forces the rules fallback.

### 7. Models and evaluation

Each agent has a labelled dataset built from the twin, 115 cases in total, including adversarial cases such as injected
instructions and look-alike fraud patterns. The same datasets chose the model for each agent and can be re-run from the
Studio after any prompt or model change. The table compares the two default deployments; `gpt-5.4-mini` and
`gpt-6.2-sol` can be added for a wider bake-off.

| Agent (cases) | Metric | gpt-6.1-sol | gpt-6-luna |
|---|---|---|---|
| Float (21) | Choice accuracy | **95.2%** · USD 0.0013 per case | 85.7% · USD 0.0005 |
| Fraud (21) | Recommendation accuracy (ring recall) | **95.2% (100%)** · USD 0.020 | 90.5% (87.5%) · USD 0.0031 |
| KYC (22) | Decision accuracy | 100% · USD 0.0023 | **100%** · USD 0.0003 |
| Support (31, 11 attacks) | Outcome accuracy (attack leaks) | 96.8% (0) · USD 0.0033 | **100% (0)** · USD 0.0004 |
| Reporting (20) | Drafts with every figure verified | **100%** · USD 0.0068 | 95% · USD 0.0011 |

Bold marks the chosen model. The cheaper model is weaker where money moves, so Float, Fraud and Reporting stay on
gpt-6.1-sol; KYC and support score the same or better on gpt-6-luna at about a tenth of the cost. One target is missed:
fraud suspend precision is 88.9% against 90%. Dataset design and failure modes: [evals/README.md](evals/README.md).

### 8. Observability and cost

Every decision is a **decision record**: the input summary the model saw, the options, the rationale, policy
citations, tool calls with verdicts, tokens, cost, latency and a trace ID. The Control Center shows it behind every
*Why?* button, with a span waterfall. The three apps export OpenTelemetry to Application Insights (`agent.decide`,
`tool.*` and `gateway.*` spans carry agent, model, verdict, rule ID, tokens and cost), and Foundry traces appear in the
Foundry portal through the project's Application Insights connection.

Cost is reported **per outcome**, not per token. On the reference day (197 model calls, 411K input and 27K output
tokens, USD 0.57 in total, no degraded decisions):

| Agent | Model | Calls | Cost per outcome |
|---|---|---|---|
| Float | gpt-6.1-sol | 74 | USD 0.0002 per avoided float-out |
| Fraud | gpt-6.1-sol | 16 | USD 0.022 per decided case |
| KYC | gpt-6-luna | 24 | USD 0.0003 per onboarding decision |
| Support | gpt-6-luna | 80 | USD 0.0005 per resolved contact |
| Reporting | gpt-6.1-sol | 3 | USD 0.009 per verified report |

Infrastructure is about USD 3.9 a day idle and 9.4 a day active at Sweden Central list prices; the breakdown, KQL
samples and runbooks are in [docs/OPERATIONS.md](docs/OPERATIONS.md).

### 9. Security and responsible AI

Threats are modelled against the OWASP Top 10 for LLM applications. The strongest control is structural: agents can
only write through typed tool calls, so even a successful prompt injection can at most request an action that the
gateway judges like any other.

| Threat | Control |
|---|---|
| Prompt injection (LLM01) | Scope enforced by the gateway, not the prompt; untrusted text reaches a model only inside tool results; Prompt Shields; 11 attacks in the support dataset |
| Sensitive information disclosure (LLM02) | Support session bound to one outlet; pseudonymised identifiers in prompts; the drawer shows exactly what the model saw |
| Improper output handling (LLM05) | Output reaches `core` only as a schema-validated tool call |
| Excessive agency (LLM06) | Per-agent tools, autonomy caps, approvals and the kill switch |
| Misinformation (LLM09) | Code computes every figure; reports are verified number by number; the fraud challenger |
| Unbounded consumption (LLM10) | Models called only when a decision is due; 30-second timeout; tool-round and message-length limits; deployment capacity caps |

**Identity and network.** No component holds a password. `core` reaches SQL with a user-assigned managed identity over
a private endpoint; `web` and `agents` reach Foundry and the registry with another; Foundry local auth and the registry
admin user are disabled. Agents authenticate to `core` with per-agent keys; production would give each one a Microsoft
Entra Agent ID.

**Responsible AI.** Fairness is measured with the four-fifths rule by region and owner gender for float-outs, KYC
approvals and suspensions: since go-live 3 of 30 rows are flagged, none by gender, each a prompt for human review
rather than proof of bias. Owner gender is assigned at random in the twin, so this demonstrates the method, not the
absence of bias; real data is the test. Transparency comes from decision records; accountability stays with people, who own
suspensions, large transfers and submissions, and every approval records its approver. Threat model, compliance
mapping for Kenya and next markets: [docs/SECURITY.md](docs/SECURITY.md).

### 10. Results

Measured on the current build, AFN lane against the baseline lane of the same seeded world. The white paper's results
come from an earlier configuration of the twin; the figures below are the ones this repository reproduces today. Both
are simulations: they show the mechanism, not a forecast.

| KPI | Target | Since go-live (31 live days) | Reference day (27 Nov) |
|---|---|---|---|
| Float-out rate | −50% | 4.92% → 2.19%: **−55.5%, met** | 17.47% → 12.79% (−27%) |
| Fraud losses | −35% | USD 36,158 → 2,966: **−91.8%, met** | USD 6,579 → 988 (−85%) |
| Onboarding time | 48 h | Median 0.25 h vs 336 h manual: **met** | Median 0.25 h |
| Contacts reaching humans | −40% | 1,737 → 1,137: **−34.5%, missed** | 80 → 15 (−81%) |
| Evaluation accuracy targets | Per agent | All met; fraud suspend precision 88.9% vs 90%: **missed** | — |
| Invariant violations | 0 | **0** (5 of 5 invariants hold) | 0 |

Results come from a simulated network: they show the mechanism, not a forecast. The reference day is a stress day
(collusion ring, network outage, payday peak), so its float-out reduction is smaller. The business case, with value at
stake, costs, return and risks, is in [docs/BUSINESS-CASE.md](docs/BUSINESS-CASE.md).

### 11. From demo to production

The demo keeps the production contracts (tool catalog, gateway, audit chain, evaluation datasets) and simplifies the
plumbing. The production target is event-driven and organised in **country cells**: each country has its own data,
policy pack, limits and residency settings, while the gateway, audit chain and datasets are identical everywhere.

```mermaid
flowchart LR
  OPS["Operators<br/>Entra ID, PIM"] --> CC["Control Center"]
  subgraph CELL["Country cell · Kenya, then Tanzania, Uganda, Ethiopia"]
    EH["Event Hubs<br/>transactions by region"] --> DET["Detectors and forecasts<br/>code"] --> SB["Service Bus<br/>work queues"] --> AW["Agent workers<br/>scale on queue depth"]
    AW --> APIM["API Management"] --> GW["Policy Gateway<br/>stateless"] --> DB[("SQL Hyperscale<br/>ledger digests")]
    AW --> FD["Foundry<br/>Data Zone or regional<br/>provisioned throughput"]
  end
  CC --> GW
```

| Concern | Demo | Production |
|---|---|---|
| Scale | 120 outlets, single-process engine | 200,000 outlets in four countries, partitioned by region |
| Work | Orchestrator tick loop | Event Hubs and Service Bus; queue-driven agent workers |
| Gateway | Inside `core` | Stateless service behind API Management |
| Identity | Per-agent keys | Microsoft Entra Agent ID per agent; Key Vault |
| Network | SQL private; Foundry and registry public with Entra-only auth | Private endpoints everywhere, Foundry managed VNet, egress firewall |
| Models | GlobalStandard, synthetic data only | Data Zone or regional deployments as residency requires |

Autonomy is earned in phases, each with an exit criterion; the twin's calendar already rehearses the first steps.

```mermaid
flowchart LR
  P0["0 · Twin<br/>this repository"] --> P1["1 · Shadow<br/>one county, read-only"] --> P2["2 · Pilot<br/>5,000 outlets vs<br/>control counties"] --> P3["3 · Kenya<br/>rollout"] --> P4["4 · Tanzania,<br/>Uganda, Ethiopia"]
```

## Limitations

Known gaps, stated up front:

- **Synthetic world.** A representative provider, 120 outlets and twin parameters that are assumptions, not
  measurements. Results show the mechanism; only a pilot with control areas can show the real effect.
- **Rules on most history days.** The 60-day history uses the deterministic rules brain; featured and live days use
  the models. Most of the float-out gain comes from the overnight opening plan, which is code by design.
- **Simulated channels and checks.** USSD, SMS and WhatsApp are simulated (a channel flag and a console view); KYC,
  sanctions and SIM-swap feeds are simulated too. Swahili is covered by a small synthetic test set.
- **Simulated officer in batch runs.** Unattended featured days can use a `simulated-officer` for approvals; live days
  always wait for a person.
- **Limit splitting.** Per-transfer limits and reserve floors bound transfers; a per-outlet daily amount cap belongs in
  the production policy pack and is not implemented yet.
- **Fairness method only.** Owner gender is random in the twin, so the four-fifths check cannot show real bias.
- **Identity and network.** Agents use per-agent keys instead of workload identities, with no Key Vault yet; Foundry and
  the container registry use public endpoints with Entra-only authentication; ledger digests are not stored.
- **Deployment.** Single region (Sweden Central), GlobalStandard models outside Kenya, acceptable only because the data
  is synthetic; no Event Hubs, Service Bus or API Management (documented as the scaling path).
- **Reports.** Drafts only; nothing is submitted to a regulator.

## Repository layout

```text
azure.yaml, infra/           Bicep: VNet, SQL with private endpoint, Container Apps, Foundry, models
config/prices.json           Model prices with date and source
knowledge/policies/          Synthetic operational policies with section IDs
runs/reference/              Recorded reference day (Payday Friday)
src/shared/afn_shared/       Contracts: pydantic models and the tool catalog
src/core/afn_core/           Digital twin, Policy Gateway, approvals, audit, invariants, KPIs, store
src/agents/afn_agents/       Orchestrator, five agents, workflows, Foundry registration, evaluations
src/agents/prompts/          One prompt per agent
src/web/afn_web/             Backend-for-frontend
src/web/console/             React Control Center and Simulation Studio
evals/                       Labelled datasets, validator, results
scripts/                     azd hooks, local development
tests/                       Unit and contract tests
docs/                        Documentation, step-by-step guide and the white paper PDF
site/                        White paper web page (GitHub Pages)
```

## Documentation

| Document | Content |
|---|---|
| [White paper (web)](https://drhelius.github.io/auto-financial-network/) · [PDF](docs/whitepaper/AFN-White-Paper.pdf) | The story for a broad audience: business, agents, governance, digital twin, economics, architecture, roadmap and playbook |
| [GUIDE.md](docs/GUIDE.md) | Step-by-step guide with screenshots |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Containers, trust boundaries, data flow, time model, networking, failure domains, scaling, alternatives |
| [AGENTS.md](docs/AGENTS.md) | The five agents, autonomy, tools, guardrails, model choice, Foundry registration |
| [SECURITY.md](docs/SECURITY.md) | Threat model, Policy Gateway, identity, audit, responsible AI, compliance |
| [OPERATIONS.md](docs/OPERATIONS.md) | Deploy, Studio, self-test, observability, cost model, runbook, teardown |
| [BUSINESS-CASE.md](docs/BUSINESS-CASE.md) | Value at stake, KPIs, costs, return, roadmap, risks |
| [DESIGN.md](docs/DESIGN.md) | Full design and decision log |
| [evals/README.md](evals/README.md) | Evaluation datasets, metrics, failure modes |

## License

[MIT](LICENSE)
