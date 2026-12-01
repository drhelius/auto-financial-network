"""The digital twin: one simulated day in paired lanes.

Every random draw (customers, fraud attempts, messages, applications, outages) is made once per day and shared by all
lanes, so the only difference between lanes is what the agents do. The twin stands in for the provider's systems:
the gateway is its only writer for agent actions.
"""

import math
import statistics
from dataclasses import dataclass, field
from datetime import date

from afn_shared.contracts import SA_RESERVE_FLOOR
from afn_shared.messages import INTENTS, TEXT

from afn_core.world import (
    HORIZON,
    TICK_MIN,
    TICKS,
    World,
    clock,
    day_date,
    is_payday,
    phase,
    rates,
    rng,
    tick_of,
    travel_ticks,
)

FEE_RATE = 0.015
LOW = 0.12
BUFFER = 0.03
COOLDOWN = 12
TRANSFER_MIN = 12
VAN_HANDLING = 4
OFFICER_TICKS = (tick_of("10:00"), tick_of("12:00"), tick_of("14:00"), tick_of("16:00"))
REVIEW_TICK = tick_of("10:00")
AGGREGATOR = "BEN-AGG"
MEAN_DEP, MEAN_WDR = 13.0, 16.0


def hours(day_n: int, tick: int) -> float:
    return (day_n - 1) * 24 + tick * TICK_MIN / 60


def poisson(r, lam: float) -> int:
    if lam <= 0:
        return 0
    k, p, lim = 0, 1.0, math.exp(-lam)
    while True:
        p *= r.random()
        if p <= lim:
            return k
        k += 1


@dataclass
class LaneCfg:
    id: str
    ops: str
    brain: str | None = None


@dataclass
class Carry:
    suspended: dict[str, dict] = field(default_factory=dict)
    burned: set[str] = field(default_factory=set)
    kyc_queue: list[str] = field(default_factory=list)
    apps: dict[str, dict] = field(default_factory=dict)
    waiting_info: dict[str, float] = field(default_factory=dict)
    flags: dict[str, list[dict]] = field(default_factory=dict)


# ---------------------------------------------------------------- scenario

RINGS = [
    {"id": "R1", "day": 12, "at": "11:00", "style": "collusion", "beneficiary": "BEN-08", "town": "NKR", "slot": 0},
    {"id": "R2", "day": 26, "at": "09:30", "style": "simswap", "beneficiary": "BEN-11", "town": "NBO", "slot": 0},
    {"id": "R3", "day": 38, "at": "13:00", "style": "layering", "beneficiary": "BEN-14", "town": "MCH", "slot": 0},
    {"id": "R4", "day": 47, "at": "10:30", "style": "collusion", "beneficiary": "BEN-15", "town": "NBO", "slot": 1},
    {"id": "R5", "day": 61, "at": "10:00", "style": "simswap", "beneficiary": "BEN-17", "town": "NBO", "slot": 2},
]
KYC_WAVES = {35: 9, 52: 8}


def ring_members(w: World, ring_id: str) -> list[str]:
    ring = next((r for r in RINGS if r["id"] == ring_id), {"town": "NBO", "slot": int(ring_id[1:]) % 3})
    cands = sorted(o.id for o in w.outlets if o.ring_candidate and o.town == ring["town"])
    k = ring["slot"] * 6 % max(1, len(cands))
    return sorted((cands + cands)[k:k + 6])


def outages_for(w: World, n: int) -> list[tuple[str, int, int]]:
    if n == 61:
        return [("KTU", tick_of("09:00"), tick_of("13:00"))]
    r = rng("outage", n)
    out = []
    for town in ("MCH", "KTU", "GRS"):
        if r.random() < 0.18:
            start = r.randrange(tick_of("07:00"), tick_of("16:00"))
            out.append((town, start, min(TICKS - 1, start + r.randrange(24, 60))))
    return out


# ---------------------------------------------------------------- shared draws for one day

