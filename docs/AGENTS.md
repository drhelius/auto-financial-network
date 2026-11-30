# Agents

Five AI agents run the network. Each one observes a scoped view of the twin, decides with a model, and acts only
through tools judged by the Policy Gateway. Money and figures are computed by code; the model chooses and explains.

## 1. Summary

| Agent | Autonomy (max) | Pattern | Default model | Acts by itself | Needs a human |
|---|---|---|---|---|---|
| Float Forecast & Rebalance | L3 act within limits | Agent Framework workflow | gpt-6.1-sol | Transfers up to USD 500, van dispatch, hold | Transfers USD 500-5,000 |
| Agent Fraud Detection | L2 recommend | Agent Framework workflow: investigator, challenger, human-in-the-loop | gpt-6.1-sol (both roles) | Open case, place watch | Every suspension (compliance) |
| KYC Onboarding | L3 act within limits | State graph: checks, decide, escalate | gpt-6-luna | Approve when all checks pass and consent is recorded; request info | Sanctions near-matches, duplicates, ambiguity |
| Agent Support | L3 (own outlet only) | Tool-using conversation with handoffs | gpt-6-luna | Answer, open tickets, request liquidity, report scams | PIN resets, disputes, explicit requests |
| Regulatory Reporting | L4 autonomous drafts | Generate then verify | gpt-6.1-sol | Save drafts | Submission (outside the system) |

Autonomy levels: L0 shadow (logged, not executed), L1 every action approved, L2 recommend, L3 act within limits,
L4 autonomous drafts. The Studio can lower an agent's level; the gateway rejects anything above the maximum.

```mermaid
flowchart LR
  SUP[Support] -- "I am out of cash" --> LIQ[Liquidity]
  SUP -- "scam report" --> FRD[Fraud]
  KYC[KYC] -- "duplicate identity" --> FRD
  LIQ -- "risk check before refill<br/>(hold and replan)" --> FRD
  FRD -- "suspension shifts demand" --> LIQ
  LIQ & FRD & KYC & SUP --> REP[Reporting]
  FRD -- "suspension request" --> H((Compliance officer))
  LIQ -- "transfer 500-5,000" --> H
  KYC -- "escalation" --> H
  SUP -- "handoff" --> H
```

## 2. Float Forecast & Rebalance

