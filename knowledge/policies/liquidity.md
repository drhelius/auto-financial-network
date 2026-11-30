# Liquidity management policies

Synthetic policy text for the simulated agent network. Amounts are in USD and illustrative.

## LIQ-1.1 Float-out prevention

Outlets must keep enough e-float and cash to serve expected demand for the next four hours. When the forecast shows
an outlet running out within that horizon, the liquidity function plans a remedy before the outlet fails a customer
transaction. Prefer the cheapest remedy that arrives in time. When no remedy is feasible right now (vans busy, outage,
budget), the outlet waits and is planned again as soon as one becomes available; a hold is only for fraud (LIQ-3.1).

## LIQ-1.2 Super-agent reserve floor

A super-agent may not transfer e-float below its reserve floor. Transfers that would breach the floor are refused and
another source or a later remedy is planned.

## LIQ-2.1 Transfer limits and approvals

E-float transfers up to USD 500 per transfer are automatic when all controls pass. Transfers between USD 500 and
USD 5,000 require approval by an authorised human. Transfers above USD 5,000 are not allowed. A daily intervention
budget applies to the automated lane.

## LIQ-2.2 Cash van dispatch

Cash vans are dispatched to outlets that will run out of physical cash. Dispatch is automatic when a van is available
and the daily budget allows the trip cost. Travel time is estimated from road distance.

## LIQ-3.1 Fraud check before refill

Before refilling an outlet that is on watch, in an open fraud case or flagged by a fraud signal, the liquidity
function checks fraud risk. A flagged outlet is held (no refill) and the plan moves to the next outlet.

## LIQ-3.2 Outages

During a network outage, instant transfers to the affected area are unavailable; use vans or wait. During a
super-agent outage, use another super-agent as the source.
