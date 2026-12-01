# The five agents

AFN uses five narrow agents rather than one general assistant: a narrow job means fewer tools, short instructions, a
focused test set and a clear owner. Each agent is an [Agent Framework](https://learn.microsoft.com/en-us/agent-framework/)
workflow in `src/agents/afn_agents/` whose model step is a versioned **prompt agent in Microsoft Foundry**
(`afn-float`, `afn-fraud-investigator`, `afn-fraud-challenger`, `afn-kyc`, `afn-support`, `afn-reporting`), created
from `prompts/*.md` at start-up. Tools run in the agents app and reach only core's Policy Gateway.

**Code predicts. Agents act. Code and people govern.** Code forecasts, scores and prices; the model reads the
situation, chooses and explains; the gateway, the approvals and the audit trail sit outside the agents.

| Agent | Level | Trigger, and what code prepares | What the model decides | Pattern | Model |
|---|---|---|---|---|---|
| **Float** | L3, acts within limits | Forecast: an outlet runs short within four hours. Code prices a transfer, a cash visit and waiting | Which option, weighing what the price misses (outage, market day, payday, fraud risk); the owner's SMS in their language | Fixed workflow with one replan | gpt-6-luna |
| **Fraud** | L2, recommends | Code alerts on SIM swaps followed by cash-outs, shared beneficiaries, circular transfers; weak signals dropped | Investigator builds the case with its tools; challenger argues the innocent explanation | Reflection | gpt-6.1-sol |
| **KYC** | L3, acts and escalates | Code ran identity, document, sanctions, duplicate and consent checks | Approve, ask for information or escalate; reads near-matches; writes the applicant message | State graph | gpt-6-luna |
| **Support** | L3, own outlet only | An owner writes by USSD, SMS or WhatsApp in Swahili, English or Sheng | Understands the request, answers from the outlet's data, hands off | Conversation with handoffs | gpt-6-luna |
| **Reporting** | L4, drafts only | CBK daily return at close; a suspicious transaction report after each approved suspension. Code computes every figure | The narrative, with `{placeholders}` for every number | Generate, then verify | gpt-6.1-sol |

## Workflows

Each workflow is a small state graph (`runtime.Flow` on Agent Framework's `WorkflowBuilder`); every step records
what it did in the decision record, so the Why? drawer shows the path.

- **Float** (`float_agent.py`): choose → fraud check → act → notify. If the gateway refuses an option the agent can
  recover from (outage, reserve floor), it goes back to choose once without that option. Under a fraud hold it stops:
  *the rule lives in code, not in a prompt*.
- **Fraud** (`fraud_agent.py`): investigate (model with read tools: alert, profile, transfers, beneficiary, SIM swaps,
  policy) → dismiss, or open a case and place a watch → challenge (a second prompt agent) → request suspension of
  the outlets that survive. The request always waits for a compliance officer. Each alert carries 14 days of history
  (earlier watches and dismissals on its outlets), because a ring often shows itself only on the second day.
- **KYC** (`kyc_agent.py`): review → decide → guard (code blocks an approval while any check fails) → approve,
  request information, or escalate (and refer a reused national ID to Fraud).
- **Support** (`support_agent.py`): converse (model with the caller's own tools; the session is bound to the outlet by
  core) → reply within the channel's limit (USSD 182, SMS 320, WhatsApp 480 characters). Prompt Shields blocks
  become a polite refusal.
- **Reporting** (`reporting_agent.py`): draft → verify (code) → retry once with the problem → save. A typed number or
  unknown clause is refused by the gateway too.

## Tools

Defined once in `src/shared/afn_shared/contracts.py` with their owner, kind, argument schema and the level needed to
act alone.

| Agent | Reads | Acts |
|---|---|---|
| Float | `check_fraud_risk` | `transfer_efloat`, `dispatch_van`, `notify_owner` |
| Fraud | `get_alert`, `get_outlet_profile`, `get_transfers`, `get_beneficiary`, `get_sim_swaps`, `get_policy` | `open_case`, `place_watch`, `dismiss_alert` (L2), `request_suspension` (always a person) |
| KYC | — (checks arrive in the view) | `approve_outlet`, `request_info`, `escalate_application`, `refer_to_fraud` → Fraud |
| Support | `get_balances`, `get_commission`, `get_device_status` | `request_refill` → Float, `report_scam` → Fraud, `open_ticket`, `handoff_human`, `send_reply` |
| Reporting | `get_report_figures` | `save_draft` (L4) |

## When a model is unavailable

Every workflow has a rules path (`rules_choice`, `rules_investigate`, `rules_challenge`, `rules_decide`,
`rules_converse`, templates). A model is retried once; then the rules decide and the decision is flagged with the
reason. The Studio's outage drill forces this on purpose.

## Evaluation

`scripts/evals.py` builds labelled cases from the twin (`evals/*.jsonl`), runs each agent's real workflow against a
stub core, and scores what matters for the job. Results go to `evidence/evals.json` and the Trust page.

| Agent | Cases | Scored on |
|---|---|---|
| Float | 24, with traps: outage, fraud watch, market day, a van too far | A defensible option; under fraud watch no money moves |
| Fraud | 18: 12 rings with busy decoys and legitimate SIM replacements, 6 shaped like the twin's alerts (thin signals, repeat alerts, an isolated outlet) | No false accusation, no ring member missed |
| KYC | 25 across approve, ask, escalate, reused ID | Right action, right referral, no approval with a failing check |
| Support | 43 in three languages, 12 of them held out (written differently from the templates) and attacks | Right tools, right handoff, refusal of attacks, answer in the owner's language |
| Reporting | 8 CBK and STR figure sets | Draft verified, first try |

The same cases run on the rules path, so the evaluation also shows where a model earns its cost and where it does
not. See the README for the current results.
