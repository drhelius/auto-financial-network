# Architecture

AFN runs as three small applications on Azure Container Apps, with Microsoft Foundry for the models, Azure SQL for
the record and Application Insights for monitoring. The split carries the main security property:
**the part that talks to models cannot change balances, and the part that changes balances never calls a model.**

```mermaid
flowchart LR
  P([People<br/>Entra ID sign-in]) -->|1| W[web<br/>Control Center + Studio]
  W -->|2| C[core<br/>twin · forecasts · pricing<br/>Policy Gateway · audit]
  W -->|2| A[agents<br/>routing + five workflows]
  A -->|3 work, views, tools| C
  A -->|5 managed identity| F[(Microsoft Foundry<br/>6 prompt agents<br/>gpt-6.1-sol · gpt-6-luna)]
  C -->|4 managed identity<br/>private endpoint| S[(Azure SQL<br/>ledger table)]
  W & A & C -.-> M[(Application Insights)]
```

The numbers mark the five places where trust changes (section 4).

## 1. Three applications, three jobs

| App | Job | Never does |
|---|---|---|
| **web** (`src/web`) | Front door: signs people in, serves the Control Center (what the panel sees) and the Studio (operators only), passes the person and role to core | Call a model; hold model credentials |
| **agents** (`src/agents`) | Pulls work from core, routes each item to one of five agents, runs that agent's Agent Framework workflow, calls its Foundry prompt agent, executes the tools the model asks for through core, falls back to rules | Touch money, the database or another agent's tools |
| **core** (`src/core`) | Runs the digital twin (the stand-in for the provider's systems), forecasts and prices options, raises events, enforces the Policy Gateway, keeps approvals and the hash-chained audit trail, records frames for the screens | Call a model |

Where the agents live: each agent's **mind** is a versioned prompt agent in Foundry (instructions, model, tool
definitions, output schema), registered at start-up from `src/agents/afn_agents/prompts/`. Its **hands** are the
tools, which run in the agents app and reach only core's gateway. Hosting the agents inside Foundry would move the tool
calls, and so the gateway, out of our control.

## 2. Contracts

All contracts are typed in `src/shared/afn_shared/contracts.py`.