class Draws:
    """Everything random about a day, drawn once and shared by every lane."""

    def __init__(self, w: World, n: int, seed: int):
        self.n, self.date, self.seed = n, day_date(n), seed
        d = self.date
        self.demand: list[list[tuple[int, float]]] = [[] for _ in range(TICKS)]
        for i, o in enumerate(w.outlets):
            r = rng(seed, n, "demand", o.id)
            for t in range(TICKS):
                dep, wdr = rates(o, d, t)
                for _ in range(poisson(r, dep)):
                    self.demand[t].append((i, min(400.0, MEAN_DEP * r.lognormvariate(-0.2, 0.62))))
                for _ in range(poisson(r, wdr)):
                    self.demand[t].append((i, -min(400.0, MEAN_WDR * r.lognormvariate(-0.2, 0.62))))
        r = rng(seed, n, "order")
        for t in range(TICKS):
            r.shuffle(self.demand[t])
        r = rng(seed, n, "habit")
        self.habit = [r.uniform(0.38, 0.62) for _ in w.outlets]
        r = rng(seed, n, "notice")
        self.notice = [[r.random() for _ in w.outlets] for _ in range(TICKS)]
        self.help_delay = [r.randrange(9, 16) for _ in w.outlets]
        r = rng(seed, n, "forecast_error")
        self.bias = [(r.gauss(1, 0.15), r.gauss(1, 0.15)) for _ in w.outlets]
        self.outages = outages_for(w, n)
        self.fraud = self._fraud(w)
        self.messages = self._messages(w)
        self.apps = self._apps(w)

    def outage(self, town: str, t: int) -> bool:
        return any(o[0] == town and o[1] <= t <= o[2] for o in self.outages)

    def _fraud(self, w: World) -> list[dict]:
        ops = []
        for ring in RINGS:
            if ring["day"] > self.n or ring["day"] < self.n - 21:
                continue
            ops += ring_ops(w, ring, self.n, self.seed)
        r = rng(self.seed, self.n, "decoys")
        for o in w.outlets:
            if not o.busy_payer:
                continue
            ops.append({"tick": r.randrange(tick_of("08:00"), tick_of("18:00")), "kind": "beneficiary", "ring": None,
                        "outlet": o.id, "beneficiary": AGGREGATOR, "amount": round(r.uniform(300, 900), -1)})
            if is_payday(self.date):
                t0 = tick_of("10:00") + r.randrange(0, 18)
                for k in range(3):
                    ops.append({"tick": t0 + k * 2, "kind": "large_cashout", "ring": None, "outlet": o.id,
                                "amount": round(r.uniform(820, 990), -1)})
        ops.sort(key=lambda x: x["tick"])
        return ops

    def _messages(self, w: World) -> list[dict]:
        r = rng(self.seed, self.n, "messages")
        n = poisson(r, 70 if is_payday(self.date) else 42)
        names, weights = list(INTENTS), list(INTENTS.values())
        heavy = [o.daily_tx for o in w.outlets]
        out = []
        for k in range(n):
            o = r.choices(w.outlets, weights=heavy)[0]
            intent = r.choices(names, weights=weights)[0]
            lang = o.language
            channel = r.choices(["ussd", "sms", "whatsapp"],
                                weights={"sheng": [1, 3, 6], "sw": [4, 4, 2], "en": [2, 3, 5]}[lang])[0]
            text = r.choice(TEXT[intent][lang]).format(other=r.choice(w.outlets).id)
            out.append({"id": f"MSG-{self.n:02d}-{k + 1:03d}", "tick": r.randrange(2, TICKS - 6), "outlet": o.id,
                        "intent": intent, "language": lang, "channel": channel, "text": text})
        out.sort(key=lambda m: m["tick"])
        return out

    def _apps(self, w: World) -> list[dict]:
        r = rng(self.seed, self.n, "apps")
        n = poisson(r, 2.8) + KYC_WAVES.get(self.n, 0)
        return [make_app(w, r, f"APP-{self.n:02d}-{k + 1:02d}", self.n, r.randrange(0, TICKS - 12)) for k in range(n)]


def ring_ops(w: World, ring: dict, n: int, seed: int) -> list[dict]:
    members = ring_members(w, ring["id"])
    r = rng(seed, n, "ring", ring["id"])
    start = tick_of(ring["at"]) if n == ring["day"] else tick_of("07:30")
    ops = []
    style = ring["style"]
    for m in members:
        k = poisson(r, {"simswap": 2.2, "collusion": 1.6, "layering": 1.2}[style])
        if n == ring["day"] and style != "layering":
            k = max(1, k)
        for j in range(k):
            t = r.randrange(start + 1, start + 13) if j == 0 and n == ring["day"] else r.randrange(start + 1, TICKS - 2)
            amount = round(r.uniform(150, 480) if style == "layering" else r.uniform(260, 960), -1)
            ops.append({"tick": t, "kind": "simswap_cashout" if style != "layering" else "cashout", "ring": ring["id"],
                        "outlet": m, "amount": amount, "swap_min": r.randrange(10, 55)})
        if style != "simswap" or r.random() < 0.8:
            ops.append({"tick": r.randrange(start + 1, TICKS - 2), "kind": "beneficiary", "ring": ring["id"],
                        "outlet": m, "beneficiary": ring["beneficiary"], "amount": round(r.uniform(300, 800), -1)})
    if style in ("collusion", "layering"):
        for a, b in zip(members, members[1:] + members[:1], strict=False):
            if r.random() < 0.7:
                ops.append({"tick": r.randrange(start + 1, TICKS - 2), "kind": "circular", "ring": ring["id"],
                            "outlet": a, "to": b, "amount": round(r.uniform(100, 400), -1)})
    return ops


SURNAMES = [("Mohamed Ali Hassan", "Mohammed Ali Hasan"), ("Achieng Mary Otieno", "Mary Achieng Otieno"),
            ("Abdi Noor Ibrahim", "Abdinoor Ibrahim"), ("Grace Wanjiku", "Grace Wanjiku Kamau")]