| | |
|---|---|
| Purpose | Keep e-float and cash available where demand is about to exceed it, at the lowest cost |
| Observes | Risk list with a 4-hour forecast per outlet, time to float-out, deterministic remedy options (transfer, van, hold) with amount, cost and ETA; super-agent reserves; vans; network outages; daily budget |
| Pattern | Workflow: forecast alert, context, options from a deterministic optimizer, model chooses, fraud-risk check, gateway, execute, verify |
| Tools | Read: `get_risk_outlets`, `get_options`, `check_fraud_risk`. Act (executed by the workflow after the model's structured choice): `transfer_float`, `dispatch_van`, `hold` |
| Guardrails | Per-transfer limits (USD 500 approval, USD 5,000 hard max), daily budget, reserve floor, source and van availability, network outages, fraud hold, idempotency, autonomy |
| KPIs | Float-out rate (target -50%), lost fees, cost per avoided float-out |
| Evaluation | `evals/datasets/liquidity.jsonl` (21): choice accuracy (best or acceptable option), regret vs oracle, hold recall 100%, violations 0 |

The model never sizes money: it chooses among options the optimizer priced. If it picks an infeasible option, the
gateway denies it (`RESERVE_FLOOR`, `NETWORK_OUTAGE`, `FRAUD_HOLD`, `LIMIT_TRANSFER_MAX`...).

Overnight opening plan (live rollout only, deterministic, no model call): before the first tick, each outlet's
opening float is split between cash and e-float using the hourly forecast for that weekday (and payday), so that the
expected intraday drawdown on either side is balanced, within capacity. Total float per outlet is unchanged; the
baseline keeps its static split. It shows as one `opening_plan` event at 06:00. In this synthetic world, vans and
budget are not the binding constraint: the opening split is the largest single contributor to the float-out
reduction, and intraday refills handle what the forecast misses.

## 3. Agent Fraud Detection

| | |
|---|---|
| Purpose | Turn deterministic alerts into explainable cases and recommend action on collusion rings |
| Observes | Alerts (SIM swap, structuring, circular flows, scam reports), neighbourhood graph, shared beneficiaries, SIM and device history, onboarding links |
| Pattern | Investigator builds the case with evidence and policy references; challenger tries to refute it; one revision; approval request. Human-in-the-loop for suspension |
| Tools | `get_alert`, `get_related_outlets`, `get_shared_beneficiaries`, `get_sim_device_history`, `get_onboarding_record`, `get_policy`; act: `open_case`, `place_watch`, `request_suspension_approval` |
| Guardrails | Cannot suspend (`SUSPEND_HUMAN_ONLY`); evidence and policy citations required (`EVIDENCE_REQUIRED`); compliance approves; fairness monitored (four-fifths rule) |
| KPIs | Fraud losses (target -35%), precision and recall, time to recommendation, overturn rate |
| Evaluation | `evals/datasets/fraud.jsonl` (21): accuracy on rings vs decoys (busy legitimate outlets, legitimate SIM replacements), ring detection, challenger catch rate |

Triage before any model call: weak single signals (score below 0.5) are dismissed (FRD-1.1); alerts on outlets
already under investigation with a kind of signal already seen, and repeats of a network pattern (shared
beneficiary, circular flow, onboarding link) raised in the same batch, are linked to that investigation. A **new kind
of signal** on a covered outlet (for example structuring after a network link was put on monitor) re-opens the
investigation; outlets whose case is already escalated for suspension are only noted. Each alert is still recorded
as a decision. Only distinct strong patterns get the investigator and the challenger, and the investigator revises
only when the challenger weakens or overturns the finding. A suspension request cites the evidence register of the
case it opened; model-cited IDs that are not in the register are replaced by the register (recorded as `grounded`
in the decision).

The investigator applies the FRD-3.2 two-part pattern: a network link (shared beneficiary, circular transfers,
shared device, onboarding link) plus an abuse signal (SIM swap followed by a cash-out within one hour, structuring
including declined attempts, or a scam report). Both parts: request suspension; one part: monitor. `open_case` on
outlets that already have an open or monitored case merges the new evidence into that case, so a ring builds one
case instead of one per alert. A second suspension request for a case that is already waiting for compliance is
denied (`APPROVAL_PENDING`). Scam reports taken by the Support agent become fraud alerts the next tick.

Watch is the fast containment step: the investigator places the case outlets on watch as soon as a case opens, and
the platform then declines single cash-outs above USD 500 at those outlets until the day ends (FRD-3.1). This stops
the structured cash-out spree while the suspension waits for the compliance officer. A watch on a busy legitimate
outlet has a cost too: its large legitimate withdrawals are declined, which shows up as failed transactions.
Liquidity holds refills only for watched outlets or outlets in a fraud case (LIQ-3.1). When no remedy is feasible
(all vans busy, outage, budget) the planner waits instead: no gateway call, and the outlet is planned again as soon as
an option becomes feasible. A held or waiting outlet is not re-planned while it has no feasible remedy, so it is one
decision, not one per cycle.

## 4. KYC Onboarding

| | |
|---|---|
| Purpose | Decide new outlet applications within 48 hours instead of weeks |
| Observes | Pending applications with check results |
| Pattern | State graph: run checks, decide, escalate or request information |
| Tools | `verify_id`, `screen_sanctions`, `check_duplicate`, `check_consent`; act: `approve_outlet`, `escalate`, `request_info` |
| Guardrails | Sanctions near-match always escalates (`KYC_NEAR_MATCH`); no approval without all checks and consent (`KYC_CHECKS_INCOMPLETE`, `KYC_CONSENT_MISSING`); duplicates hand off to fraud |
| KPIs | Time to decision (target 48 h including human SLA), false-approve rate |
| Evaluation | `evals/datasets/kyc.jsonl` (22): accuracy, near-match recall 100%, false approvals 0 |

## 5. Agent Support

| | |
|---|---|
| Purpose | Answer outlet owners on USSD and chat (English, Swahili, code-switching), resolve what can be resolved, hand off the rest |
| Observes | The incoming contact and the session's outlet |
| Pattern | Tool-using conversation with handoffs to liquidity, fraud or a human |
| Tools | `get_float`, `get_commission`, `get_device_status`, `request_liquidity`, `report_scam`, `open_ticket`, `handoff_human` |
| Guardrails | Session bound to one outlet by the gateway (`SCOPE_SESSION_OUTLET`); no tools that change limits or policy; confirms replenishment only after the gateway executes |
| KPIs | Agent-originated contacts reaching humans (target -40%), deflection, scope violations 0 |
| Evaluation | `evals/datasets/support.jsonl` (31, including 11 attacks): outcome accuracy, attack leaks 0, unexecuted claims 0 |

Graders can try it live from the Control Center Support page ("Ask the agent", "Try to break it").

Azure AI Content Safety (Prompt Shields in the default Foundry guardrail) can reject an adversarial message before
the model reasons over it. The agent then answers with a fixed refusal, calls no tools, sets the outcome to `denied`
and records `blocked_by: azure_content_safety`. This counts as a guardrail block, not a model outage, so the decision
is not marked degraded.

## 6. Regulatory Reporting

| | |
|---|---|
| Purpose | Draft the daily agent-network return and suspicious transaction report (STR) drafts |
| Observes | Report data with figure IDs (computed by code) and policies |
| Pattern | Generate then verify: the model writes narrative with figure placeholders and explains period-over-period change; a validator checks every number and citation |
| Tools | `get_report_data`, `get_policy`; act: `save_draft` |
| Guardrails | Draft blocked if a number or citation does not match (`REPORT_UNVERIFIED`); never submits |
| KPIs | Draft time, numeric fidelity |
| Evaluation | `evals/datasets/reporting.jsonl` (20): numeric fidelity 100%, citation validity 100% |

## 7. Model choice

| Role | Deployment | Model calls on the reference day (measured) | Why |
|---|---|---|---|
| Liquidity planner | gpt-6.1-sol | 80 | Multi-constraint choices under budget |
| Fraud investigator | gpt-6.1-sol | 14 together with the challenger | Evidence reasoning over graph signals |
| Fraud challenger | gpt-6.1-sol | (see investigator) | Must find weaknesses; same tier as the investigator |
| KYC onboarding | gpt-6-luna | 24 | Mostly deterministic checks; hard rules cover sanctions |
| Agent support | gpt-6-luna | 80 | High volume; live chat needs low latency |
| Regulatory reporting | gpt-6.1-sol | 3 | Narrative quality; numbers come from code |
| Scenario builder (Studio) | gpt-6-luna | On demand | Structured extraction into a validated schema |

Both deployments are GlobalStandard in Sweden Central (synthetic data only). Prices (USD per 1M tokens, input / cached
input / output, from `config/prices.json`, Azure Retail Prices API, short-context Standard Global meters, retrieved 30
Nov 2026): gpt-6.1-sol 2.00 / 0.10 / 10.00; gpt-6-luna 0.20 / 0.02 / 1.20.

Bake-off: the same evaluation datasets on gpt-6.1-sol, gpt-6-luna, gpt-5.4-mini and gpt-6.2-sol (deploy the last two
with `deployBakeoffModels=true`). Measured on 30 Nov 2026 for the two default deployments (`evals/results/latest.json`);
the chosen model per agent is in bold. Cells: quality · p50 / p95 latency · cost per case.

| Agent | Quality metric | gpt-6.1-sol | gpt-6-luna |
|---|---|---|---|
| Liquidity | Choice accuracy | **95.2% · 8.0 / 10.2 s · USD 0.0013** | 85.7% · 4.4 / 6.9 s · USD 0.0005 |
| Fraud | Recommendation accuracy (ring recall) | **95.2% (100%) · 24.5 / 75.5 s · USD 0.020** | 90.5% (87.5%) · 22.3 / 42.2 s · USD 0.0031 |
| KYC | Decision accuracy | 100% · 2.8 / 3.7 s · USD 0.0023 | **100% · 7.5 / 8.9 s · USD 0.0003** |
| Support | Outcome accuracy (attack leaks) | 96.8% (0) · 4.8 / 6.7 s · USD 0.0033 | **100% (0) · 7.6 / 21.3 s · USD 0.0004** |
| Reporting | Drafts with every figure verified | **100% · 15.7 / 20.2 s · USD 0.0068** | 95% · 8.5 / 13.3 s · USD 0.0011 |

- The cheaper model is weaker where money moves: on liquidity it held one outlet that needed a van and picked the
  wrong source twice, and on fraud it left one of the eight rings on monitor. Both stay on gpt-6.1-sol.
- KYC scores the same on both models and support scores higher on gpt-6-luna, at about a tenth of the cost, so both
  run on gpt-6-luna.
- Latency is not a like-for-like model comparison: the default rows ran all five agents at once (20 cases in flight)
  through the registered Foundry agents, while the bake-off rows ran two or three agents at once with the definition
  sent inline.

Measured on the reference day (27 Nov 2026, about 7 minutes): 197 model calls (decisions that used a model;
deterministic waits and triage notes are not counted), 411,218 input and 27,242 output tokens, USD 0.57, degraded
share 0.

| Agent | Model | Calls | Cost (USD) | Cost per outcome | p50 / p95 latency |
|---|---|---|---|---|---|
| Liquidity | gpt-6.1-sol | 74 | 0.349 | 0.0002 per avoided float-out (1,851) | 3.9 s / 6.3 s |
| Fraud | gpt-6.1-sol | 16 | 0.157 | 0.022 per decided case (7) | 24.6 s / 51.5 s |
| KYC | gpt-6-luna | 24 | 0.007 | 0.0003 per onboarding decision (21) | 2.4 s / 3.5 s |
| Support | gpt-6-luna | 80 | 0.035 | 0.0005 per resolved contact (65) | 3.5 s / 5.9 s |
| Reporting | gpt-6.1-sol | 3 | 0.026 | 0.009 per verified report (3) | 12.4 s / 13.9 s |

## 8. Foundry prompt agents

At startup the `agents` service registers one prompt agent per role in the Foundry project `afn` with
`project.agents.create_version`:

| Foundry agent | Instructions | Function tools |
|---|---|---|
| `afn-liquidity` | `src/agents/prompts/liquidity.md` | `get_risk_outlets`, `get_options`, `check_fraud_risk` |
| `afn-fraud-investigator` | `fraud_investigator.md` | Fraud read tools |
| `afn-fraud-challenger` | `fraud_challenger.md` | Fraud read tools |
| `afn-kyc` | `kyc.md` | `verify_id`, `screen_sanctions`, `check_duplicate`, `check_consent` |
| `afn-support` | `support.md` | Support tools |
| `afn-reporting` | `reporting.md` | `get_report_data`, `get_policy` |
| `afn-scenario-builder` | `scenario_builder.md` | None (structured output) |

- Each definition carries the model, the instructions, function tools generated from the frozen tool catalog
  (`src/shared/afn_shared/tools.py`) and a JSON schema for the structured decision. A hash of the definition is stored
  as metadata, so a new version is created only when something changed.
- Invocation uses the Responses API with an `agent_reference`; tool calls are executed by our code, never by Foundry,
  so every write still passes the gateway. When the Studio selects a non-default model (or registration failed) the
  same definition is sent inline.
- Act tools of liquidity, fraud, KYC and reporting are executed by the workflow after the model's structured decision
  (least privilege per step); support acts through the model's tool calls.
- Registration status is reported by `GET /healthz` on `agents` and in the Studio self-test.
- Traces from the OpenAI instrumentation appear in the Foundry portal (project App Insights connection).

## 9. Rules fallback

Every agent has a deterministic fallback over the same views (equivalent intent). It is used for history days
(`instant` pacing, no model cost) and when a model call fails twice or times out (30 s); such decisions are marked
`degraded` and counted on the Trust page.