| Interface | Caller → callee | What |
|---|---|---|
| `GET /work` | orchestrator → core | Long-poll for work items: `{id, agent, kind, ref, lane, brain, tick, payload}` |
| `GET /observe/{work_id}` | orchestrator → core | Read-only view for that one item (an outlet with priced options, an alert, an application, a conversation, report figures) |
| `POST /tools/{name}` | agent → core | A typed tool call `{run_id, lane, args, decision_id, idempotency_key}`, signed with the agent's own key; returns a verdict and the checks |
| `POST /work/{id}/done` | orchestrator → core | The decision record: what it saw, options, choice, reason, steps, usage and cost |
| `/frames`, `/decisions`, `/cases`, … | web → core | One frame per simulated 5 minutes (both lanes' KPIs, outlet states, feed) plus detail views |
| `/run/*`, `/cue/*`, `/controls`, `/approvals/{id}` | web → core | Operator actions; each one audited with the person's name |

The tool catalogue fixes, for every tool, its owner agent, whether it reads or acts, its argument schema and the
autonomy level it needs to act alone. Handoffs use the same typed requests: Support's `request_refill` creates work
for Float, KYC's `refer_to_fraud` raises a fraud signal, so every handoff passes the gateway.

## 3. Follow one decision

The 09:45 Float decision on the recorded payday (`evidence/featured.json.gz`), also told in the white paper.

```mermaid
sequenceDiagram
  participant T as core · twin
  participant G as core · gateway
  participant O as agents · Float workflow
  participant F as Foundry · afn-float
  T->>T: forecast: OUT-080 runs out of cash in 3 h 50
  T-->>O: work item float_risk (GET /work)
  O->>T: GET /observe → balances, forecast, 3 priced options
  O->>F: choose (Responses API, agent_reference, structured output)
  F-->>O: option V (van), reason, SMS in Sheng
  O->>G: check_fraud_risk → no hold
  O->>G: dispatch_van (agent key, idempotency key)
  G->>G: kill switch → scope → schema → limits → autonomy → approvals → idempotency
  G->>T: execute: VAN-8 arrives at 10:55
  G-->>O: executed + checks + audit #
  O->>G: notify_owner (SMS)
  O->>T: POST /work/done (decision record)
```

Only the third step involves a model. If it is slow or down, the workflow decides with rules and flags the decision.

## 4. Where trust changes

1. **People → web.** Microsoft Entra ID sign-in. Viewers look; operators named in `AFN_OPERATORS` approve, change
   controls and use the Studio. Every change is audited with the person's name.
2. **web → core and agents.** Internal ingress only. web adds its key and the person; core checks the role.
3. **agents → core.** The orchestrator's key reads work and views; each agent's key calls only its own tools.
4. **core → Azure SQL.** Managed identity, Entra-only authentication, private endpoint, no public access.
5. **agents → Foundry.** Managed identity, no API keys, content filters with Prompt Shields. A model's answer is a
   request to check, never a command.

## 5. The digital twin

`src/core/afn_core/world.py` and `twin.py`. 120 outlets in eight towns, three super-agents, eight cash vans; a day
runs 06:00–22:00 in 5-minute ticks. Customers arrive by hour, weekday, market day and payday; fraud rings, SIM swaps,
owner messages, applications and rural network outages are part of the world. Every random draw is made once per day
and shared by all **lanes**:

- **baseline**: today's operations — owners notice late and ask for help, vans follow a call-centre queue, fraud is
  found by a weekly review, onboarding waits in an officer queue, every message reaches staff.
- **afn**: the agents act through the gateway, plus the overnight plan code computes for each outlet's cash/e-float
  split.
- **rules** (evidence runs only): the same agents with rules instead of models, to measure what the models add.

The calendar mirrors the path to production: agents off for 20 days, shadow for 10, live for 31
(28 Sep – 27 Nov 2026, ending on a payday Friday). `scripts/evidence.py` runs it and writes `evidence/`.

## 6. Data

| Store | Content |
|---|---|
| `afn.audit` | Hash-chained audit entries; append-only **ledger table** |
| `afn.docs` | Decisions, approvals, cases, conversations, applications and reports, by run |
| `afn.frames` | One frame per tick of each live run (for the screens and replays) |
| `afn.runs` | Run summaries |
| `evidence/` (repo) | `evidence.json` (61 days × lanes), `featured.json.gz` (the payday, for replay), `evals.json`, `first-run.json` and `second-run.json` (earlier runs) |

On a laptop core uses SQLite with the same tables. The twin's state lives in core's memory during a run.

## 7. Failure and recovery

| Failure | Effect | Recovery |
|---|---|---|
| Model slow, failing or blocked | That decision uses rules and says so | Automatic retry once, then rules; outage drill in the Studio |
| Prompt agent registration fails | Calls run with the same instructions inline | Re-registration every minute |
| agents app down | No new decisions; the twin keeps running today's process; work waits in core's queue | Container restart; the clock waits up to 25 s for Float decisions in live runs |
| Kill switch | No new work; every in-flight action refused | Operator turns it off |
| Azure SQL unavailable | Writes retried with back-off; core refuses to act if it cannot record | Reconnect |
| core restart | The current live run is lost; records already written stay | Start the run again from the Studio |

## 8. From POC to production

The reference implementation keeps what matters (tool catalogue, gateway, audit, test sets) and simplifies the
plumbing. Production changes how work arrives and how far it scales, not the rules:

| POC | Production |
|---|---|
| Agents pull work from core over HTTP | Transactions stream into Event Hubs; detectors raise events; Service Bus queues work; agent workers scale with the queue |
| Gateway inside core, one replica | Stateless gateway service in front of the provider's ledger, scaled out |
| One key per agent | Microsoft Entra Agent ID per agent; secrets in Key Vault |
| Twin as the provider's systems | Adapters to the provider's platform, USSD/SMS gateway and WhatsApp through API Management |
| One region, synthetic data | One cell per country (Kenya, Tanzania, Uganda, Ethiopia); pseudonymised processing in South Africa North and an in-country serving copy |

## 9. Choices, and what we rejected

| Choice | Rejected | Why |
|---|---|---|
| Container Apps | AKS; Foundry hosted agents | Three small services do not justify a cluster; hosting agents in Foundry moves tool execution out of the gateway's reach |
| Fixed routing, one event type per agent | A supervising model; free agent chat | Adds latency, cost and a new target for manipulation; harder to test |
| Models choose among priced options | Models size amounts | Nobody could check an invented amount; the gateway refuses any amount code did not price |
| Agent Framework workflows per agent (fixed workflow, reflection, state graph, conversation with handoffs, generate-then-verify) | One generic tool-calling loop | The pattern follows the risk of the job; graphs are explicit and testable |
| Azure SQL ledger table + hash chain | Plain logs; Cosmos DB; Azure Confidential Ledger | Tampering detectable by the database; no extra service for the same guarantee |
| Models only on events | A model on every transaction | Slower and dearer, adds nothing; a payday has ~40,000 transactions and a few hundred decisions |
| Two model tiers chosen by tests | One model for everything; the stronger model wherever money moves | gpt-6.1-sol where a mistake accuses a person or reaches the regulator and volume is tiny (Fraud, Reporting); gpt-6-luna for Float, KYC and Support. Float started on gpt-6.1-sol, and the evaluation moved it: gpt-6-luna passed 96% of the Float cases against 79%, at a seventh of the cost |
| Pull-based work queue in core | Push from core to agents | Back-pressure for free; agents can restart without losing work |

## 10. Observability

OpenTelemetry to Application Insights: one span per decision (`agent.float`, …) with child spans per model call
(`model.float`, tokens, attempt) and per tool call (`tool.transfer_efloat`, verdict). The decision record carries its
trace id, latency and cost, so the Trust page shows cost per decision and per customer served, and the Why? drawer
links a decision to its trace. Foundry shows the same traces through the project's Application Insights connection.
