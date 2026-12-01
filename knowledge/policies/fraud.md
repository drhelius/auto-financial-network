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
watch.

## FRD-3.2 Collusion rings and suspension

Several outlets linked by a shared beneficiary, circular transfers or shared devices, with structuring or account
takeover signals, indicate a collusion ring. Suspension of an outlet is decided only by a compliance officer. The
Fraud agent may only request it, with at least two evidence items and policy references.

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