def make_app(w: World, r, app_id: str, n: int, tick: int) -> dict:
    town = r.choice(list(w.towns))
    checks = {"identity": "match", "documents": "complete", "sanctions": "clear", "duplicate": "none",
              "consent": "recorded"}
    notes: dict[str, str] = {}
    x = r.random()
    if x < 0.08:
        checks["documents"] = "missing"
        notes["documents"] = r.choice(["Back of the national ID card not uploaded.", "Business permit missing."])
    elif x < 0.13:
        checks["consent"] = "missing"
        notes["consent"] = "The applicant did not confirm the data-processing consent screen."
    elif x < 0.19:
        a, b = r.choice(SURNAMES)
        checks["sanctions"] = "near_match"
        notes["sanctions"] = f"Applicant '{a}' resembles listed name '{b}'; date of birth differs by {r.randint(4, 15)} years."
    elif x < 0.24:
        a, b = r.choice(SURNAMES)
        checks["identity"] = "partial"
        notes["identity"] = f"Registry name '{b}', application name '{a}'."
    elif x < 0.28:
        other = r.choice([o for o in w.outlets if o.ring_candidate] if r.random() < 0.5 else w.outlets)
        checks["duplicate"] = "match"
        notes["duplicate"] = f"National ID already registered to the owner of {other.id}."
    truth = "approve"
    if checks["documents"] == "missing" or checks["consent"] == "missing":
        truth = "request_info"
    elif checks["sanctions"] != "clear" or checks["identity"] != "match":
        truth = "escalate"
    elif checks["duplicate"] == "match":
        truth = "escalate_fraud"
    first = r.choice(["Wanjiru", "Otieno", "Halima", "Kamau", "Atieno", "Mutua", "Amina", "Kiprono"])
    return {"id": app_id, "day": n, "tick": tick, "arrived_h": hours(n, tick), "ready_h": hours(n, tick) +
            r.uniform(0.5, 7), "town": town, "checks": checks,
            "notes": notes, "truth": truth, "applicant": f"Applicant {app_id[-5:]}", "first": first,
            "language": r.choice(["sw", "en"]), "info_delay_h": r.uniform(4, 30), "status": "received",
            "history": [], "ok_after_info": True}


def initial_carry(w: World, start_day: int, size: int = 40) -> Carry:
    r = rng("backlog", size)
    apps = []
    for k in range(size):
        age = r.uniform(0.2, 14 * size / 40)
        apps.append(make_app(w, r, f"APP-00-{k + 1:02d}", 0, 0) | {"arrived_h": hours(start_day, 0) - age * 24})
    apps.sort(key=lambda a: a["arrived_h"])
    c = Carry()
    for a in apps:
        a["history"] = [{"h": a["arrived_h"], "what": "received"}]
        c.apps[a["id"]] = a
        c.kyc_queue.append(a["id"])
    return c


# ---------------------------------------------------------------- one lane

