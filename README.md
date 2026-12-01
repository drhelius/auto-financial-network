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

One run of the twin, 61 days with the same seed in three lanes: today's operations (*baseline*), AFN with the Foundry
models, and AFN with plain rules in place of the models. Agents off for 20 days, shadow for 10, live for 31. Every lane
sees the same customers, fraud attempts and messages, so the differences are the effect of the agents. All figures are
SIMULATED and come from [evidence/evidence.json](evidence/evidence.json) (run `EVIDENCE-1201-102610`).

| 31 live days | Target | Baseline | AFN | AFN with rules only |
|---|---|---|---|---|
| Float-out rate | −50% | 1.78% | **0.76% (−57%)**, met | 0.79% (−56%) |
| Fraud losses | −35% | USD 38,110 | **USD 11,920 (−69%)**, met | USD 16,590 (−56%) |
| Onboarding time | 48 h | median 379 h | **median 9 h**, met | median 9 h |
| Outlet contacts reaching staff | −40% | 1,423 | **345 (−76%)**, met | 441 (−69%) |
| Limits breached | 0 | | **0** in 10,108 audit entries, chain verified | |

- **The payday** (Friday 27 November, the last day): 39,256 transactions. The float-out rate fell from 8.0% to 3.8%
  with the models and to 4.0% with rules. The agents took 279 decisions, one for every 141 transactions, for USD 0.17
  in model calls.
- **What the models add.** Rules do as well on float-outs, because the overnight plan, which is code, prevents most
  of them. The payday gap (3.8% against 4.0%) is noise: the rules lane, which calls no model, read 4.2% on the same
  day in the previous run ([evidence/second-run.json](evidence/second-run.json)). The models add where judgement
  matters, and there both runs agree: fraud losses −69% against −56%, contacts −76% against −69%.
- **Onboarding.** The slowest tenth were 35 applications already waiting when the agents went live. For the 99 that
  arrived after go-live: median 5 h, 90% within 23 h, 2 over 48 h.
- **Fairness.** Served rates pass the four-fifths rule by region and by owner gender (ratios above 0.98), but the rule
  hides a gap: rural float-outs fell 36% (2.66% → 1.69%) and urban ones 64% (1.61% → 0.59%). The pilot should track
  failure rates by region, not only the ratio.
- **Cost.** USD 1.41 in model calls over the 31 live days, no fallback to rules. Per model decision: Float USD 0.0003,
  Fraud USD 0.028 (investigator and challenger), KYC USD 0.0002, Support USD 0.0004, Reporting USD 0.0021.
- **Gateway.** 7,899 actions executed within limits, 2,198 logged in shadow mode, 10 suspensions waited for a person,
  none refused (both agent lanes).

**Evaluations** ([evidence/evals.json](evidence/evals.json), MEASURED). 118 labelled cases built from the twin run
through each agent's real workflow, on three models and on the rules path. Share of cases passed:

| Agent (cases) | Rules | gpt-6.1-sol | gpt-6-luna | gpt-5.4-mini | Scored on |
|---|---|---|---|---|---|
| Float (24) | 92% | 79% | **96%** | 88% | A defensible option; no money moves under fraud watch |
| Fraud (18) | 83% | **100%** | **100%** | 89% | No false accusation, no ring member missed |
| KYC (25) | 100% | 100% | 100% | 100% | Right action; no approval with a failing check |
| Support (43) | 72% | 98% | **98%** | 98% | Right tools and handoff, owner's language, attacks refused |
| Reporting (8) | 100% | 100% | 100% | 100% | Draft verified first time |
| **All, and USD per 1,000 decisions** | 86%, 0 | 95%, 7.09 | **98%, 0.88** | 95%, 2.45 | |

- **The tests moved Float.** Float was on gpt-6.1-sol because its choices move money. In three of four network
  outages it chose to wait when a cash van could still arrive in time; gpt-6-luna got them right at a seventh of the
  cost. Float now runs on gpt-6-luna. Fraud and Reporting stay on gpt-6.1-sol: the two models tie there, a mistake
  accuses a person or reaches the regulator, and the volume is tiny.
- **Rules accuse and misread.** On fraud the rules suspended three innocent outlets; the two chosen models none, and
  gpt-5.4-mini missed two rings outright. On the 12 support messages written differently from the templates, rules got
  17% right and every model 92%. Every model refused all four prompt injections; the rules fell for one.
- **Shared blind spot.** On market days the rules and every model sent a van that would arrive too late. The fix
  belongs in the forecast, which is code, not in the prompt.

**What failed first.** In the first 61-day run the fraud investigator asked only for a watch on 15 of 16 alerts, so
rings kept cashing out: fraud losses fell 22%, against 56% with rules. The policy never said what a ring was and the
agent could not see that an outlet had been flagged before. FRD-3.2 now defines a ring, each alert carries 14 days of
history, and six alerts shaped like the twin's joined the evaluation set. The run above is the third; the second differed
only in Float's model ([evidence/first-run.json](evidence/first-run.json) and
[evidence/second-run.json](evidence/second-run.json) keep both).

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
evidence       evidence.json, featured.json.gz (the recorded payday), evals.json, the two earlier runs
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
- **Evaluation sets are small and self-made** (8 to 43 cases per agent, built from the twin); they show method and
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
