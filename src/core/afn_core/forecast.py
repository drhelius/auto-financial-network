"""Seasonal demand forecast per outlet (hour x weekday, payday factor), fitted on the simulated history.

The forecast only sees observed demand (what the outlet's transaction stream shows), never hidden outlet traits.
"""

import math

import numpy as np

from afn_core import config as C

MEAN_AMOUNT = min(C.AMOUNT_MAX, C.AMOUNT_MEDIAN * math.exp(C.AMOUNT_SIGMA ** 2 / 2))


class Forecast:
    def __init__(self, n: int, tiers: np.ndarray, doc: dict | None = None):
        self.n = n
        self.tiers = tiers
        if doc and len(doc.get("out", [])) == n:
            self.out = np.array(doc["out"])
            self.inn = np.array(doc["in"])
            self.cnt = np.array(doc["cnt"])
            self.pay = np.array(doc["pay"])
            self.mape: list = doc.get("mape", [])
        else:
            base = np.array([C.TX_PER_DAY[C.TIERS[t]] for t in tiers])[:, None] * np.array(C.HOUR_WEIGHTS)[None, :]
            share = np.array(C.CASHOUT_SHARE)[None, :]
            prior_out = base * share * MEAN_AMOUNT
            prior_in = base * (1 - share) * MEAN_AMOUNT
            wd = np.array(C.WEEKDAY_VOLUME)[None, :, None]
            self.out = np.repeat(prior_out[:, None, :], 7, axis=1) * wd
            self.inn = np.repeat(prior_in[:, None, :], 7, axis=1) * wd
            self.cnt = np.zeros(7)
            self.pay = np.ones((3, 16, 2))
            self.mape = []

    def to_doc(self) -> dict:
        return {"out": np.round(self.out, 2).tolist(), "in": np.round(self.inn, 2).tolist(), "cnt": self.cnt.tolist(),
                "pay": np.round(self.pay, 4).tolist(), "mape": self.mape[-120:]}

    def expected(self, weekday: int, payday: bool) -> tuple[np.ndarray, np.ndarray]:
        """Expected out/in value per outlet per hour (n, 16)."""
        out, inn = self.out[:, weekday, :].copy(), self.inn[:, weekday, :].copy()
        if payday:
            out *= self.pay[self.tiers, :, 0]
            inn *= self.pay[self.tiers, :, 1]
        return out, inn

    def update(self, dem: np.ndarray, weekday: int, payday: bool, active: np.ndarray) -> dict:
        """Score the day (out-of-sample) and fold it into the profile. dem: (n, 16, 2) generated demand value."""
        f_out, _ = self.expected(weekday, payday)
        act = dem[:, :, 0]
        mask = active[:, None] & (act > 20)
        mape = float(np.mean(np.abs(f_out[mask] - act[mask]) / act[mask])) if mask.any() else None
        net_a, net_f = act[active].sum(axis=0), f_out[active].sum(axis=0)
        nm = net_a > 0
        net_mape = float(np.mean(np.abs(net_f[nm] - net_a[nm]) / net_a[nm])) if nm.any() else None
        if payday:
            base_out, base_in = self.out[:, weekday, :], self.inn[:, weekday, :]
            for t in range(3):
                sel = active & (self.tiers == t)
                if not sel.any():
                    continue
                for side, base in ((0, base_out), (1, base_in)):
                    exp_v, act_v = base[sel].sum(axis=0), dem[sel, :, side].sum(axis=0)
                    ratio = np.where(exp_v > 0, act_v / np.maximum(exp_v, 1e-9), 1.0)
                    self.pay[t, :, side] = 0.7 * self.pay[t, :, side] + 0.3 * np.clip(ratio, 0.5, 3.0)
        else:
            alpha = 1.0 / min(self.cnt[weekday] + 1, 4)
            self.out[active, weekday, :] = (1 - alpha) * self.out[active, weekday, :] + alpha * dem[active, :, 0]
            self.inn[active, weekday, :] = (1 - alpha) * self.inn[active, weekday, :] + alpha * dem[active, :, 1]
            self.cnt[weekday] += 1
        res = {"outlet_hour_mape": None if mape is None else round(mape, 4),
               "network_hour_mape": None if net_mape is None else round(net_mape, 4)}
        self.mape.append(res)
        return res


