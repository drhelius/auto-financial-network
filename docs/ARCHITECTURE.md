# Architecture

AFN is a digital twin of an agent network (outlets, super-agents, cash vans) operated by five AI agents. Agents decide;
code computes money; a Policy Gateway enforces limits; humans keep authority. This document describes how the demo is
built and how it would grow into production. Design decisions and their IDs (D1-D16) are in [DESIGN.md](DESIGN.md).

## 1. Context

```mermaid
flowchart LR
  U["Presenter / operator<br/>(Entra sign-in)"] --> AFN["AFN on Azure<br/>3 container apps"]
  AFN --> F["Microsoft Foundry<br/>5 prompt agents, 2 model deployments"]
  AFN --> S[("Azure SQL<br/>system of record")]
  AFN -.-> O["Application Insights<br/>Log Analytics"]
  F -.-> O
```

| Actor | Uses | Authority |
|---|---|---|
| Viewer (any signed-in tenant user) | Control Center (`/`) | Read only |
| Operator (UPN in `AFN_OPERATORS`, deployer by default) | Control Center and Simulation Studio (`/studio`) | Approve, reject, kill switch, autonomy, inject scenarios, start days |
| AI agents | Scoped observations and gateway tools | Act within the action matrix; never approve, change controls or policy |
| Simulated officer | Approvals during unattended batch generation | Same hard limits as a human; labelled `simulated-officer` |

## 2. Containers

```mermaid
flowchart LR
  subgraph Users
    P[Presenter / grader<br/>Entra sign-in]
  end
  subgraph VNET["VNet 10.40.0.0/16"]
    subgraph CAE["Container Apps environment (snet-apps /23)"]
      W["web (public, Easy Auth)<br/>Control Center + Studio + BFF"]
      A["agents (internal)<br/>orchestrator + pacer, 5 agents,<br/>Agent Framework workflows, brain"]
      C["core (internal)<br/>twin (baseline + AFN lanes), Policy Gateway,<br/>approvals, audit, invariants, calendar"]
    end
    PE[("Private endpoint<br/>snet-private-endpoints")]
  end
  S[("Azure SQL Database<br/>public access disabled<br/>ledger audit table")]
  F[("Microsoft Foundry<br/>5 prompt agents<br/>gpt-6.1-sol, gpt-6-luna")]
  O[("Application Insights<br/>Log Analytics")]
  P --> W
  W -- "web key + user identity" --> C
  W -- "start day, live chat, scenarios" --> A
  A -- "per-agent keys: observe, tools" --> C
  C --> PE --> S
  A -- "Responses API, managed identity" --> F
  W & A & C -. OpenTelemetry .-> O
```

| Container | Size | Ingress | Owns | Never |
|---|---|---|---|---|
| `web` | 0.5 vCPU, 1 GiB | External, Easy Auth (Entra) | React Control Center and Studio; BFF forwarding user and role | Holds agent keys; calls tools |
| `agents` | 1 vCPU, 2 GiB | Internal | Orchestrator and pacer; five agents; workflows; brain (`foundry` or `rules`); scenario builder; chat; telemetry and cost; eval runner | Writes except through gateway tools; holds state of record |
| `core` | 1 vCPU, 2 GiB | Internal | World and calendar; simulation engine (both lanes); scoped observations; Policy Gateway; approvals; controls; audit; invariants; KPIs; fairness; SQL access | Calls models |

All three run with min replicas 1 on the Consumption workload profile, listen on port 8000 and are built remotely by azd
into a Basic container registry.

The model is called only when a decision is due (a forecast shortage, a fraud alert, an application, a contact, a
report), never per transaction. The Trust page shows transactions per model call.

## 3. Trust boundaries

```mermaid
flowchart LR
  B[Browser] -- "1. Entra sign-in (Easy Auth)" --> W[web]
  W -- "2. web key + X-AFN-User / X-AFN-Role" --> C[core]
  W -- "2. web key" --> A[agents]
  A -- "3. one key per agent" --> C
  C -- "4. managed identity, private endpoint" --> S[(SQL)]
  A -- "5. model output = untrusted input" --> C
```

