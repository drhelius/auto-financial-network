# Autonomous Financial Network (AFN)

**Governed AI agents for mobile-money agent networks, on Microsoft Azure and Microsoft Foundry.**

A mobile-money provider serves its customers through thousands of small shops, called outlets, where cash becomes
mobile money and back again. When an outlet runs out of banknotes or e-float, the customer is turned away: a
float-out. Fraud rings exploit new outlets, onboarding takes weeks and outlet calls fill the contact centre, and all of
it grows with the network. AFN asks whether AI agents can run those routine decisions without taking control away from
people, and answers with a working proof of concept built on three ideas:

1. **Code predicts, agents act, code and people govern.** Code forecasts demand, scores risk and prices every option;
   an agent chooses among the priced options and explains why. No amount, limit or reported number comes from a model.
2. **A Policy Gateway outside every prompt.** Every action an agent requests passes one checkpoint in code that
   enforces limits, autonomy levels and human approvals, and writes a hash-chained audit trail. People keep the kill
   switch and every suspension.
3. **Autonomy earned with evidence.** A digital twin runs the same days with and without the agents (agents off, then
   shadow, then live), so every result is a measured difference, not a claim.

Five agents share the work: **Float** keeps cash and e-float where customers need it, **Fraud** investigates rings,
**KYC** onboards new outlets, **Support** answers owners in Swahili, English or Sheng, and **Reporting** drafts the
regulator's reports.

