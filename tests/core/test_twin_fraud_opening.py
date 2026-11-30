"""A fraud cash-out that finds an empty till comes back later; an outlet that opens on the payday forecast keeps both
sides for the first hours."""

from types import SimpleNamespace

import numpy as np
from afn_core import config as C
from afn_core.engine import DaySim
from afn_core.forecast import opening_split


def _lane(cash: float) -> SimpleNamespace:
    return SimpleNamespace(name="baseline", suspended=[], watch=set(), c=np.array([cash]), e=np.array([0.0]),
                           k={"fraud": 0.0, "tx": 0, "att": 0, "value": 0.0}, retry=[])


def _sim(lane: SimpleNamespace, plan_fraud: dict) -> SimpleNamespace:
    sim = SimpleNamespace(w=SimpleNamespace(idx={"OUT-001": 0}), loss_by_outlet={}, plan={"fraud": plan_fraud},
                          afn=SimpleNamespace(suspended=["OUT-001"]), lanes=lambda: [lane])
    sim._cashout = lambda ln, t, a, n: DaySim._cashout(sim, ln, t, a, n)
    return sim


def test_empty_till_cashout_is_retried_then_succeeds():
    lane = _lane(100.0)
    sim = _sim(lane, {"20": [{"kind": "cashout", "outlet": "OUT-001", "amount": 950.0}]})
    DaySim._fraud(sim, 20)
    assert lane.k["fraud"] == 0 and lane.retry[0]["t"] == 20 + C.FRAUD_RETRY_TICKS
    lane.c[0] = 1000.0
    DaySim._fraud(sim, 20 + C.FRAUD_RETRY_TICKS)
    assert lane.k["fraud"] == 950.0 and lane.retry == [] and lane.c[0] == 50.0


def test_retries_stop_at_the_limit():
    lane = _lane(0.0)
    sim = _sim(lane, {"0": [{"kind": "cashout", "outlet": "OUT-001", "amount": 950.0}]})
    for t in range(0, 64):
        DaySim._fraud(sim, t)
    assert lane.k["fraud"] == 0 and lane.retry == []


def test_opening_split_covers_first_hours():
    n = 1
    out_h = np.full((n, 16), 50.0)
    out_h[:, :2] = 400.0  # heavy cash-out first: e-float flows in, cash flows out
    in_h = np.full((n, 16), 300.0)
    fc = SimpleNamespace(expected=lambda wd, pay: (out_h, in_h))
    lane = SimpleNamespace(e=np.array([1500.0]), c=np.array([500.0]))
    w = SimpleNamespace(n=n, cap_c=np.array([2000.0]), cap_e=np.array([2000.0]))
    c0 = opening_split(SimpleNamespace(afn=lane, w=w, plan={"weekday": 4, "payday": True}), fc)
    assert c0[0] >= 200.0 + 100.0  # two hours of net cash-out plus the 5% cushion
