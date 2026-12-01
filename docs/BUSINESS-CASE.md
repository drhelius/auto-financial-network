# Business case

> Provenance labels: **CASE** (figures from the case scenario), **SIMULATED** (digital twin), **MEASURED** (this
> deployment), **ASSUMED** (estimate to validate with the operator). Exchange rate KES 130.14 per USD (Central Bank of
> Kenya, 27 Nov 2026). The twin demonstrates the mechanism; it is not a forecast.

## 1. Problem

A mobile-money operator in East Africa runs a network of about 200,000 agent outlets serving about 25 million
customers in Kenya, Tanzania and Uganda, with Ethiopia next (CASE). The network grows about 20% a year. Four problems
limit it:

| Problem | Today (CASE) |
|---|---|
| Float-outs: an outlet runs out of e-float or cash and turns customers away | Up to 8% of transactions at peak; KES 6.0 bn a year in lost fees |
| Outlet fraud: collusion rings, SIM swaps, structuring | KES 2.0 bn a year in losses; found by weekly manual review |
| Slow onboarding of new outlets | Weeks per application (twin baseline: 14 days, ASSUMED) |
| Support load: outlet owners call the contact centre for routine questions | Every contact reaches a human |

## 2. Value at stake

| Lever | Baseline (CASE) | Target (CASE) | Gross value a year |
|---|---|---|---|
| Float-outs | KES 6.0 bn lost fees ≈ USD 46.1M | -50% | ≈ USD 23.1M |
| Outlet fraud | KES 2.0 bn losses ≈ USD 15.4M | -35% | ≈ USD 5.4M |
| **Total counted** | | | **≈ USD 28.4M** |

Not counted in the ROI, because the case gives no basis to quantify them:

- Onboarding in 48 hours: network growth and the Ethiopia launch.
- -40% agent-originated support contacts. Illustration (ASSUMED): 400,000 contacts a month at about USD 1.15
  (KES 150) per human-handled contact gives about USD 2.2M a year.
- Customer retention and regulator confidence.

## 3. KPIs and targets

| KPI | Target (CASE) | Demo result (31 live days) | Provenance |
|---|---|---|---|
| Float-out rate | -50% vs baseline | 1.78% → 0.76%, -57% (met); payday 8.0% → 3.8% | SIMULATED (paired lanes, same world) |
| Fraud losses | -35% vs baseline | USD 38,110 → 11,920, -69% (met) | SIMULATED |
| Onboarding time | 48 h | Median 379 h → 9 h (met); for applications after go-live, 90% within 23 h | SIMULATED (agent decisions, simulated reviewer) |
| Agent-originated contacts reaching humans | -40% | 1,423 → 345, -76% (met) | SIMULATED |
| Cost per outcome | Report | USD 1.41 in model calls for all five agents; 9,398 float-outs avoided, so about USD 0.00015 per avoided float-out | MEASURED (tokens and list prices) |

Rules alone, on the same days, also meet the float-out target: the overnight plan, which is code, prevents most
float-outs. The models add where judgement matters: fraud losses -69% against -56% with rules, contacts -76% against
-69%. The payday gap on float-outs (3.8% against 4.0%) is within what the rules lane moved between two runs, so it is
not claimed. The fraud figure is generous because a suspended ring in the twin stops cashing out; real fraud adapts,
so the pilot should expect less. The first run missed the fraud target (-22%) until the policy defined a ring; the
README tells that story.

The baseline lane is calibrated only to the case's peak float-out rate (about 8%). The AFN lane is never tuned towards
the targets; a missed target is shown as missed.

## 4. From gross to net

| Adjustment | Why it reduces the value | How to measure |
|---|---|---|
| Displacement | Some turned-away customers succeed at a nearby outlet anyway | Twin sensitivity, then the pilot's control group |
| Outlet commission | Part of each recovered fee is paid to the outlet | Fee and commission tables |
| Logistics | More cash deliveries cost money | Optimizer objective; cost per avoided float-out |
| False positives | A wrongful suspension loses volume and trust | Officer decisions, overturn rate |
| Working capital | An e-float top-up needs someone's liquidity | Mix of float sources; the base case adds no new credit |

## 5. How we prove it

1. **Paired simulation (this repository).** Same seeded world with and without agents; shows the mechanism and its
   sensitivities. Synthetic, so not proof of real gains.
2. **Pilot with control counties.** About 5,000 outlets, compared with matched counties by difference-in-differences:
   float-out rate, fees, fraud, onboarding time, contacts.
3. **Benefits register.** Owned by Finance, reviewed monthly. Autonomy increases are tied to measured value.

## 6. Costs (ASSUMED)

| Item | Estimate | Basis |
|---|---|---|
| Demo environment | About USD 4 a day idle, 9 a day active, plus model tokens | [OPERATIONS.md](OPERATIONS.md), list prices |
| Production Azure + AI | USD 0.4-0.7M a year | Volumes below |
| Build programme | USD 3.5M one-off | Data and ML, agents, channels, platform, responsible AI |
| Change management | USD 0.5M one-off | Outlet and super-agent training, field champions |
| Run team, telecom fees and other | USD 2.3-2.6M a year | AgentOps and MLOps, model risk, SMS and USSD fees |
| **Total run cost (used for ROI)** | **USD 3.0M a year** | Prudent |