class Lane:
    def __init__(self, sim: "DaySim", cfg: LaneCfg, carry: Carry):
        w = sim.w
        self.sim, self.w, self.cfg, self.carry = sim, w, cfg, carry
        self.id = cfg.id
        self.afn = cfg.ops == "afn" and sim.phase in ("shadow", "live")
        self.live = cfg.ops == "afn" and sim.phase == "live"
        self.cash = [0.0] * len(w.outlets)
        self.ef = [0.0] * len(w.outlets)
        self.planned = False
        for i, o in enumerate(w.outlets):
            share = sim.draws.habit[i]
            if self.live:
                share = sim.plan_share(i)
                self.planned = True
            self.cash[i] = round(o.capital * share, 2)
            self.ef[i] = round(o.capital - self.cash[i], 2)
        self.sa = {k: s.efloat for k, s in w.supers.items()}
        self.vans = {k: {"free": 0, "town": v.base} for k, v in w.vans.items()}
        self.van_queue: list[int] = []
        self.arrivals: list[dict] = []
        self.inflight: dict[str, dict] = {}
        self.self_help: dict[int, int] = {}
        self.cooldown: dict[str, int] = {}
        self.auto_sum: dict[str, float] = {}
        self.watch: set[str] = set()
        self.status = [0] * len(w.outlets)
        self.out_now = [0] * len(w.outlets)
        self.signals: list[dict] = []
        self.pending_sig: list[dict] = []
        self.alerts: dict[str, dict] = {}
        self.alert_of: dict[str, str] = {}
        self.cases: dict[str, dict] = {}
        self.case_of: dict[str, str] = {}
        self.ben_today: dict[str, set[str]] = {}
        self.flows: list[tuple[str, str, int]] = []
        self.swaps: dict[str, list[dict]] = {}
        self.conversations: dict[str, dict] = {}
        self.reports: dict[str, dict] = {}
        self.sms: list[dict] = []
        self.moves: list[dict] = []
        self.m = {"attempted": 0, "failed": 0, "value": 0.0, "lost_fees": 0.0, "fraud_loss": 0.0, "fraud_ops": 0,
                  "fraud_blocked": 0, "contacts": 0, "messages": 0, "transfers": 0, "vans": 0, "self_help": 0,
                  "intervention_cost": 0.0, "suspensions": 0, "false_suspensions": 0, "alerts": 0,
                  "weak_dropped": 0, "kyc_received": 0, "kyc_approved": 0, "kyc_hours": [], "reports": 0,
                  "failed_by_outlet": [0] * len(w.outlets), "attempted_by_outlet": [0] * len(w.outlets)}

    # ------------------------------------------------------------ helpers
    def o(self, oid: str):
        return self.w.outlet(oid)

    def i(self, oid: str) -> int:
        return self.w.idx[oid]

    def suspended(self, oid: str) -> bool:
        return oid in self.carry.suspended

    def reopen(self, n: int) -> None:
        for oid, s in list(self.carry.suspended.items()):
            if n - s["day"] >= 7:
                del self.carry.suspended[oid]

    # ------------------------------------------------------------ the tick
    def step(self, t: int) -> list[dict]:
        events: list[dict] = []
        d = self.sim.draws
        self.out_now = [0] * len(self.cash)
        for a in [a for a in self.arrivals if a["tick"] <= t]:
            self.arrivals.remove(a)
            i = self.i(a["outlet"])
            self.cash[i] += a["cash"]
            self.ef[i] += a["ef"]
            self.inflight.pop(a["outlet"], None)
            self.moves = [mv for mv in self.moves if mv["ref"] != a["ref"]]
            if a.get("van"):
                self.vans[a["van"]]["town"] = self.o(a["outlet"]).town
        for i, amt in d.demand[t]:
            oid = self.w.outlets[i].id
            if self.suspended(oid):
                continue
            self.m["attempted"] += 1
            self.m["attempted_by_outlet"][i] += 1
            a = abs(amt)
            if amt > 0:
                ok = self.ef[i] >= a
                if ok:
                    self.ef[i] -= a
                    self.cash[i] += a
            else:
                ok = self.cash[i] >= a
                if ok:
                    self.cash[i] -= a
                    self.ef[i] += a
            if ok:
                self.m["value"] += a
            else:
                self.m["failed"] += 1
                self.m["failed_by_outlet"][i] += 1
                self.m["lost_fees"] += a * FEE_RATE
                self.out_now[i] += 1
        self._fraud(t, events)
        self._self_help(t)
        self._vans(t)
        self._messages(t, events)
        self._kyc(t, events)
        if self.afn:
            self._detect(t, events)
            if t % 3 == 0:
                self._forecast(t, events)
        for i, o in enumerate(self.w.outlets):
            if self.suspended(o.id):
                s = 4
            elif o.id in self.watch:
                s = 3
            elif self.out_now[i]:
                s = 2
            elif o.id in self.inflight:
                s = 5
            elif min(self.cash[i], self.ef[i]) < LOW * o.capital:
                s = 1
            else:
                s = 0
            self.status[i] = s
        if t == TICKS - 1 and self.afn:
            events.append(self.sim.report_event(self, "cbk"))
        return events

    # ------------------------------------------------------------ fraud
    def _fraud(self, t: int, events: list[dict]) -> None:
        if self.sim.date.weekday() == 0 and t == REVIEW_TICK:
            self._weekly_review(self.sim.n)
        for op in self.sim.draws.fraud:
            if op["tick"] != t:
                continue
            oid = op["outlet"]
            if self.suspended(oid) or (op["ring"] and oid in self.carry.burned):
                continue
            kind = op["kind"]
            if kind in ("simswap_cashout", "cashout"):
                if oid in self.watch and op["amount"] > 500:
                    self.m["fraud_blocked"] += 1
                    continue
                self.m["fraud_loss"] += op["amount"]
                self.m["fraud_ops"] += 1
                if kind == "simswap_cashout":
                    self.swaps.setdefault(oid, []).append({"tick": t, "amount": op["amount"],
                                                           "swap_min": op["swap_min"]})
                    self._signal(t, oid, "sim_swap", 0.7, f"SIM swap {op['swap_min']} min before a USD "
                                 f"{op['amount']:.0f} cash-out")
                elif op["amount"] >= 400:
                    self._signal(t, oid, "structuring", 0.35, f"Cash-out of USD {op['amount']:.0f}")
            elif kind == "large_cashout":
                self._signal(t, oid, "structuring", 0.45, f"Cash-out of USD {op['amount']:.0f}, just under the "
                             "USD 1,000 reporting threshold")
            elif kind == "beneficiary":
                ben = op["beneficiary"]
                payers = self.ben_today.setdefault(ben, set())
                payers.add(oid)
                self.flows.append((oid, ben, t))
                if len(payers) >= 3:
                    score = 0.3 if ben == AGGREGATOR else 0.55
                    for p in sorted(payers):
                        self._signal(t, p, "shared_beneficiary", score,
                                     f"{len(payers)} outlets sent e-float to {ben} today", once=f"ben:{ben}:{p}")
            elif kind == "circular":
                self.flows.append((oid, op["to"], t))
                self._signal(t, oid, "circular", 0.45, f"E-float passed in a circle through {op['to']}",
                             once=f"circ:{oid}")

    def _signal(self, t: int, oid: str, kind: str, score: float, text: str, once: str | None = None) -> None:
        if not self.afn:
            return
        if once and any(s.get("once") == once for s in self.signals):
            return
        s = {"id": f"SIG-{self.sim.n:02d}-{len(self.signals) + 1:03d}", "tick": t, "outlet": oid, "kind": kind,
             "score": score, "text": text, "once": once}
        self.signals.append(s)
        if score < 0.4:
            self.m["weak_dropped"] += 1
            return
        case_id = self.case_of.get(oid)
        if case_id:
            self.cases[case_id]["new_signals"].append(s["id"])
            return
        aid = self.alert_of.get(oid)
        if aid and self.alerts[aid]["status"] == "open":
            self.alerts[aid]["signals"].append(s["id"])
            return
        self.pending_sig.append(s)

    def _weekly_review(self, n: int) -> None:
        for ring in self.sim.rings():
            if ring["day"] >= n - 1 or ring["day"] < n - 21:
                continue
            for m in ring_members(self.w, ring["id"]):
                if m not in self.carry.burned and not self.suspended(m):
                    self.carry.suspended[m] = {"day": n, "by": "weekly review", "case": None}
                    self.carry.burned.add(m)
                    self.m["suspensions"] += 1

    def _detect(self, t: int, events: list[dict]) -> None:
        recent = [s for s in self.pending_sig if t - s["tick"] <= 24]
        self.pending_sig = recent
        towns: dict[str, list[dict]] = {}
        for s in recent:
            towns.setdefault(self.o(s["outlet"]).town, []).append(s)
        for town, sigs in towns.items():
            strong = {s["outlet"] for s in sigs if s["score"] >= 0.5}
            if sum(s["score"] for s in sigs) < 2.0 or len(strong) < 3:
                continue
            outlets = {s["outlet"] for s in sigs}
            for ben, payers in self.ben_today.items():
                if ben != AGGREGATOR and payers & outlets:
                    outlets |= {p for p in payers if not self.suspended(p) and p not in self.case_of}
            outlets = sorted(outlets)
            aid = f"ALR-{self.sim.n:02d}-{len(self.alerts) + 1:02d}"
            self.alerts[aid] = {"id": aid, "tick": t, "town": town, "outlets": outlets,
                                "signals": [s["id"] for s in sigs], "score": round(sum(s["score"] for s in sigs), 2),
                                "status": "open"}
            self.pending_sig = [s for s in self.pending_sig if s not in sigs]
            for oid in outlets:
                self.alert_of[oid] = aid
            self.m["alerts"] += 1
            events.append(self.sim.event(self, "fraud", "fraud_alert", aid,
                                         {"outlets": outlets, "score": self.alerts[aid]["score"]}))

    # ------------------------------------------------------------ float
    def _self_help(self, t: int) -> None:
        d = self.sim.draws
        for i, o in enumerate(self.w.outlets):
            if self.suspended(o.id) or o.id in self.inflight or self.self_help.get(i, -99) > t - 18:
                continue
            low_ef = self.ef[i] < LOW * o.capital
            low_cash = self.cash[i] < LOW * o.capital
            if not (low_ef or low_cash) or d.notice[t][i] > 0.3:
                continue
            self.self_help[i] = t
            self.m["self_help"] += 1
            if low_ef and self.cash[i] > 0.3 * o.capital:
                amt = round(min(0.35 * o.capital, self.cash[i] - 0.1 * o.capital), -1)
                self.cash[i] -= amt
                ref = f"SH-{o.id}-{t}"
                self.arrivals.append({"tick": t + d.help_delay[i], "outlet": o.id, "cash": 0, "ef": amt, "ref": ref})
                self.inflight[o.id] = {"kind": "self", "eta": t + d.help_delay[i], "ref": ref}
            elif low_cash:
                self.van_queue.append(i)
                self.inflight[o.id] = {"kind": "queue", "eta": None, "ref": f"Q-{o.id}-{t}"}

    def _vans(self, t: int) -> None:
        while self.van_queue:
            i = self.van_queue[0]
            o = self.w.outlets[i]
            free = [v for v, s in self.vans.items() if s["free"] <= t]
            if not free:
                return
            v = min(free, key=lambda k: travel_ticks(self.w, self.vans[k]["town"], o))
            self.van_queue.pop(0)
            eta = t + 6 + travel_ticks(self.w, self.vans[v]["town"], o) + VAN_HANDLING
            amt = round(0.4 * o.capital, -1)
            ref = f"VQ-{o.id}-{t}"
            self.vans[v]["free"] = eta + 2
            self.arrivals.append({"tick": eta, "outlet": o.id, "cash": amt, "ef": -min(amt, max(0.0, self.ef[i])),
                                  "ref": ref, "van": v})
            self.inflight[o.id] = {"kind": "van", "eta": eta, "ref": ref}
            self.moves.append({"kind": "van", "ref": ref, "from": self.vans[v]["town"], "to": o.id, "eta": eta,
                               "start": t})
            self.m["vans"] += 1
            self.m["intervention_cost"] += 4 + 0.12 * travel_ticks(self.w, o.town, o) * TICK_MIN / 60 * 55

    def forecast(self, i: int, t: int) -> dict:
        o = self.w.outlets[i]
        c, e = self.cash[i], self.ef[i]
        for a in self.arrivals:
            if a["outlet"] == o.id:
                c, e = c + a["cash"], e + a["ef"]
        floor = BUFFER * o.capital
        need_cash = need_ef = 0.0
        eta_cash = eta_ef = None
        for k in range(1, HORIZON + 13):
            tt = t + k
            if tt >= TICKS:
                break
            dep, wdr = self.sim.expected(i, tt)
            c += dep * MEAN_DEP - wdr * MEAN_WDR
            e += wdr * MEAN_WDR - dep * MEAN_DEP
            if c < floor:
                eta_cash = eta_cash or k
                need_cash = max(need_cash, floor - c)
            if e < floor:
                eta_ef = eta_ef or k
                need_ef = max(need_ef, floor - e)
        side, eta, need = None, None, 0.0
        if eta_cash and (not eta_ef or eta_cash <= eta_ef):
            side, eta, need = "cash", eta_cash, need_cash
        elif eta_ef:
            side, eta, need = "efloat", eta_ef, need_ef
        return {"side": side, "eta_ticks": eta, "need": round(need + 0.1 * o.capital, -1)}

    def _forecast(self, t: int, events: list[dict]) -> None:
        for i, o in enumerate(self.w.outlets):
            if self.suspended(o.id) or o.id in self.inflight or self.cooldown.get(o.id, -1) > t:
                continue
            f = self.forecast(i, t)
            if f["side"] and f["eta_ticks"] <= HORIZON:
                self.cooldown[o.id] = t + COOLDOWN
                events.append(self.sim.event(self, "float", "float_risk", o.id,
                                             {"side": f["side"], "eta_min": f["eta_ticks"] * TICK_MIN}))

    def options(self, oid: str, t: int, side: str | None = None) -> dict:
        i = self.i(oid)
        o = self.o(oid)
        f = self.forecast(i, t)
        side = side or f["side"] or ("cash" if self.cash[i] < self.ef[i] else "efloat")
        eta_out = (f["eta_ticks"] or HORIZON + 12) * TICK_MIN
        amount = max(100.0, min(f["need"] or 0.25 * o.capital, 0.6 * o.capital))
        amount = float(round(amount, -1))
        town = self.w.towns[o.town]
        sa = town.sa
        opts = []
        tr_ok, tr_note = True, ""
        if side == "cash":
            tr_ok, tr_note = False, "E-float does not fix a cash shortage."
        elif self.sim.draws.outage(o.town, t):
            tr_ok, tr_note = False, f"Network outage in {town.name}: instant transfers fail."
        elif self.sa[sa] - amount < SA_RESERVE_FLOOR:
            tr_ok, tr_note = False, f"{sa} would fall below its reserve floor."
        opts.append({"id": f"OPT-{t}-{oid}-T", "kind": "transfer", "source": sa, "amount_usd": amount,
                     "eta_min": TRANSFER_MIN, "cost_usd": round(0.5 + 0.001 * amount, 2), "feasible": tr_ok,
                     "lands_before": TRANSFER_MIN < eta_out, "note": tr_note})
        best = None
        for v, s in self.vans.items():
            wait = max(0, s["free"] - t)
            eta = (wait + travel_ticks(self.w, s["town"], o) + VAN_HANDLING) * TICK_MIN
            if best is None or eta < best[1]:
                best = (v, eta, s["town"])
        v, eta_v, vtown = best
        cost_v = round(4 + 0.12 * travel_ticks(self.w, vtown, o) * TICK_MIN / 60 * 55, 2)
        opts.append({"id": f"OPT-{t}-{oid}-V", "kind": "van", "van": v, "from": self.w.towns[vtown].name,
                     "amount_usd": amount, "eta_min": eta_v, "cost_usd": cost_v, "feasible": True,
                     "lands_before": eta_v < eta_out, "note": ""})
        dep, wdr = rates(o, self.sim.date, min(TICKS - 1, t + (f["eta_ticks"] or 0)))
        lost = round((wdr if side == "cash" else dep) * 24 * (MEAN_WDR if side == "cash" else MEAN_DEP) * FEE_RATE, 2)
        opts.append({"id": f"OPT-{t}-{oid}-W", "kind": "wait", "amount_usd": 0, "eta_min": None,
                     "cost_usd": lost, "feasible": True, "lands_before": False,
                     "note": "Expected lost fees over the next two hours if it runs out."})
        context = []
        if self.sim.draws.outage(o.town, t):
            context.append(f"Network outage in {town.name} right now.")
        elif any(x[0] == o.town and x[1] > t for x in self.sim.draws.outages):
            context.append(f"An outage is scheduled in {town.name} later today.")
        if o.market_day == self.sim.date.weekday():
            context.append("Market day: demand is about 40% above normal.")
        if is_payday(self.sim.date):
            context.append("Payday: withdrawals are about 70% above normal this afternoon.")
        if oid in self.watch or oid in self.case_of:
            context.append("Outlet is on fraud watch or in an open fraud case.")
        if self.sa[sa] < 8000:
            context.append(f"{sa} e-float is running low.")
        return {"outlet": oid, "town": town.name, "type": o.type, "side": side, "cash": round(self.cash[i], 2),
                "efloat": round(self.ef[i], 2), "capital": o.capital, "eta_floatout_min": f["eta_ticks"] and eta_out,
                "options": opts, "context": context, "language": o.language}

    # ------------------------------------------------------------ support
    def _messages(self, t: int, events: list[dict]) -> None:
        for msg in self.sim.draws.messages + self.sim.extra_messages:
            if msg["tick"] != t:
                continue
            self.m["messages"] += 1
            conv = {"id": msg["id"].replace("MSG", "CNV"), "outlet": msg["outlet"], "channel": msg["channel"],
                    "language": msg["language"], "intent": msg["intent"], "tick": t,
                    "turns": [{"from": "owner", "text": msg["text"], "tick": t}], "status": "open", "tools": []}
            self.conversations[conv["id"]] = conv
            if self.live and not self.sim.controls.get("kill_switch"):
                events.append(self.sim.event(self, "support", "support_message", conv["id"],
                                             {"channel": msg["channel"], "language": msg["language"]}))
            else:
                self.m["contacts"] += 1
                conv["status"] = "staff"
                if self.afn:
                    events.append(self.sim.event(self, "support", "support_message", conv["id"],
                                                 {"channel": msg["channel"], "language": msg["language"]}))

    # ------------------------------------------------------------ kyc
    def _kyc(self, t: int, events: list[dict]) -> None:
        n = self.sim.n
        now = hours(n, t)
        for app in self.sim.draws.apps + self.sim.extra_apps:
            if app["tick"] != t:
                continue
            a = dict(app, history=[{"h": now, "what": "received"}], await_checks=True)
            self.carry.apps[a["id"]] = a
            self.m["kyc_received"] += 1
            if not (self.live and not self.sim.controls.get("kill_switch")):
                self.carry.kyc_queue.append(a["id"])
        for a in self.carry.apps.values():
            if a.get("await_checks") and a.get("ready_h", 0) <= now:
                a["await_checks"] = False
                a["history"].append({"h": now, "what": "checks completed"})
                if self.afn and not self.sim.controls.get("kill_switch") and (
                        self.live or a["id"] in self.carry.kyc_queue):
                    events.append(self.sim.event(self, "kyc", "kyc_application", a["id"], {}))
        for aid, due in list(self.carry.waiting_info.items()):
            if due <= now:
                del self.carry.waiting_info[aid]
                a = self.carry.apps[aid]
                for k, v in list(a["checks"].items()):
                    if v == "missing":
                        a["checks"][k] = "complete" if k == "documents" else "recorded"
                a["notes"] = {k: v for k, v in a["notes"].items() if k not in ("documents", "consent")}
                a["truth"] = "approve" if a["truth"] == "request_info" else a["truth"]
                a["history"].append({"h": now, "what": "applicant replied"})
                if self.live and not self.sim.controls.get("kill_switch"):
                    events.append(self.sim.event(self, "kyc", "kyc_application", aid, {"again": True}))
                else:
                    self.carry.kyc_queue.append(aid)
        if self.sim.date.weekday() < 5 and t in OFFICER_TICKS and self.carry.kyc_queue:
            aid = self.carry.kyc_queue.pop(0)
            a = self.carry.apps[aid]
            if a["truth"] == "request_info":
                a["history"].append({"h": now, "what": "officer asked for information"})
                self.carry.waiting_info[aid] = now + 48
                a["truth"] = "approve"
            elif a["truth"] == "escalate_fraud":
                self.finish_app(a, now, "rejected", "officer")
            else:
                self.finish_app(a, now, "approved", "officer")

    def finish_app(self, a: dict, now: float, status: str, by: str) -> None:
        a["status"] = status
        a["decided_h"] = now
        a["history"].append({"h": now, "what": f"{status} by {by}"})
        if status == "approved":
            self.m["kyc_approved"] += 1
            self.m["kyc_hours"].append(round(now - a["arrived_h"], 2))

    # ------------------------------------------------------------ actions the gateway may execute
    def do_transfer(self, oid: str, source: str, amount: float, t: int, ref: str) -> None:
        self.sa[source] -= amount
        eta = t + math.ceil(TRANSFER_MIN / TICK_MIN)
        self.arrivals.append({"tick": eta, "outlet": oid, "cash": 0.0, "ef": amount, "ref": ref})
        self.inflight[oid] = {"kind": "transfer", "eta": eta, "ref": ref}
        self.moves.append({"kind": "transfer", "ref": ref, "from": source, "to": oid, "eta": eta, "start": t})
        self.auto_sum[oid] = self.auto_sum.get(oid, 0.0) + amount
        self.m["transfers"] += 1
        self.m["intervention_cost"] += 0.5 + 0.001 * amount

    def do_van(self, oid: str, van: str, amount: float, t: int, ref: str) -> int:
        o = self.o(oid)
        s = self.vans[van]
        eta = max(t, s["free"]) + travel_ticks(self.w, s["town"], o) + VAN_HANDLING
        s["free"] = eta + 2
        i = self.i(oid)
        self.arrivals.append({"tick": eta, "outlet": oid, "cash": amount, "ef": -min(amount, max(0.0, self.ef[i])),
                              "ref": ref, "van": van})
        self.inflight[oid] = {"kind": "van", "eta": eta, "ref": ref}
        self.moves.append({"kind": "van", "ref": ref, "from": s["town"], "to": oid, "eta": eta, "start": t})
        self.m["vans"] += 1
        self.m["intervention_cost"] += 4 + 0.12 * travel_ticks(self.w, s["town"], o) * TICK_MIN / 60 * 55
        return eta

    def suspend(self, oids: list[str], case_id: str, by: str) -> None:
        rings = {m for r in self.sim.rings() for m in ring_members(self.w, r["id"]) if r["day"] <= self.sim.n}
        for oid in oids:
            if self.suspended(oid):
                continue
            self.carry.suspended[oid] = {"day": self.sim.n, "by": by, "case": case_id}
            self.m["suspensions"] += 1
            if oid in rings:
                self.carry.burned.add(oid)
            else:
                self.m["false_suspensions"] += 1

    def daily_auto(self, oid: str) -> float:
        return self.auto_sum.get(oid, 0.0)

    def metrics(self) -> dict:
        m = {k: v for k, v in self.m.items() if not isinstance(v, list)}
        m["float_out_rate"] = round(self.m["failed"] / max(1, self.m["attempted"]), 4)
        m["kyc_median_h"] = round(statistics.median(self.m["kyc_hours"]), 1) if self.m["kyc_hours"] else None
        m["kyc_hours"] = self.m["kyc_hours"]
        m["lost_fees"] = round(m["lost_fees"], 2)
        m["value"] = round(m["value"], 2)
        m["intervention_cost"] = round(m["intervention_cost"], 2)
        return m