| # | Boundary | Control |
|---|---|---|
| 1 | Browser to `web` | Entra sign-in; roles from `AFN_OPERATORS`; `/healthz` is the only anonymous path |
| 2 | `web` to `core` and `agents` | Web key (`X-AFN-Key`) plus forwarded identity; only this key approves, changes controls, injects scenarios or starts days; mutations need `operator` |
| 3 | `agents` to `core` | One key per agent; the key, not the request body, sets identity and scope |
| 4 | `core` to SQL | User-assigned identity `id-core` is the SQL Entra admin; no passwords; private endpoint; public network access disabled |
| 5 | Model to system of record | Output reaches `core` only as a typed tool call, schema-validated and judged by the gateway |

Details and threats: [SECURITY.md](SECURITY.md).

## 4. Data flow: one decision

```mermaid
sequenceDiagram
  participant O as agents (orchestrator)
  participant C as core
  participant F as Foundry
  participant G as Policy Gateway (in core)
  participant S as SQL
  O->>C: POST /days/{date}/tick
  C-->>O: TickResult (due work: risk outlets, alerts, applications, contacts, reports)
  O->>C: GET /days/{date}/observe/{agent}/{view}
  O->>F: Responses API (prompt agent, function tools)
  F-->>O: tool call(s)
  O->>G: POST /days/{date}/tools/{tool} {decision_id, idempotency_key, args, rationale}
  G->>G: kill switch, scope, schema, hard rules, autonomy, approval, idempotency
  G->>S: execute + append audit entry (hash chain)
  G-->>O: verdict executed / denied / pending_approval / shadow + rule_id
  O->>C: POST /days/{date}/decisions (DecisionRecord: tokens, cost, latency, spans)
```

The web app polls `GET /days/{date}/events?after_seq=` every 1-2 s; there is no push channel (D8).

## 5. Time model

| Pacing | Used for | Brain | Speed |
|---|---|---|---|
| `instant` | 60-day history backfill | Rules (no model calls) | Target under 2 s per simulated day for 120 outlets |
| `batch` | Featured days ("Payday Friday") | Live models; 30 s timeout then rules fallback (`degraded`) | Target under 10 minutes per day |
| `paced` | Live day | Live models | One tick every N s (default 10 s: a day in about 11 minutes) |

- Tick = 15 simulated minutes; operating day 06:00-22:00 = 64 ticks. Overnight settlement resets floats;
  suspensions carry over until the seven-day compliance review reopens the outlet (FRD-4.2), watches lapse at day end.
- Calendar: history days 1-20 AFN off, 21-30 shadow (L0, logged not executed), 31 onwards live; reference featured
  day as day 61 (imported on first start); live day after the last stored day.
- Common random numbers: demand, fraud, contacts and applications come from seeded streams independent of actions, so
  the baseline and AFN lanes see the same world and the difference is attributable to the agents.
- Only one open day at a time.

Measured: backfill of 60 days plus the reference day import about 40 s on Azure SQL (12-18 s on local SQLite); a
featured day with live models about 7 minutes (197 model calls).

## 6. Private networking

| Item | Value |
|---|---|
| VNet | `10.40.0.0/16` |
| `snet-apps` | `10.40.0.0/23`, delegated to `Microsoft.App/environments` |
| `snet-private-endpoints` | `10.40.2.0/24` |
| SQL | Private endpoint, private DNS zone `privatelink.database.windows.net` linked to the VNet; public access disabled; Entra-only |
| Container Apps environment | VNet-integrated, external; only `web` has external ingress |
| Foundry, ACR | Public endpoints, Entra-only (`disableLocalAuth`; ACR admin disabled) so the portal and azd remote builds work (D16) |

Production path: private endpoints for Foundry, ACR and Key Vault; Foundry managed VNet; API Management in front of the
gateway; egress through a firewall.

## 7. Data store

Azure SQL (Standard S1 by default) owned by `core`; schema created at startup.

| Table | Content |
|---|---|
| `sim.world`, `sim.towns`, `sim.outlets`, `sim.super_agents` | World definition and slowly changing outlet state |
| `sim.days`, `sim.day_frames`, `sim.events` | Calendar, KPIs per lane, compressed frames, event stream |
| `ops.decisions` | DecisionRecords (rationale, tool calls, tokens, cost, latency, trace ID) |
| `ops.cases`, `ops.applications`, `ops.contacts`, `ops.reports` | Agent work items |
| `ops.approvals`, `ops.control` | Approval inbox; kill switch, autonomy, pace |
| `ops.audit_log` | Append-only ledger table with hash chain |
| `ops.invariants` | Deterministic checks per day |

