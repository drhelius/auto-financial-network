# Fraud and AML policies

Synthetic policy text for the simulated agent network.

## FRD-1.1 Alert triage

Every fraud alert is reviewed. Alerts with a score below 0.5 and no corroborating signal are dismissed with a reason.
Alerts at or above 0.5 are investigated.

## FRD-2.1 SIM swap followed by cash-out

A SIM swap followed within one hour by a large cash-out at the same outlet is a strong account-takeover indicator.
A legitimate SIM replacement without unusual withdrawals is not, on its own, a reason to act.

## FRD-2.2 Structuring

Several cash-outs just below the USD 1,000 reporting threshold within a short period indicate structuring. Busy
outlets with legitimate large withdrawals must be distinguished from structuring by the amount band and the pattern.

## FRD-3.1 Watch list

An outlet under investigation may be placed on watch. Watch does not stop normal transactions: it lowers the
outlet's single cash-out limit to USD 500 (the platform declines larger cash-outs) and flags the outlet to the
Float and Support agents. Watch lapses at the end of the operating day; a case still open the next day needs a new
watch. Watch is for an isolated outlet with thin evidence. An outlet alerted again within 14 days of a watch is no
longer isolated: the repeat corroborates the earlier signals (FRD-3.2).

## FRD-3.2 Collusion rings and suspension

A collusion ring is indicated when three or more outlets in one town show account-takeover signals (FRD-2.1) on the
same day, or are linked by a shared beneficiary that is not a registered merchant aggregator, circular transfers,
shared devices or a reused national ID; or when outlets placed on watch are alerted again. For a ring, the Fraud agent
requests suspension of the outlets the evidence ties to it, with at least two evidence items and the policy
references. Watch alone leaves a ring operating. Suspension is decided only by a compliance officer: the request
places the case before the officer.

## FRD-4.1 Human decision

A recommendation with weak or single-source evidence stays pending for a human decision. The officer may approve,
reject or ask for monitoring.

## FRD-4.2 Suspension review

Compliance completes the review of every suspension within seven days. The outlet then reopens with a re-verified
operator and new SIM credentials.

## AML-4.1 Suspicious transaction reporting

When an outlet is suspended for suspected money laundering or fraud, a suspicious transaction report draft is prepared
the same day with the outlets involved, the value at stake and the evidence. Drafts are submitted by a human.

## AML-4.2 Record keeping

Evidence, decisions and approvals are kept in an append-only audit log.