# ---------------------------------------------------------------- the day

class DaySim:
    def __init__(self, w: World, n: int, lanes: list[LaneCfg], carries: dict[str, Carry], seed: int,
                 controls: dict, phase_override: str | None = None):
        self.w, self.n, self.seed, self.controls = w, n, seed, controls
        self.date: date = day_date(n)
        self.phase = phase_override or phase(n)
        self.draws = Draws(w, n, seed)
        self.extra_messages: list[dict] = []
        self.extra_apps: list[dict] = []
        self.extra_rings: list[dict] = []
        self._plan_cache: dict[int, float] = {}
        self._eid = 0
        self.tick = -1
        self.lanes = {c.id: Lane(self, c, carries.setdefault(c.id, Carry())) for c in lanes}
        for lane in self.lanes.values():
            lane.reopen(n)

    def plan_share(self, i: int) -> float:
        if i not in self._plan_cache:
            o = self.w.outlets[i]
            cum, lo, hi = 0.0, 0.0, 0.0
            for t in range(TICKS):
                dep, wdr = self.expected(i, t)
                cum += wdr * MEAN_WDR - dep * MEAN_DEP
                lo, hi = min(lo, cum), max(hi, cum)
            c0 = (o.capital + hi + lo) / 2
            self._plan_cache[i] = min(0.66, max(0.36, c0 / o.capital))
        return self._plan_cache[i]

    def expected(self, i: int, t: int) -> tuple[float, float]:
        dep, wdr = rates(self.w.outlets[i], self.date, t)
        b = self.draws.bias[i]
        return dep * b[0], wdr * b[1]

    def event(self, lane: Lane, agent: str, kind: str, ref: str, payload: dict) -> dict:
        self._eid += 1
        return {"id": f"EV-{self.n:02d}-{self._eid:04d}", "lane": lane.id, "agent": agent, "kind": kind, "ref": ref,
                "tick": max(0, self.tick), "payload": payload}

    def report_event(self, lane: Lane, kind: str, case_id: str | None = None) -> dict:
        rid = f"RPT-{kind.upper()}-{self.date.isoformat()}" + (f"-{case_id}" if case_id else "")
        lane.reports[rid] = {"id": rid, "kind": kind, "case": case_id, "tick": max(0, self.tick), "status": "due"}
        return self.event(lane, "reporting", "report_due", rid, {"kind": kind})

    def step(self) -> list[dict]:
        self.tick += 1
        events = []
        for lane in self.lanes.values():
            events += lane.step(self.tick)
        return events

    def rings(self) -> list[dict]:
        return RINGS + self.extra_rings

    def open(self) -> list[dict]:
        events = []
        for lane in self.lanes.values():
            if not lane.live:
                continue
            for aid in list(lane.carry.kyc_queue):
                a = lane.carry.apps[aid]
                if not a.get("agent_seen"):
                    lane.carry.kyc_queue.remove(aid)
                    events.append(self.event(lane, "kyc", "kyc_application", aid, {"backlog": True}))
        return events

    def add_ring(self, at_tick: int) -> dict:
        rid = f"R{len(RINGS) + len(self.extra_rings) + 1}"
        ring = {"id": rid, "day": self.n, "at": clock(at_tick), "style": "simswap", "beneficiary": "BEN-21"}
        ops = ring_ops(self.w, ring, self.n, self.seed + 7)
        self.draws.fraud = sorted(self.draws.fraud + [o for o in ops if o["tick"] > at_tick], key=lambda x: x["tick"])
        self.extra_rings.append(ring)
        return ring