The **[white paper](https://drhelius.github.io/auto-financial-network/)** ([PDF](docs/whitepaper/AFN-White-Paper.pdf))
tells the story for a broad audience. This README covers what the system does, how it is built and how to run it.
The provider is a representative scenario and all data is synthetic.

![The AFN Control Center on a simulated payday](docs/img/overview.png)

## What you see

The **Control Center** shows one simulated payday in two lanes with the same customers: *without AFN* (today's
operations) and *with AFN*. Every page asks one question and answers it with at most three numbers, one picture and the
agent's latest decisions, each with a **Why?** that tells the decision step by step.

| Page | Question |
|---|---|
| Overview | What is happening in the network right now? The four targets, the map, the five agents, the live feed and any decision waiting for a person |
| Float | Does every outlet have cash when customers arrive? |
| Fraud | Who decides a suspension, and is it explained? The ring, the evidence, the challenger's view, and Approve / Reject |
| KYC | How fast is a new outlet onboarded? |
| Support | Do owners get answers in their language? WhatsApp, SMS and USSD |
| Reports | Is the regulator's report right? Every figure computed by code |
| Twin | How do we know it works? 61 days, agents off → shadow → live |
| Trust | Can we trust every action? Gateway verdicts, audit chain, cost per outcome, fairness |

The **Studio** (operators only) drives the demo: start or replay a day, run to a time, inject events (a payday rush, a
fraud ring, a Swahili message, a prompt injection, an outage), set each agent's autonomy, drill a model outage and pull
the kill switch. [docs/DEMO.md](docs/DEMO.md) is a 15-minute script.

## How it works

```mermaid
flowchart LR
  P([People]) -->|Entra ID| W[web<br/>Control Center · Studio]
  W --> C[core<br/>twin · forecasts · pricing<br/>Policy Gateway · audit]
  W --> A[agents<br/>five Agent Framework workflows]
  A -->|work · views · tools| C
  A -->|managed identity| F[(Microsoft Foundry<br/>prompt agents)]
  C -->|private endpoint| S[(Azure SQL<br/>ledger table)]
```

- **web** signs people in and serves the screens. It never calls a model.
- **agents** pulls work from core, runs each agent's workflow and asks the agent's Foundry prompt agent to choose.
  It can look and ask; it cannot change anything by itself.
- **core** runs the digital twin, the forecasts and the pricing, enforces the gateway and keeps the audit trail. It is
  the only part that changes anything, and it never calls a model.

| Agent | Level | The model decides | Pattern |
|---|---|---|---|
| Float | L3 · acts within limits | Which priced option (transfer, cash visit, wait) and the owner's SMS | Fixed workflow, one replan |
| Fraud | L2 · recommends | The case (investigator) and the innocent explanation (challenger) | Reflection; a person decides |
| KYC | L3 · acts and escalates | Approve, ask for information or escalate | State graph; code blocks unsafe approvals |
| Support | L3 · own outlet only | The answer, in the owner's language, and the handoff | Conversation with handoffs |
| Reporting | L4 · drafts only | The narrative, with placeholders for every figure | Generate, then verify |

The gateway checks every action in order: kill switch → identity and scope → schema → hard limits → autonomy level →
approval rules → idempotency. Verdicts: executed, waiting for a person, refused with a rule, or shadow.

Details: [Architecture](docs/ARCHITECTURE.md) · [Agents](docs/AGENTS.md) · [Security](docs/SECURITY.md).

## Results

RESULTS

## Deploy

Prerequisites: an Azure subscription with model quota in Sweden Central (`gpt-6.1-sol`, `gpt-6-luna`), the
[Azure CLI](https://aka.ms/installazurecli) and the [Azure Developer CLI](https://aka.ms/azd) 1.39 or later.

```sh
az login
azd up
```

About ten minutes: three container apps in a private network, a Foundry project with the models, Azure SQL with a
ledger table, Application Insights, managed identities and Entra ID sign-in. Open the URL it prints, then `/studio`.
[docs/OPERATIONS.md](docs/OPERATIONS.md) covers settings, observability, the runbook and costs.

### Run it on a laptop

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e src/shared -r src/core/requirements.txt -r src/agents/requirements.txt -r src/web/requirements.txt
scripts/dev.sh
```

Open http://localhost:8000. Without `AZURE_AI_PROJECT_ENDPOINT` the agents decide with rules and say so on every
decision.

### Reproduce the evidence

```sh
python scripts/evidence.py                                        # 61 days, three lanes → evidence/
python scripts/evals.py --models gpt-6.1-sol,gpt-6-luna,gpt-5.4-mini  # → evidence/evals.json
```

## Repository

```
src/core       twin, forecasts, pricing, Policy Gateway, audit (FastAPI)
src/agents     orchestrator, five workflows, Foundry client, prompts (FastAPI, Agent Framework)
src/web        sign-in and API proxy (FastAPI) + the Control Center and Studio (React)
src/shared     contracts: tool catalogue, autonomy levels, messages
knowledge      policy clauses the agents cite
evidence       evidence.json, featured.json.gz (the recorded payday), evals.json
evals          evaluation cases, generated from the twin
infra          Bicep for azd
scripts        dev.sh, evidence.py, evals.py, azd hooks
docs           architecture, agents, security, operations, demo, business case, white paper
```

## Limitations

Stated up front, because they matter:

- **It is a simulation.** The network, the customers and the fraudsters are synthetic and their parameters are
  assumptions; the results show the mechanism, not a forecast. Only a pilot against control counties shows the real
  effect.
- **People are simulated in the evidence run.** A simulated compliance officer decides approvals during the 61 days;
  in a live run a person decides every suspension.
- **Evaluation sets are small and self-made** (12 to 43 cases per agent, built from the twin); they show method and
  direction, not production accuracy.
- **Gender fairness is a method demonstration**: owner gender is random in the twin.
- **Channels are simulated**: messages arrive as USSD, SMS or WhatsApp with their length limits, but no telecom is
  connected.
- **POC plumbing**: one key per agent instead of Entra Agent ID, the gateway inside core with one replica, agents
  pulling work over HTTP instead of Event Hubs and Service Bus. [Architecture §8](docs/ARCHITECTURE.md#8-from-poc-to-production)
  shows the production path.

## Documentation

| Document | For |
|---|---|
| [White paper](https://drhelius.github.io/auto-financial-network/) | Executives and architects: the case, the design and the playbook |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, contracts, trust boundaries, failure, scaling, choices |
| [docs/AGENTS.md](docs/AGENTS.md) | The five agents, workflows, tools, fallbacks, evaluation |
| [docs/SECURITY.md](docs/SECURITY.md) | Threat model, gateway rules, identity, audit, responsible AI, compliance |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Deploy, run, observe, runbook, cost |
| [docs/DEMO.md](docs/DEMO.md) | The 15-minute demo |
| [docs/BUSINESS-CASE.md](docs/BUSINESS-CASE.md) | Value at stake, costs, ROI, adoption path |

## License

[MIT](LICENSE)
