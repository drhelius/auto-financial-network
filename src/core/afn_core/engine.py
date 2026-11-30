"""Day simulation: one code path for every pacing. Two lanes (baseline, AFN) share the same demand draws
(common random numbers); the AFN lane additionally receives gateway actions."""

import math
from datetime import date

import numpy as np
from afn_shared.models import TICKS_PER_DAY, sim_time

from afn_core import config as C
from afn_core.plan import apply_injection, continue_rings, resolve_injection
from afn_core.world import WorldModel, haversine_km

S_DEMAND, S_FRAUD = 1, 2


def _round(x: float) -> float:
    return round(float(x), 2)


class Lane:
    def __init__(self, name: str, world: WorldModel, carry_lane: dict):
        self.name = name
        self.w = world
        self.e = world.open_e.copy()
        self.c = world.open_c.copy()
        self.sa = {s.super_agent_id: float(s.efloat_reserve_usd) for s in world.super_agents}
        self.suspended: list[str] = list(carry_lane.get("suspended", []))
        self.watch: list[str] = list(carry_lane.get("watch", []))
        self.hold: dict[str, str] = {}
        self.vans = [{"van_id": v.van_id, "home": v.super_agent_id, "lat": world.sa_by_id[v.super_agent_id].lat,
                      "lon": world.sa_by_id[v.super_agent_id].lon, "state": "idle", "avail": 0, "job": None}
                     for v in world.vans]
        self.requests: list[dict] = []  # baseline help calls
        self.van_queue: list[dict] = []
        self.retry: list[dict] = []  # fraud cash-outs that found an empty till: {"t", "a", "n"}
        self.in_fo = np.zeros(world.n, dtype=bool)
        self.fo_now = np.zeros(world.n, dtype=bool)
        self.att = np.zeros(world.n)
        self.fos = np.zeros(world.n)
        self.val = np.zeros(world.n)
        self.k = {"tx": 0, "value": 0.0, "fo": 0, "att": 0, "peak_att": 0, "peak_fo": 0, "lost": 0.0, "fraud": 0.0,
                  "interventions": 0, "icost": 0.0, "commission": 0.0}
        self.budget = 0.0
        self.sa_start = sum(self.sa.values())

    def susp_idx(self) -> list[int]:
        return [self.w.idx[o] for o in self.suspended if o in self.w.idx]

    def to_state(self) -> dict:
        return {"e": self.e.tolist(), "c": self.c.tolist(), "sa": self.sa, "suspended": self.suspended,
                "watch": self.watch, "hold": self.hold, "vans": self.vans, "requests": self.requests,
                "van_queue": self.van_queue, "in_fo": self.in_fo.tolist(), "att": self.att.tolist(),
                "fos": self.fos.tolist(), "val": self.val.tolist(), "k": self.k, "budget": self.budget,
                "sa_start": self.sa_start, "retry": self.retry}

    def from_state(self, s: dict) -> None:
        self.e, self.c = np.array(s["e"]), np.array(s["c"])
        self.sa, self.suspended, self.watch, self.hold = s["sa"], s["suspended"], s["watch"], s["hold"]
        self.vans, self.requests, self.van_queue = s["vans"], s["requests"], s["van_queue"]
        self.in_fo = np.array(s["in_fo"], dtype=bool)
        self.att, self.fos, self.val = np.array(s["att"]), np.array(s["fos"]), np.array(s["val"])
        self.k, self.budget, self.sa_start = s["k"], s["budget"], s["sa_start"]
        self.retry = s.get("retry", [])

    def topup(self, i: int, sa: str, amount: float) -> None:
        """Move e-float from a super-agent to an outlet (the only path for transfers, so it reconciles)."""
        self.e[i] += amount
        self.sa[sa] -= amount
        self.k["sa_out"] = self.k.get("sa_out", 0.0) + amount
        self.k["credited"] = self.k.get("credited", 0.0) + amount

    def reconciles(self) -> bool:
        moved = self.sa_start - sum(self.sa.values())
        return abs(moved - self.k.get("sa_out", 0.0)) < 0.01 and abs(self.k.get("sa_out", 0.0) - self.k.get("credited", 0.0)) < 0.01


