"""World generation (towns, outlets, super-agents, vans) and calendar helpers. Deterministic from the seed."""

import hashlib
import json
import math
import random
from datetime import date, timedelta

import numpy as np
from afn_shared.models import Outlet, SuperAgent, Town, Van

from afn_core import config as C


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def is_payday(d: date) -> bool:
    return d.day >= 25 or d.day == 1


def generate_world(seed: int, n_outlets: int, start_date: date, days: int) -> dict:
    """Return the world document (JSON-able). Outlet traits that drive demand stay inside core."""
    rng = random.Random(f"world:{seed}:{n_outlets}")
    towns = [t.model_copy() for t in C.TOWNS]
    sas = [s.model_copy() for s in C.SUPER_AGENTS]
    vans = [Van(van_id=f"VAN-{i}", super_agent_id=sa, speed_kmh=C.VAN_SPEED_KMH) for i, sa in enumerate(C.VAN_HOMES, 1)]
    n_recent = max(4, round(n_outlets * 0.16))
    waves = [8 + 30 * k for k in range(max(1, (days + 45) // 30))]  # monthly onboarding waves (day offsets)
    outlets, traits = [], {}
    for i in range(1, n_outlets + 1):
        town = rng.choices(towns, weights=[t.weight for t in towns])[0]
        spread = 0.06 if town.tier == "urban" else 0.18
        lo, hi = C.CAP_RANGE[town.tier]
        cap_e = round(rng.uniform(lo, hi) / 50) * 50
        cap_c = round(rng.uniform(lo, hi) / 50) * 50
        if i > n_outlets - n_recent:
            k = i - (n_outlets - n_recent)
            onboarded = start_date + timedelta(days=waves[k % len(waves)] + rng.randint(0, 3))
        else:
            onboarded = start_date - timedelta(days=rng.randint(60, 1500))
        oid = f"OUT-{i:03d}"
        outlets.append(Outlet(
            outlet_id=oid, name=f"{rng.choice(C.NAMES)} {rng.choice(C.SHOP_WORDS)}", town_id=town.town_id,
            super_agent_id=C.SA_FOR[town.town_id], lat=round(town.lat + rng.gauss(0, spread), 4),
            lon=round(town.lon + rng.gauss(0, spread), 4), tier=town.tier, owner_gender=rng.choice("FM"),
            onboarded_on=onboarded, efloat_capacity_usd=cap_e, cash_capacity_usd=cap_c,
            opening_efloat_usd=round(cap_e * rng.uniform(*C.OPENING_FRACTION) / 10) * 10,
            opening_cash_usd=round(cap_c * rng.uniform(*C.OPENING_FRACTION) / 10) * 10,
            connectivity=round(rng.uniform(0.6 if town.tier == "urban" else 0.3, 1.0), 2),
            device_id=f"DEV-{rng.randint(10000, 99999)}", sim_id=f"SIM-{rng.randint(10000, 99999)}"))
        market = rng.random() < C.MARKET_SHARE
        traits[oid] = {
            "size": math.exp(rng.gauss(0, C.SIZE_SIGMA)),
            "bias": max(-0.2, min(0.2, rng.gauss(0, C.OUTLET_BIAS_SIGMA))),
            "market": market,
            "owner_id": f"NID-{rng.randint(100000, 999999)}",
        }
    doc = {
        "seed": seed, "start_date": start_date.isoformat(), "n_outlets": n_outlets, "days": days,
        "towns": [t.model_dump(mode="json") for t in towns],
        "super_agents": [s.model_dump(mode="json") for s in sas],
        "vans": [v.model_dump(mode="json") for v in vans],
        "outlets": [o.model_dump(mode="json") for o in outlets],
        "traits": traits,
    }
    doc["signature"] = world_signature(doc)
    return doc


def world_signature(doc: dict) -> str:
    core = {k: doc[k] for k in ("seed", "n_outlets", "towns", "super_agents", "vans")}
    core["outlets"] = [o["outlet_id"] + o["town_id"] for o in doc["outlets"]]
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]


class WorldModel:
    """In-memory view of the world document with numpy arrays for the engine."""

    def __init__(self, doc: dict):
        self.doc = doc
        self.seed: int = doc["seed"]
        self.start_date = date.fromisoformat(doc["start_date"])
        self.towns = [Town.model_validate(t) for t in doc["towns"]]
        self.super_agents = [SuperAgent.model_validate(s) for s in doc["super_agents"]]
        self.vans = [Van.model_validate(v) for v in doc["vans"]]
        self.outlets = [Outlet.model_validate(o) for o in doc["outlets"]]
        self.traits: dict = doc["traits"]
        self.n = len(self.outlets)
        self.idx = {o.outlet_id: i for i, o in enumerate(self.outlets)}
        self.town_by_id = {t.town_id: t for t in self.towns}
        self.sa_by_id = {s.super_agent_id: s for s in self.super_agents}
        self.sa_ids = [s.super_agent_id for s in self.super_agents]
        self.tier = np.array([C.TIERS.index(o.tier) for o in self.outlets])
        self.cap_e = np.array([o.efloat_capacity_usd for o in self.outlets], dtype=float)
        self.cap_c = np.array([o.cash_capacity_usd for o in self.outlets], dtype=float)
        self.open_e = np.array([o.opening_efloat_usd for o in self.outlets], dtype=float)
        self.open_c = np.array([o.opening_cash_usd for o in self.outlets], dtype=float)
        self.size = np.array([self.traits[o.outlet_id]["size"] for o in self.outlets])
        self.bias = np.array([self.traits[o.outlet_id]["bias"] for o in self.outlets])
        self.market = np.array([self.traits[o.outlet_id]["market"] for o in self.outlets])
        self.base_tx = np.array([C.TX_PER_DAY[o.tier] for o in self.outlets]) * self.size
        self.town_of = [o.town_id for o in self.outlets]
        self.sa_of = [o.super_agent_id for o in self.outlets]
        self.onboarded = [o.onboarded_on for o in self.outlets]
        # nearest outlets in the same town (demand shifts there when an outlet is suspended)
        self.neighbours: list[list[int]] = []
        for i, o in enumerate(self.outlets):
            same = [(haversine_km(o.lat, o.lon, p.lat, p.lon), j) for j, p in enumerate(self.outlets)
                    if j != i and p.town_id == o.town_id]
            self.neighbours.append([j for _, j in sorted(same)[:6]])
        self.km_sa = {(i, s.super_agent_id): haversine_km(o.lat, o.lon, s.lat, s.lon) * C.ROAD_FACTOR
                      for i, o in enumerate(self.outlets) for s in self.super_agents}

    def active_mask(self, d: date) -> np.ndarray:
        return np.array([ob <= d for ob in self.onboarded])

    def outlet(self, outlet_id: str) -> Outlet | None:
        i = self.idx.get(outlet_id)
        return None if i is None else self.outlets[i]

    def travel_ticks(self, lat1: float, lon1: float, lat2: float, lon2: float, speed: float) -> int:
        km = haversine_km(lat1, lon1, lat2, lon2) * C.ROAD_FACTOR
        return max(1, math.ceil(km / speed * 4))