def project(sim, fc: Forecast, horizon: int) -> tuple[np.ndarray, np.ndarray, int]:
    """Projected AFN-lane balances (n, H) for e-float and cash over the next ticks of the day."""
    t0 = sim.tick
    p = sim.plan
    out_h, in_h = fc.expected(p["weekday"], p["payday"])
    hours_done = max(1, (t0 + 1)) / 4.0
    seen = sim.dem[:, :, 0].sum(axis=1)
    h_now = min(15, (t0 + 1) // 4)
    exp_seen = out_h[:, :h_now].sum(axis=1) + out_h[:, min(15, h_now)] * (((t0 + 1) % 4) / 4.0)
    scale = np.clip(np.where(exp_seen > 0, seen / np.maximum(exp_seen, 1e-9), 1.0), 0.7, 2.5) if hours_done else 1.0
    ticks = [t for t in range(t0 + 1, min(64, t0 + 1 + horizon))]
    h_len = len(ticks)
    lane = sim.afn
    if h_len == 0:
        return lane.e[:, None].copy(), lane.c[:, None].copy(), 0
    out = np.stack([out_h[:, t // 4] / 4.0 for t in ticks], axis=1) * scale[:, None]
    inn = np.stack([in_h[:, t // 4] / 4.0 for t in ticks], axis=1)
    e_path = lane.e[:, None] + np.cumsum(out - inn, axis=1)
    c_path = lane.c[:, None] + np.cumsum(inn - out, axis=1)
    for v in lane.vans:
        job = v["job"]
        if job and v["state"] == "enroute":
            k = job["arrive"] - (t0 + 1)
            if 0 <= k < h_len:
                c_path[sim.w.idx[job["outlet"]], k:] += job["cash"]
    return e_path, c_path, h_len


def opening_split(sim, fc: "Forecast") -> np.ndarray:
    """Forecast-optimal opening cash per outlet for the AFN lane (same total liquidity per outlet).

    The expected intraday cash path is c0 + F(h). Both walls (no cash, no e-float) are equally far when
    c0 = (T - max F - min F) / 2, clipped so that both sides cover the first hours of expected demand and to the
    outlet capacities.
    """
    lane, w, p = sim.afn, sim.w, sim.plan
    out_h, in_h = fc.expected(p["weekday"], p["payday"])
    f = np.concatenate([np.zeros((w.n, 1)), np.cumsum(in_h - out_h, axis=1)], axis=1)
    total = lane.e + lane.c
    c0 = (total - f.max(axis=1) - f.min(axis=1)) / 2
    early = f[:, :C.OPENING_GUARD_HOURS + 1]
    c_lo = -early.min(axis=1) + np.maximum(50.0, 0.05 * w.cap_c)
    c_hi = total - early.max(axis=1) - np.maximum(50.0, 0.05 * w.cap_e)
    c0 = np.clip(c0, c_lo, np.maximum(c_lo, c_hi))
    lo = np.maximum(0.0, total - w.cap_e)
    hi = np.minimum(total, w.cap_c)
    return np.clip(c0, lo, np.maximum(lo, hi))


def ticks_to_floatout(path: np.ndarray, now: np.ndarray, thresh: np.ndarray) -> list[int | None]:
    res: list[int | None] = []
    below = path < thresh[:, None]
    for i in range(path.shape[0]):
        if now[i] < thresh[i]:
            res.append(0)
            continue
        hit = np.nonzero(below[i])[0]
        res.append(int(hit[0]) + 1 if len(hit) else None)
    return res