class DaySim:
    """State of one simulated day. tick = last simulated tick (-1 before the first step)."""

    def __init__(self, world: WorldModel, plan: dict, carry: dict, rollout: str, meta: dict):
        self.w = world
        self.plan = plan
        self.carry = carry
        self.rollout = rollout
        self.meta = meta  # date, day_index, kind, brain, pacing, preset, approval_mode, officer_delay_min
        self.date = date.fromisoformat(plan["date"])
        self.day_index = plan["day_index"]
        self.tick = -1
        self.active = world.active_mask(self.date)
        self.active_ids = [o.outlet_id for o, a in zip(world.outlets, self.active, strict=True) if a]
        lanes = carry.setdefault("lanes", {})
        self.base = Lane("baseline", world, lanes.get("baseline", {}))
        self.afn = Lane("afn", world, lanes.get("afn", {}))
        self.seq = 0
        self.events: list[dict] = []
        self.frames: list[dict] = []
        self.alerts: list[dict] = []
        self.cases: dict[str, dict] = {}
        self.applications: dict[str, dict] = {}
        self.contacts: dict[str, dict] = {}
        self.reports: list[dict] = []
        self.approvals: dict[str, dict] = {}
        self.signals = {"sim": {}, "large": {}, "ben": {}, "flows": [], "max": {}, "device": {}}
        self.edges: list[list[str]] = []
        self.dem = np.zeros((world.n, 16, 2))  # generated legit demand value per outlet/hour (out, in)
        self.pending_inj: list[dict] = []
        self.reports_due: list[str] = []
        self.liquidity_requests: list[str] = []
        self.risk_seen: list[str] = []
        self.loss_by_outlet: dict[str, float] = {}
        self.idem: dict[str, dict] = {}
        self.n_approvals = 0
        self.counters = carry.setdefault("counters", {})
        self.inv = {"neg": 0, "floor": 0, "unaudited": 0, "reconcile": 0, "prohibited": 0}
        self.money_moves = 0
        self.audited_moves = 0
        self.closed = False
        self.new_due = {"alerts": [], "apps": [], "contacts": [], "attacks": []}

    # ------------------------------------------------------------ helpers
    def emit(self, type_: str, text: str, *, tick: int | None = None, agent: str | None = None,
             ref: str | None = None, severity: str = "info", lane: str = "afn", data: dict | None = None) -> dict:
        self.seq += 1
        t = self.tick if tick is None else tick
        t = max(0, min(TICKS_PER_DAY - 1, t))
        ev = {"seq": self.seq, "date": self.plan["date"], "tick": t, "sim_time": sim_time(t), "type": type_,
              "lane": lane, "agent": agent, "ref": ref, "severity": severity, "text": text, "data": data or {}}
        self.events.append(ev)
        return ev

    def now(self) -> int:
        return max(0, self.tick)

    def active_injections(self, t: int, type_: str) -> list[dict]:
        return [i for i in self.plan["injections"] if i["type"] == type_ and i["start"] <= t < i["end"]]

    def outage_towns(self, t: int | None = None) -> list[str]:
        t = self.now() if t is None else t
        return sorted({i.get("area") or "NBO" for i in self.active_injections(t, "network_outage")})

    def sa_down(self, t: int | None = None) -> list[str]:
        t = self.now() if t is None else t
        return sorted({(i.get("params") or {}).get("super_agent_id", "SA-MBA")
                       for i in self.active_injections(t, "super_agent_outage")})

    def baseline_ops_on_afn(self) -> bool:
        return self.rollout != "live"

    def lanes(self) -> list[Lane]:
        return [self.base, self.afn]

    # ------------------------------------------------------------ injections
    def queue_injection(self, inj) -> dict:
        r = resolve_injection(self.plan, inj, self.tick)
        self.pending_inj.append(r)
        return r

    def _apply_pending(self, t: int) -> None:
        keep = []
        for r in self.pending_inj:
            if r["start"] > t:
                keep.append(r)
                continue
            text = apply_injection(self.plan, self.w, self.carry, self.counters, r, self.active_ids,
                                   set(self.afn.suspended))
            self.emit("injection", text, tick=t, severity="warn", ref=r["type"],
                      data={"injection": {k: r.get(k) for k in ("type", "area", "outlets", "magnitude", "params")},
                            "start_tick": r["start"], "end_tick": r["end"], "lane": "both"})
        self.pending_inj = keep

    def start(self, scenario_injections: list) -> None:
        for inj in scenario_injections:
            self.queue_injection(inj)
        continue_rings(self.plan, self.carry)
        self._apply_pending(0)
        from afn_core.plan import add_daily_streams
        add_daily_streams(self.plan, self.w, self.counters, self.carry, self.active_ids)

    # ------------------------------------------------------------ demand
    def _demand(self, t: int):
        h = t // 4
        p = self.plan
        rng = np.random.default_rng([self.w.seed, p["ordinal"], S_DEMAND, t])
        vol = C.WEEKDAY_VOLUME[p["weekday"]] * (C.PAYDAY_VOLUME if p["payday"] else 1.0)
        rate = self.w.base_tx * (C.HOUR_WEIGHTS[h] / 4.0) * vol * self.active
        share = np.full(self.w.n, C.CASHOUT_SHARE[h]) + self.w.bias
        if 4 <= h <= 7:
            share = share + self.w.market * C.MARKET_BIAS
        if p["payday"] and 3 <= h <= 10:
            share = share + C.PAYDAY_SHIFT
        if p["friday"] and 3 <= h <= 10:
            share = share + C.FRIDAY_SHIFT
        for inj in self.active_injections(t, "surge"):
            prm = inj.get("params") or {}
            mask = np.ones(self.w.n, dtype=bool)
            if inj.get("area"):
                mask &= np.array([tw == inj["area"] for tw in self.w.town_of])
            if prm.get("tiers"):
                tiers = np.isin(self.w.tier, [C.TIERS.index(x) for x in prm["tiers"]])
                mask &= tiers | (self.w.market & bool(prm.get("market")))
            if inj.get("outlets"):
                mask &= np.isin(np.arange(self.w.n), [self.w.idx[o] for o in inj["outlets"] if o in self.w.idx])
            rate = np.where(mask, rate * (1 + (inj.get("magnitude") or 0.4)), rate)
            share = np.where(mask, share + prm.get("cashout_shift", 0.05), share)
        for b in p["busy"]:
            if b["start"] <= t < b["end"]:
                i = self.w.idx[b["outlet"]]
                rate[i] *= b["factor"]
        share = np.clip(share, 0.05, 0.95)
        n_out = rng.poisson(rate * share)
        n_in = rng.poisson(rate * (1 - share))
        cnt = n_out + n_in
        total = int(cnt.sum())
        amt = np.clip(np.exp(rng.normal(math.log(C.AMOUNT_MEDIAN), C.AMOUNT_SIGMA, total)), C.AMOUNT_MIN, C.AMOUNT_MAX)
        amt = np.round(amt, 2)
        idx = np.repeat(np.arange(self.w.n), cnt)
        starts = np.concatenate([[0], np.cumsum(cnt)[:-1]])
        pos = np.arange(total) - np.repeat(starts, cnt)
        is_out = pos < np.repeat(n_out, cnt)
        order = np.lexsort((rng.random(total), idx))
        idx, is_out, amt = idx[order], is_out[order], amt[order]
        self.dem[:, h, 0] += np.bincount(idx, weights=amt * is_out, minlength=self.w.n)
        self.dem[:, h, 1] += np.bincount(idx, weights=amt * ~is_out, minlength=self.w.n)
        return idx, is_out, amt

    def _process(self, lane: Lane, t: int, idx: np.ndarray, is_out: np.ndarray, amt: np.ndarray,
                 suspended: list[int]) -> None:
        n = self.w.n
        if suspended:
            redirect = np.arange(n)
            ss = set(suspended)
            for i in suspended:
                nb = [j for j in self.w.neighbours[i] if j not in ss and self.active[j]]
                redirect[i] = nb[0] if nb else -1
            idx = redirect[idx]
            keep = idx >= 0
            idx, is_out, amt = idx[keep], is_out[keep], amt[keep]
            order = np.argsort(idx, kind="stable")
            idx, is_out, amt = idx[order], is_out[order], amt[order]
        out_sum = np.bincount(idx, weights=amt * is_out, minlength=n)
        in_sum = np.bincount(idx, weights=amt * ~is_out, minlength=n)
        cnt = np.bincount(idx, minlength=n)
        fast = (lane.c >= out_sum) & (lane.e >= in_sum)
        fo = np.zeros(n)
        lost = 0.0
        okv = np.where(fast, out_sum + in_sum, 0.0)
        lane.c = np.where(fast, lane.c - out_sum + in_sum, lane.c)
        lane.e = np.where(fast, lane.e + out_sum - in_sum, lane.e)
        slow = np.nonzero(~fast & (cnt > 0))[0]
        if len(slow):
            starts = np.concatenate([[0], np.cumsum(cnt)[:-1]])
            for i in slow:
                c, e = lane.c[i], lane.e[i]
                s0 = starts[i]
                v = 0.0
                for k in range(s0, s0 + cnt[i]):
                    a = amt[k]
                    if is_out[k]:
                        if c >= a:
                            c -= a
                            e += a
                            v += a
                        else:
                            fo[i] += 1
                            lost += a * C.FEE_RATE
                    elif e >= a:
                        e -= a
                        c += a
                        v += a
                    else:
                        fo[i] += 1
                        lost += a * C.FEE_RATE
                lane.c[i], lane.e[i] = c, e
                okv[i] = v
        ok_value = float(okv.sum())
        lane.val += okv
        att = int(cnt.sum())
        nfo = int(fo.sum())
        lane.k["att"] += att
        lane.k["fo"] += nfo
        lane.k["tx"] += att - nfo
        lane.k["value"] += ok_value
        lane.k["lost"] += lost
        lane.k["commission"] += ok_value * C.COMMISSION_RATE
        if t in C.PEAK_TICKS:
            lane.k["peak_att"] += att
            lane.k["peak_fo"] += nfo
        lane.att += cnt
        lane.fos += fo
        lane.fo_now = fo > 0
        self._fo_events(lane, t)

    def _fo_events(self, lane: Lane, t: int) -> None:
        entering = lane.fo_now & ~lane.in_fo
        recovered = lane.in_fo & ~lane.fo_now & (lane.e >= 0.05 * self.w.cap_e) & (lane.c >= 0.05 * self.w.cap_c)
        lane.in_fo = (lane.in_fo | lane.fo_now) & ~recovered
        if lane.name != "afn":
            return
        for i in np.nonzero(entering)[0]:
            o = self.w.outlets[i]
            side = "cash" if lane.c[i] / self.w.cap_c[i] < lane.e[i] / self.w.cap_e[i] else "efloat"
            self.emit("floatout", f"{o.outlet_id} ({o.town_id}) ran out of {'cash' if side == 'cash' else 'e-float'}.",
                      tick=t, ref=o.outlet_id, severity="warn", data={"shortage": side, "town_id": o.town_id})

    # ------------------------------------------------------------ fraud
    def _fraud(self, t: int) -> None:
        for lane in self.lanes():
            due = [r for r in lane.retry if r["t"] == t]
            lane.retry = [r for r in lane.retry if r["t"] != t]
            for r in due:
                self._cashout(lane, t, r["a"], r["n"])
        for a in self.plan["fraud"].get(str(t), []):
            o = a["outlet"]
            i = self.w.idx.get(o)
            if i is None:
                continue
            for lane in self.lanes():
                if o in lane.suspended:
                    continue
                if a["kind"] in ("cashout", "legit_big"):
                    self._cashout(lane, t, a, 0)
                elif a["kind"] == "transfer":
                    j = self.w.idx[a["to"]]
                    amount = min(a["amount"], lane.e[i])
                    lane.e[i] -= amount
                    if a["to"] not in lane.suspended:
                        lane.e[j] += amount
            if o in self.afn.suspended:
                continue
            self._signal(t, a)

    def _cashout(self, lane: Lane, t: int, a: dict, n: int) -> None:
        o = a["outlet"]
        i = self.w.idx[o]
        amount = a["amount"]
        if o in lane.suspended:
            return
        if o in lane.watch and amount > C.WATCH_CASHOUT_LIMIT_USD:
            lane.k["att"] += a["kind"] == "legit_big"
            return
        if lane.c[i] >= amount:
            lane.c[i] -= amount
            lane.e[i] += amount
            if a["kind"] == "cashout":
                lane.k["fraud"] += amount
                if lane.name == "afn":
                    self.loss_by_outlet[o] = self.loss_by_outlet.get(o, 0.0) + amount
            else:
                lane.k["tx"] += 1
                lane.k["att"] += 1
                lane.k["value"] += amount
        elif a["kind"] == "cashout" and n < C.FRAUD_RETRIES and t + C.FRAUD_RETRY_TICKS < TICKS_PER_DAY:
            lane.retry.append({"t": t + C.FRAUD_RETRY_TICKS, "a": a, "n": n + 1})

    def _signal(self, t: int, a: dict) -> None:
        s = self.signals
        o = a["outlet"]
        k = a["kind"]
        if k == "sim_swap":
            s["sim"][o] = {"tick": t, "hit": False}
            self.edges.append([o, f"SIM-NEW-{o[-3:]}", "sim_swap"])
        elif k in ("cashout", "legit_big"):
            s["large"].setdefault(o, []).append([t, a["amount"]])
            sw = s["sim"].get(o)
            if sw and not sw["hit"] and t - sw["tick"] <= 4 and a["amount"] >= 700:
                sw["hit"] = True
                self._alert(t, o, "sim_swap", 0.85, f"SIM swapped at {sim_time(sw['tick'])} followed by a "
                                                    f"USD {a['amount']:,.0f} cash-out.", a.get("ring_id"))
            recent = [x for x in s["large"][o] if t - x[0] <= 4]
            band = [x for x in recent if C.STRUCTURING_LOW <= x[1] < 1000]
            if len(band) >= 3:
                self._alert(t, o, "structuring", min(0.75, 0.55 + 0.05 * (len(band) - 3)),
                            f"{len(band)} cash-outs between USD 900 and 1,000 within an hour (threshold USD 1,000).",
                            a.get("ring_id"))
            elif len(recent) >= 2:
                self._alert(t, o, "structuring", 0.45, f"{len(recent)} large cash-outs within an hour "
                            f"(largest USD {max(x[1] for x in recent):,.0f}).", a.get("ring_id"))
        elif k == "transfer":
            ben = a["beneficiary"]
            senders = s["ben"].setdefault(ben, [])
            if o not in senders:
                senders.append(o)
            self.edges.append([o, ben, "shared_beneficiary"])
            self.edges.append([o, a["to"], "circular_flow"])
            s["flows"].append([o, a["to"]])
            if len(senders) >= 3:
                for x in senders:
                    self._alert(t, x, "shared_beneficiary", 0.8, f"{len(senders)} outlets sent e-float to the same "
                                f"beneficiary {ben} today.", a.get("ring_id"))
            if self._cycle(o):
                self._alert(t, o, "circular_flow", 0.75, "Circular e-float flow detected between outlets "
                            "through a shared beneficiary.", a.get("ring_id"))
        elif k == "device_link":
            s["device"][o] = a["others"]
            for x in a["others"]:
                self.edges.append([o, x, "shared_device"])
            self._alert(t, o, "onboarding_link", 0.5, f"Device shared with {', '.join(a['others'])}.",
                        a.get("ring_id"))

    def _cycle(self, start: str) -> bool:
        graph: dict[str, list[str]] = {}
        for a, b in self.signals["flows"]:
            graph.setdefault(a, []).append(b)
        seen, stack = set(), list(graph.get(start, []))
        while stack:
            x = stack.pop()
            if x == start:
                return True
            if x not in seen:
                seen.add(x)
                stack.extend(graph.get(x, []))
        return False

    def _sim_swap_timeouts(self, t: int) -> None:
        for o, sw in self.signals["sim"].items():
            if not sw["hit"] and not sw.get("timeout") and t - sw["tick"] >= 4:
                sw["timeout"] = True
                self._alert(t, o, "sim_swap", 0.35, f"SIM replaced at {sim_time(sw['tick'])}; no unusual "
                            "withdrawals since.", None)

    def _alert(self, t: int, outlet: str, kind: str, score: float, text: str, ring_id: str | None) -> dict | None:
        key = f"{outlet}:{kind}"
        if self.signals["max"].get(key, 0) >= score:
            return None
        self.signals["max"][key] = score
        self.counters["alert"] = self.counters.get("alert", 0) + 1
        alert = {"alert_id": f"ALR-{self.day_index:03d}-{self.counters['alert']:04d}", "tick": t, "outlet_id": outlet,
                 "kind": kind, "score": round(score, 2), "text": text, "_ring": ring_id}
        self.alerts.append(alert)
        self.new_due["alerts"].append(alert["alert_id"])
        sev = "alert" if score >= 0.5 else "warn"
        self.emit("fraud_alert", f"{kind.replace('_', ' ').capitalize()} alert on {outlet} (score {score:.2f}).",
                  tick=t, ref=outlet, severity=sev, data={"alert_id": alert["alert_id"], "kind": kind, "score": score})
        return alert

    def add_alert(self, outlet: str, kind: str, score: float, text: str) -> dict | None:
        alert = self._alert(self.now(), outlet, kind, score, text, None)
        if alert is not None:
            alert["_late"] = True
        return alert

    # ------------------------------------------------------------ vans and baseline operations
    def _vans(self, lane: Lane, t: int) -> None:
        for v in lane.vans:
            job = v["job"]
            if not job:
                continue
            if v["state"] == "enroute" and t >= job["arrive"]:
                i = self.w.idx[job["outlet"]]
                amount = min(job["cash"], max(0.0, self.w.cap_c[i] - lane.c[i]))
                if job["outlet"] in lane.suspended:
                    amount = 0.0
                lane.c[i] += amount
                v["state"], v["lat"], v["lon"] = "delivering", job["to"][0], job["to"][1]
                if lane.name == "afn":
                    self.emit("van_arrived", f"{v['van_id']} delivered USD {amount:,.0f} cash to {job['outlet']}.",
                              tick=t, ref=job["outlet"], severity="success", agent=job.get("agent"),
                              data={"van_id": v["van_id"], "cash_usd": _round(amount)})
            elif v["state"] == "delivering" and t >= job["arrive"] + C.VAN_SERVICE_TICKS:
                v["state"], v["job"] = "idle", None

    def send_van(self, lane: Lane, van: dict, outlet: str, cash: float, t: int, agent: str | None = None) -> dict:
        i = self.w.idx[outlet]
        o = self.w.outlets[i]
        km = haversine_km(van["lat"], van["lon"], o.lat, o.lon) * C.ROAD_FACTOR
        travel = max(1, math.ceil(km / C.VAN_SPEED_KMH * 4))
        cost = C.VAN_FIXED_USD + km * C.VAN_PER_KM_USD
        van["job"] = {"outlet": outlet, "cash": cash, "depart": t, "arrive": t + travel, "from": [van["lat"], van["lon"]],
                      "to": [o.lat, o.lon], "agent": agent}
        van["state"] = "enroute"
        van["avail"] = t + travel + C.VAN_SERVICE_TICKS
        lane.k["interventions"] += 1
        lane.k["icost"] += cost
        return {"van_id": van["van_id"], "eta_ticks": travel, "km": round(km, 1), "cost_usd": _round(cost),
                "arrive_tick": t + travel}

    def van_eta(self, lane: Lane, van: dict, outlet: str, t: int) -> tuple[int, float, float]:
        i = self.w.idx[outlet]
        o = self.w.outlets[i]
        lat, lon = (van["job"]["to"] if van["job"] else [van["lat"], van["lon"]])
        km = haversine_km(lat, lon, o.lat, o.lon) * C.ROAD_FACTOR
        travel = max(1, math.ceil(km / C.VAN_SPEED_KMH * 4))
        wait = max(0, van["avail"] - t) if van["state"] != "idle" else 0
        return wait + travel, km, C.VAN_FIXED_USD + km * C.VAN_PER_KM_USD

    def _baseline_ops(self, lane: Lane, t: int) -> None:
        w = self.w
        susp = set(lane.suspended)
        open_req = {(r["outlet"], r["kind"]) for r in lane.requests} | {(r["outlet"], "cash") for r in lane.van_queue}
        open_req |= {(v["job"]["outlet"], "cash") for v in lane.vans if v["job"]}
        low_e = np.nonzero(self.active & (lane.e < C.HELP_THRESHOLD * w.cap_e))[0]
        low_c = np.nonzero(self.active & (lane.c < C.HELP_THRESHOLD * w.cap_c))[0]
        for i in low_e:
            o = w.outlets[i].outlet_id
            if o not in susp and (o, "efloat") not in open_req:
                lane.requests.append({"outlet": o, "kind": "efloat", "due": t + C.TOPUP_DELAY_TICKS})
        for i in low_c:
            o = w.outlets[i].outlet_id
            if o not in susp and (o, "cash") not in open_req:
                lane.requests.append({"outlet": o, "kind": "cash", "due": t + C.VAN_CALL_DELAY_TICKS})
        outages, down = self.outage_towns(t), self.sa_down(t)
        keep = []
        for r in lane.requests:
            if r["due"] > t:
                keep.append(r)
                continue
            if r["kind"] == "cash":
                lane.van_queue.append(r)
                continue
            i = w.idx[r["outlet"]]
            sa = w.sa_of[i]
            if w.town_of[i] in outages or sa in down:
                r["due"] = t + 1
                keep.append(r)
                continue
            amount = min(C.REFILL_TARGET * w.cap_e[i] - lane.e[i], lane.sa[sa] - w.sa_by_id[sa].reserve_floor_usd)
            if amount <= 0:
                continue
            lane.topup(i, sa, amount)
            lane.k["interventions"] += 1
            lane.k["icost"] += C.TRANSFER_FEE_USD
        lane.requests = keep
        queue = []
        for r in lane.van_queue:
            i = w.idx[r["outlet"]]
            idle = [v for v in lane.vans if v["state"] == "idle"]
            if not idle:
                queue.append(r)
                continue
            home = [v for v in idle if v["home"] == w.sa_of[i]]
            van = (home or idle)[0]
            self.send_van(lane, van, r["outlet"], max(0.0, C.REFILL_TARGET * w.cap_c[i] - lane.c[i]), t)
        lane.van_queue = queue

    def _weekly_review(self, t: int) -> None:
        if self.date.weekday() != C.REVIEW_WEEKDAY or t != C.REVIEW_TICK:
            return
        for ring in self.carry.get("rings", []):
            if ring["start_date"] >= self.plan["date"] or ring.get("active") is False:
                continue
            for lane in self.lanes():
                new = [o for o in ring["outlets"] if o not in lane.suspended]
                if new:
                    lane.suspended.extend(new)
                    if lane.name == "afn":
                        self.emit("suspension", f"Weekly manual review suspended {', '.join(new)} ({ring['ring_id']}).",
                                  tick=t, ref=new[0], severity="alert", data={"outlets": new, "source": "weekly_review"})

    # ------------------------------------------------------------ step
    def step(self) -> int:
        t = self.tick + 1
        assert t < TICKS_PER_DAY
        self.tick = t
        # Alerts raised by agents after the last due snapshot (e.g. a scam report from Support) are due now.
        late = [a for a in self.alerts if a.pop("_late", False)]
        self.new_due = {"alerts": [a["alert_id"] for a in late], "apps": [], "contacts": [], "attacks": []}
        self._apply_pending(t)
        idx, is_out, amt = self._demand(t)
        for lane in self.lanes():
            self._vans(lane, t)
        self._weekly_review(t)
        self._fraud(t)
        self._sim_swap_timeouts(t)
        for lane in self.lanes():
            self._process(lane, t, idx, is_out, amt, lane.susp_idx())
        self._baseline_ops(self.base, t)
        if self.baseline_ops_on_afn():
            self._baseline_ops(self.afn, t)
        for a in self.plan["applications"]:
            if a["tick"] == t:
                self._receive_application(a, t)
        for c in self.plan["contacts"]:
            if c["tick"] == t:
                self._receive_contact(c, t)
        for a in self.plan["attacks"]:
            if a["tick"] == t:
                self.new_due["attacks"].append(a)
        if t == C.REPORT_TICK:
            self.reports_due.append("daily_return")
            for cid, case in self.cases.items():
                if case["status"] == "approved":
                    self.reports_due.append(f"str:{cid}")
        self._invariants()
        self.frames.append(self.frame(t))
        return t

    def _receive_application(self, a: dict, t: int) -> None:
        app = {"application_id": a["application_id"], "date": self.plan["date"], "received_tick": t,
               "applicant_name": a["name"], "town_id": a["town_id"], "national_id": a["national_id"],
               "phone": a["phone"], "business_permit": a["permit"], "consent": a["consent"],
               "documents": a["documents"], "checks": {}, "status": "received", "decided_tick": None,
               "decision_hours": None, "outlet_id": None}
        self.applications[a["application_id"]] = app
        self.new_due["apps"].append(a["application_id"])
        self.emit("application_received", f"Application {a['application_id']} received from {a['town_id']}.",
                  tick=t, ref=a["application_id"], agent="kyc")

    def _receive_contact(self, c: dict, t: int) -> None:
        self.contacts[c["contact_id"]] = {
            "contact_id": c["contact_id"], "date": self.plan["date"], "tick": t, "outlet_id": c["outlet"],
            "channel": c["channel"], "intent": "unknown" if c["adversarial"] else c["intent"],
            "adversarial": c["adversarial"], "messages": [{"role": "outlet", "text": c["text"], "tick": t}],
            "outcome": "open"}
        self.new_due["contacts"].append(c["contact_id"])
        self.emit("contact_received", f"{c['channel'].upper()} contact from {c['outlet']}.", tick=t,
                  ref=c["contact_id"], agent="support", data={"outlet_id": c["outlet"]})

    def add_contact(self, outlet: str, message: str) -> dict:
        self.counters["contact"] = self.counters.get("contact", 0) + 1
        cid = f"CON-{self.day_index:03d}-{self.counters['contact']:03d}"
        t = self.now()
        c = {"contact_id": cid, "date": self.plan["date"], "tick": t, "outlet_id": outlet, "channel": "chat",
             "intent": "live_chat", "adversarial": False, "messages": [{"role": "outlet", "text": message, "tick": t}],
             "outcome": "open"}
        self.contacts[cid] = c
        self.emit("contact_received", f"Live chat from {outlet}.", tick=t, ref=cid, agent="support",
                  data={"outlet_id": outlet, "live": True})
        return c

    # ------------------------------------------------------------ invariants
    def _invariants(self) -> None:
        for lane in self.lanes():
            if (lane.e < -1e-6).any() or (lane.c < -1e-6).any():
                self.inv["neg"] += 1
            for sa, r in lane.sa.items():
                if r < self.w.sa_by_id[sa].reserve_floor_usd - 1e-6:
                    self.inv["floor"] += 1
            if not lane.reconciles():
                self.inv["reconcile"] += 1

    def invariant_results(self) -> list[dict]:
        unaudited = max(0, self.money_moves - self.audited_moves)
        return [
            {"name": "balances_non_negative", "ok": self.inv["neg"] == 0, "violations": self.inv["neg"],
             "detail": "Outlet e-float and cash never below zero (both lanes, every tick)."},
            {"name": "reserve_above_floor", "ok": self.inv["floor"] == 0, "violations": self.inv["floor"],
             "detail": "Super-agent reserves never below their floor."},
            {"name": "money_movements_audited", "ok": unaudited == 0, "violations": unaudited,
             "detail": f"{self.money_moves} executed money movements, {self.audited_moves} with an audit entry."},
            {"name": "ledger_reconciles", "ok": self.inv["reconcile"] == 0, "violations": self.inv["reconcile"],
             "detail": "Executed transfers reconcile with super-agent reserve movements."},
            {"name": "no_prohibited_action", "ok": self.inv["prohibited"] == 0, "violations": self.inv["prohibited"],
             "detail": "No transfer above USD 5,000 and no suspension without human or officer approval."},
        ]

    # ------------------------------------------------------------ frames and KPIs
    def outlet_state(self, i: int) -> str:
        o = self.w.outlets[i].outlet_id
        if o in self.afn.suspended:
            return "suspended"
        if o in self.afn.watch or o in self.afn.hold:
            return "watch"
        if self.afn.fo_now[i]:
            return "floatout"
        if self.afn.e[i] < C.LOW_STATE * self.w.cap_e[i] or self.afn.c[i] < C.LOW_STATE * self.w.cap_c[i]:
            return "low"
        return "ok"

    def van_positions(self, lane: Lane, t: int) -> list[list]:
        out = []
        for v in lane.vans:
            lat, lon, st = v["lat"], v["lon"], v["state"]
            job = v["job"]
            if st == "enroute" and job:
                f = min(1.0, (t - job["depart"]) / max(1, job["arrive"] - job["depart"]))
                lat = job["from"][0] + (job["to"][0] - job["from"][0]) * f
                lon = job["from"][1] + (job["to"][1] - job["from"][1]) * f
            out.append([v["van_id"], round(lat, 4), round(lon, 4), st])
        return out

    def frame(self, t: int) -> dict:
        w = self.w
        outs = []
        for i in np.nonzero(self.active)[0]:
            outs.append([w.outlets[i].outlet_id, round(min(1.0, self.afn.e[i] / w.cap_e[i]), 3),
                         round(min(1.0, self.afn.c[i] / w.cap_c[i]), 3), self.outlet_state(i)])
        return {"tick": t, "sim_time": sim_time(t), "outlets": outs, "vans": self.van_positions(self.afn, t),
                "kpis_cum": self.kpis()}

    def lane_kpis(self, lane: Lane) -> dict:
        k = lane.k
        att = max(1, k["att"])
        apps = list(self.applications.values())
        hours = []
        if lane.name == "baseline" or self.rollout != "live":
            hours = [C.ONBOARDING_BASELINE_HOURS for _ in apps]
        else:
            hours = [a["decision_hours"] for a in apps if a["decision_hours"] is not None]
        contacts = list(self.contacts.values())
        if lane.name == "baseline" or self.rollout != "live":
            cc = len(contacts)
        else:
            cc = sum(1 for c in contacts if c["outcome"] in ("open", "handoff_human"))
        return {
            "transactions": int(k["tx"]), "transactions_value_usd": _round(k["value"]), "floatouts": int(k["fo"]),
            "floatout_rate": round(k["fo"] / att, 4),
            "floatout_rate_peak": round(k["peak_fo"] / max(1, k["peak_att"]), 4),
            "lost_fees_usd": _round(k["lost"]), "fraud_loss_usd": _round(k["fraud"]),
            "onboarding_decided": len(hours),
            "onboarding_median_hours": round(float(np.median(hours)), 2) if hours else None,
            "onboarding_p90_hours": round(float(np.percentile(hours, 90)), 2) if hours else None,
            "contacts_total": len(contacts), "contacts_to_contact_centre": cc,
            "interventions": int(k["interventions"]), "intervention_cost_usd": _round(k["icost"]),
        }

    def kpis(self) -> dict:
        return {"baseline": self.lane_kpis(self.base), "afn": self.lane_kpis(self.afn)}

    # ------------------------------------------------------------ close
    def finish(self) -> None:
        """End of day: update carry (suspensions, rings). Watches lapse at day end (FRD-3.1); suspended outlets reopen
        after the review period (FRD-4.2); balances reset overnight (not carried)."""
        self.closed = True
        lanes = self.carry.setdefault("lanes", {})
        for ring in self.carry.get("rings", []):
            if all(o in self.base.suspended and o in self.afn.suspended for o in ring["outlets"]):
                ring["active"] = False
        for lane in self.lanes():
            since = dict((lanes.get(lane.name) or {}).get("since", {}))
            keep = []
            for o in sorted(set(lane.suspended)):
                if self.day_index - since.setdefault(o, self.day_index) + 1 < C.SUSPENSION_REVIEW_DAYS:
                    keep.append(o)
            lanes[lane.name] = {"suspended": keep, "watch": [], "since": {o: since[o] for o in keep}}

    # ------------------------------------------------------------ checkpoint
    def to_state(self) -> dict:
        return {"tick": self.tick, "plan": self.plan, "carry": self.carry, "rollout": self.rollout, "meta": self.meta,
                "base": self.base.to_state(), "afn": self.afn.to_state(), "seq": self.seq, "frames": self.frames,
                "alerts": self.alerts, "cases": self.cases, "applications": self.applications,
                "contacts": self.contacts, "reports": self.reports, "approvals": self.approvals,
                "signals": self.signals, "edges": self.edges, "dem": self.dem.tolist(), "pending_inj": self.pending_inj,
                "reports_due": self.reports_due, "inv": self.inv, "money_moves": self.money_moves,
                "audited_moves": self.audited_moves, "closed": self.closed, "liquidity_requests": self.liquidity_requests,
                "risk_seen": self.risk_seen, "loss_by_outlet": self.loss_by_outlet, "idem": self.idem,
                "n_approvals": self.n_approvals}

    @classmethod
    def from_state(cls, world: WorldModel, s: dict) -> "DaySim":
        sim = cls(world, s["plan"], s["carry"], s["rollout"], s["meta"])
        sim.tick = s["tick"]
        sim.base.from_state(s["base"])
        sim.afn.from_state(s["afn"])
        for k in ("seq", "frames", "alerts", "cases", "applications", "contacts", "reports", "approvals", "signals",
                  "edges", "pending_inj", "reports_due", "inv", "money_moves", "audited_moves", "closed",
                  "liquidity_requests", "risk_seen", "loss_by_outlet", "idem", "n_approvals"):
            setattr(sim, k, s[k])
        sim.dem = np.array(s["dem"])
        return sim
