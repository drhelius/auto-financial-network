# Demo script (15 minutes)

The deck follows the white paper; the demo shows each part working. One idea per moment. The Control Center is what
the audience sees; the Studio (a second screen or a phone) is where you drive.

**Before the session:** Studio → Pre-flight (models answer) → Start live payday → **Run fast to 09:45** → it pauses.
Keep "Replay recorded day" as the fallback if models are slow.

| Min | Deck part | Screen | What to show, in one sentence |
|---|---|---|---|
| 0–2 | 01 The business | Overview | Two copies of the same payday, same customers: the counters drift apart as the agents act. Press Resume. |
| 2–4 | 02 The AI agents | Float, then Why? | 09:45: a Nakuru petrol station will run out of cash in about four hours; code priced three options (a transfer cannot bring cash); the model chose the van that lands in 70 minutes and texted the owner in Sheng; the gateway checked seven things. Only one step used a model. Same minute, Garissa: no van arrives in time, so the model waits. |
| 4–6 | 02 · Fraud | Fraud | 10:40 the alert: six Nairobi outlets. The investigator kept the three kiosks whose SIM swaps led to cash-outs and left out three busy shops; the challenger argued the innocent side; the agent can only recommend. |
| 6–7 | 03 Governance | Fraud → Approve | You approve as the compliance officer. The suspension executes, the audit entry is written, the STR draft appears in Reports. |
| 7–8 | 02 · Support | Studio cue "Swahili message", then Support | An owner writes in Swahili on WhatsApp; the agent answers from that outlet's data and hands the refill to Float. Cue "injection": refused, nothing moved. |
| 8–9 | 03 · Resilience | Studio: model outage, then kill switch | Decisions continue on rules and say so; the kill switch stops every agent while the network keeps running. Turn both off. |
| 9–10 | 03 · Trust | Trust | Every action checked, the chain verified, the cost per customer served, fairness measured. |
| 10–11 | 04 The twin | Twin | 61 days: agents off, shadow, live. Targets met or missed, and what a twin cannot tell you. |
| 11–12 | 06 Architecture | Slide (paper Figure 11) | Three apps; the part that talks to models never touches money. |
| 12–15 | Q&A | Any | Keep the Why? drawer and the Trust page ready. |

## Lines worth having ready

- **What does the model add?** Fraud: in the tests the rules suspended three innocent outlets, the models none.
  Support: 98% of evaluation cases right against 72% for keyword rules, and 92% against 17% on messages written
  differently. Float: on ordinary days rules do as well, because the gain comes from code; the model earns its place
  on the exceptions and the explanations. That is why money decisions go through options code priced.
- **Why the cheaper model for Float?** The tests. gpt-6.1-sol waited during network outages when a van could still
  arrive in time; gpt-6-luna passed 96% of the Float cases against 79%, at a seventh of the cost. The larger model
  stays where a mistake accuses a person or reaches the regulator: Fraud and Reporting.
- **What if the model is wrong?** It can only choose among options code priced, through a gateway it cannot bypass,
  at an autonomy level a person sets.
- **What is real?** The agents, the models, the gateway, the audit and the evaluations are real; the network and its
  customers are simulated, and the numbers show the mechanism, not a forecast.