Production volumes assumed: 15M transactions a day; 600,000 outlet contacts a month (60% handled by AI); 20,000
float decisions a day (10% needing a model); 500 investigations a day; 5,000 KYC applications a month. Model cost
about USD 11k a month; platform (event streaming, database, containers, monitoring) about USD 25-45k a month. **The AI
and cloud bill is about 2% of the value at stake; the real costs are integration, people and change.**

## 7. ROI (illustrative)

Assumptions: build USD 4.0M spread over the first 12 months; run cost USD 3.0M a year, counted from month 4 for payback
and for all 36 months in the 3-year figures (prudent); benefits ramp to 10% of the scenario level in months 4-6, 50%
in months 7-9 and 100% from month 10.

| Scenario | Share of targets achieved | Benefit a year at full run-rate | Payback from programme start | 3-year net benefit | 3-year ROI |
|---|---|---|---|---|---|
| Conservative | 25% | USD 7.1M | About 22 months | USD 4.0M | 0.3× |
| **Base** | **60%** | **USD 17.0M** | **About 11 months** | **USD 27.9M** | **2.1×** |
| Target | 100% | USD 28.4M | About 9 months | USD 55.2M | 4.2× |

- Break-even over three years at about 19% of the targets.
- Base-case NPV at 12% a year over 36 months: about USD 23M.
- If displacement, commissions, logistics and wrongful suspensions halved the base-case benefit, payback would stretch
  to about 18 months.
- Figures match the white paper and are computed by the same model (monthly cash flow, payback interpolated within the
  month).
- Float-outs carry the case; fraud is risk reduction; support and onboarding are upside.

### Unit economics

| Outcome | With AFN (ASSUMED, production) | Today (ASSUMED) | Demo, 61-day run (MEASURED model cost) |
|---|---|---|---|
| Support contact | About USD 0.006 (text) | About USD 1.15 per human-handled contact | USD 0.0004 per answer (gpt-6-luna) |
| Fraud case ready for review | About USD 0.055 + officer minutes | Hours of manual analysis | USD 0.028 per case (gpt-6.1-sol, investigator + challenger) |
| Float intervention | About USD 0.006 + logistics | A float-out and a lost customer | USD 0.0003 per decision (gpt-6-luna, only for exceptions) |
| Onboarding decision | Cents + reviewer time for escalations | Weeks of manual checks | USD 0.0002 per decision (gpt-6-luna) |

## 8. Adoption roadmap

| Phase | Scope | Autonomy | Exit criterion |
|---|---|---|---|
| 0. Twin (this repository) | Synthetic network | All levels, demo | Mechanism shown; evaluations pass |
| 1. Shadow | 1 county, real data read-only | L0: decisions logged, not executed | Decision quality vs officers; fairness check |
| 2. Pilot | About 5,000 outlets vs control counties | Float L1 then L3 within limits; fraud L2; KYC L2; support L3 | Difference-in-differences on float-outs and fraud |
| 3. Kenya rollout | National | Brief levels, limits tuned from the pilot | Benefits register on track |
| 4. Expansion | Tanzania, Uganda, Ethiopia | Per-country policies and data residency | Local compliance sign-off |

The twin already mirrors steps 0-2 in its history: AFN off (days 1-20), shadow (21-30), live (31 onwards).

## 9. Cost of inaction

- The network grows about 20% a year, so float-out losses grow with volume.
- Slow onboarding blocks the Ethiopia expansion.
- Oversight is tightening: Safaricom dismissed 113 staff over fraud-related violations in 2024 (CASE), Kenya has been on
  the FATF list of jurisdictions under increased monitoring since February 2024, and the Central Bank of Kenya
  published a draft AI guidance note (Aug 2026) and a draft National Payment System Bill (Sep 2026). Building authority
  limits, human intervention, audit logs and a kill switch now is cheaper than retrofitting them.

## 10. Risks and sensitivities

| Risk | Mitigation |
|---|---|
| Displacement is high (failed transactions are not really lost) | Measure in the pilot; the ROI stays positive down to about 19% of targets |
| Net fee margin after outlet commission is lower than assumed | Use fee and commission tables before the pilot |
| Outlets ignore nudges or refuse top-ups | Field champions; measure acceptance |
| False positives hurt honest outlets (rural, women-owned) | Recommend-only fraud autonomy, challenger, four-fifths fairness gate, appeals |
| Data localisation blocks processing outside Kenya | Pseudonymisation, country cells, Data Zone or regional deployments, early regulator engagement |
| Fraudsters adapt | Red teaming, human review, evaluation gates on new typologies |
| The simulator is seen as rigged | Seeds and parameters published; results labelled; pilot with control counties |

## Sources

- Case scenario (figures marked CASE).
- [Central Bank of Kenya: draft National Payment System Policy and NPS Bill 2026](https://www.centralbank.go.ke/2026/09/21/draft-national-payment-system-policy-and-national-payment-system-bill-2026/)
- [ZMS Advocates: CBK draft AI guidance](https://zmslegal.com/insights/cbk-draft-ai-guidance-banking-sector)
- [FATF: jurisdictions under increased monitoring](https://www.fatf-gafi.org/en/countries/black-and-grey-lists.html)
- Exchange rate: Central Bank of Kenya website, 27 Nov 2026.
- Azure list prices: [Azure Retail Prices API](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices), retrieved 30 Nov 2026.