Local development and tests use the same store interface over SQLite.

## 8. Failure domains

| Failure | Effect | Behaviour |
|---|---|---|
| Model call fails or times out | One decision missing | Retry once, then rules brain, marked `degraded` in UI and telemetry |
| Foundry unavailable | Day degraded | Day completes rules-only with a banner; history and reference day unaffected |
| `agents` restarts during a day | Open day interrupted | Day marked `interrupted`; Studio offers resume from the last completed tick |
| `core` restarts | Brief unavailability | State reloads from SQL |
| SQL unavailable | Writes fail | `core` returns 503; agents pause; UI banner |
| Telemetry backend down | No traces | Best-effort exporter; no user impact |

## 9. Scaling path

The demo runs 120 outlets (Studio: 60-300). Engine throughput (rules brain, instant pacing, SQLite, one laptop core,
`scripts/bench_engine.py`): 0.22 s per simulated day at 120 outlets, 1.4 s at 1,000 and 21 s at 10,000. The engine is
single-process by design; the production path below partitions it.

| Concern | Demo | Production (200,000 outlets, four countries) |
|---|---|---|
| Transaction ingest | In-process engine | Event Hubs, partitioned by region |
| Commands and work | Orchestrator tick loop | Service Bus queues; agents as queue-driven workers |
| Gateway | Inside `core` | Stateless service over a shared store, behind API Management |
| Store | Azure SQL S1 | SQL Hyperscale or partitioned per country; ledger digests to immutable storage |
| Identity | Per-agent keys | One Entra workload (agent) identity per agent; Key Vault |
| Models | GlobalStandard | Data Zone or regional deployments as data residency requires; provisioned throughput for peaks |
| Region | Sweden Central (synthetic data) | Country cells; South Africa North as candidate (no Azure region in Kenya) |

## 10. Alternatives considered

| Decision | Rejected | Why |
|---|---|---|
| 3 containers | 6 microservices; monolith | One meaningful trust boundary plus a UI without agent credentials |
| Azure SQL (private) | Cosmos DB, PostgreSQL Flexible Server, Blob only, in-memory | Proven under private-endpoint and Entra-only policies; ledger tables give tamper-evident audit; relational KPIs and trends |
| Polling | SSE, SignalR, Web PubSub | Near real time is enough |
| One engine, three pacings | Separate history generator | One code path, consistent numbers |
| Rules brain for history | Live models for history | Months of decisions would cost hours and money; labelled clearly |
| Agent Framework for liquidity and fraud | Agent Framework everywhere; LLM supervisor | Explicit workflows where control and approvals matter; simple loops elsewhere |
| Prompt agents run from Container Apps | Foundry hosted agents | Simpler deploy; gateway stays under our control |
| GlobalStandard | DataZoneStandard, Standard | Throughput and availability; synthetic data only |
| Sol + Luna | mini + nano | Quality first; bake-off validates |
| SVG map | Azure Maps | No extra resource or key |
| Policies in a tool | Azure AI Search | A few short documents; retrieval adds nothing at this size |
| No API Management | APIM in front of the gateway | Adds deploy time and cost; production path |

## 11. Well-Architected mapping

| Pillar | In the demo | Production step |
|---|---|---|
| Reliability | Rules fallback per decision; degraded flag; state in SQL; resumable days; min replicas 1; health probes | Multi-zone environment; SQL zone redundancy; queue-based work; regional failover per country cell |
| Security | Easy Auth; internal ingress; per-agent keys; gateway as the only write path; SQL private and Entra-only; managed identities; audit hash chain; content filters | Agent identities, Key Vault, private endpoints everywhere, APIM, Defender for Cloud, red-team gate in CI |
| Cost optimization | Event-driven model calls; Luna for volume; rules brain for history; reference day avoids model cost on first start; small SKUs; `azd down --purge` | Cost per outcome as a release gate; provisioned throughput only where measured; autoscale to zero for non-critical apps |
| Operational excellence | One-command deploy with hooks; self-test; OpenTelemetry; Foundry traces; evaluation datasets and bake-off | CI/CD with evaluation and invariant gates; workbook and alerts; runbooks |
| Performance efficiency | Concurrent decisions within a tick; polling sized for operations views; GlobalStandard capacity | Partitioned twin, Event Hubs, worker scale rules on queue depth |
