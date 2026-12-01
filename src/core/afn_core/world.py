"""The simulated network: towns, outlets, super-agents, vans and the calendar. All synthetic, from a fixed seed."""

import hashlib
import math
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

WORLD_SEED = 2026
TICK_MIN = 5
OPEN_H = 6
TICKS = (22 - OPEN_H) * 60 // TICK_MIN
HORIZON = 48

FIRST_DAY = date(2026, 9, 28)
DAYS = 61
SHADOW_FROM = 21
LIVE_FROM = 31


def day_date(n: int) -> date:
    return FIRST_DAY + timedelta(days=n - 1)


def day_number(d: date) -> int:
    return (d - FIRST_DAY).days + 1


def phase(n: int) -> str:
    return "off" if n < SHADOW_FROM else ("shadow" if n < LIVE_FROM else "live")


def is_payday(d: date) -> bool:
    nxt = d + timedelta(days=7)
    return d.weekday() == 4 and nxt.month != d.month


def clock(tick: int) -> str:
    m = OPEN_H * 60 + tick * TICK_MIN
    return f"{m // 60:02d}:{m % 60:02d}"


def tick_of(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    return max(0, min(TICKS - 1, ((h - OPEN_H) * 60 + m) // TICK_MIN))


def rng(*parts) -> random.Random:
    key = "|".join(str(p) for p in parts).encode()
    return random.Random(int.from_bytes(hashlib.sha256(key).digest()[:8], "big"))


@dataclass
class Town:
    id: str
    name: str
    lon: float
    lat: float
    rural: bool
    outlets: int
    sa: str
    sheng: float


@dataclass
class SuperAgent:
    id: str
    name: str
    town: str
    efloat: float


@dataclass
class Van:
    id: str
    base: str


@dataclass
class Outlet:
    id: str
    name: str
    owner: str
    gender: str
    town: str
    lon: float
    lat: float
    type: str
    capital: float
    daily_tx: float
    deposit_share: float
    market_day: int
    language: str
    age_days: int
    device: str
    commission_month: float
    ring_candidate: bool = False
    busy_payer: bool = False


@dataclass
class World:
    towns: dict[str, Town]
    outlets: list[Outlet]
    supers: dict[str, SuperAgent]
    vans: dict[str, Van]
    idx: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.idx = {o.id: i for i, o in enumerate(self.outlets)}

    def outlet(self, oid: str) -> Outlet:
        return self.outlets[self.idx[oid]]


TOWNS = [
    Town("NBO", "Nairobi", 36.82, -1.29, False, 40, "SA-NBO", 0.45),
    Town("MBA", "Mombasa", 39.67, -4.04, False, 18, "SA-MBA", 0.15),
    Town("KSM", "Kisumu", 34.76, -0.09, False, 14, "SA-KSM", 0.2),
    Town("NKR", "Nakuru", 36.07, -0.30, False, 14, "SA-NBO", 0.2),
    Town("ELD", "Eldoret", 35.27, 0.51, False, 10, "SA-KSM", 0.15),
    Town("MCH", "Machakos", 37.26, -1.52, True, 10, "SA-NBO", 0.1),
    Town("KTU", "Kitui", 38.01, -1.37, True, 7, "SA-NBO", 0.05),
    Town("GRS", "Garissa", 39.65, -0.45, True, 7, "SA-NBO", 0.05),
]

TYPES = [("kiosk", 1800, 230), ("market stall", 1500, 210), ("pharmacy", 2600, 260), ("supermarket", 4200, 420),
         ("petrol station", 3600, 360), ("hardware", 2200, 220)]
FIRST_F = ["Wanjiru", "Akinyi", "Halima", "Njeri", "Atieno", "Mwende", "Zawadi", "Amina", "Wairimu", "Nekesa",
           "Fatuma", "Chebet", "Nafula", "Kerubo", "Mumbua"]
FIRST_M = ["Kamau", "Otieno", "Mohamed", "Kipchoge", "Mutua", "Omondi", "Wekesa", "Hassan", "Njoroge", "Barasa",
           "Kiprono", "Musyoka", "Ochieng", "Abdi", "Kariuki"]
LAST = ["Mwangi", "Odhiambo", "Ali", "Koech", "Kilonzo", "Onyango", "Wafula", "Juma", "Githinji", "Simiyu",
        "Rotich", "Mutiso", "Owino", "Hussein", "Maina"]
BIZ = ["Traders", "Agency", "Kiosk", "Mart", "Enterprises", "Shop", "Stores", "General Supplies"]
BIZ_NAME = ["Amani", "Baraka", "Neema", "Upendo", "Jamii", "Tumaini", "Faraja", "Riziki", "Imani", "Bidii",
            "Pamoja", "Fanaka", "Uhuru", "Zuri", "Haraka"]


def build_world() -> World:
    r = rng(WORLD_SEED, "world")
    outlets: list[Outlet] = []
    n = 0
    for t in TOWNS:
        for _ in range(t.outlets):
            n += 1
            typ, cap, tx = r.choice(TYPES) if t.id != "NBO" or r.random() > 0.3 else TYPES[0]
            gender = "F" if r.random() < 0.5 else "M"
            first = r.choice(FIRST_F if gender == "F" else FIRST_M)
            last = r.choice(LAST)
            name = f"{r.choice(BIZ_NAME)} {r.choice(BIZ)}" if r.random() < 0.6 else f"{first} {r.choice(BIZ)}"
            size = 0.8 if t.rural else 1.0
            spread = 0.05 if t.id == "NBO" else 0.035
            lang = "sheng" if r.random() < t.sheng else ("sw" if r.random() < 0.55 else "en")
            outlets.append(Outlet(
                id=f"OUT-{n:03d}", name=name, owner=f"{first} {last}", gender=gender, town=t.id,
                lon=t.lon + r.gauss(0, spread), lat=t.lat + r.gauss(0, spread), type=typ,
                capital=round(cap * 0.55 * size * r.uniform(0.85, 1.2), -1), daily_tx=tx * size * r.uniform(0.8, 1.25),
                deposit_share=r.uniform(0.45, 0.55), market_day=r.randrange(5) if typ == "market stall" else -1,
                language=lang, age_days=r.randint(220, 2400), device=r.choice(["ok"] * 8 + ["low battery", "offline"]),
                commission_month=round(r.uniform(60, 240), 2)))
    nbo = [o for o in outlets if o.town == "NBO"]
    r.shuffle(nbo)
    rings = nbo[:18] + [o for o in outlets if o.town == "NKR"][:6] + [o for o in outlets if o.town == "MCH"][:6]
    for o in rings:
        o.ring_candidate = True
        o.age_days = r.randint(9, 40)
        o.type = "kiosk"
        o.daily_tx *= 0.6
    for o in nbo[18:22]:
        o.busy_payer = True
        o.type = r.choice(["supermarket", "petrol station"])
        o.capital = round(o.capital * 1.6, -1)
        o.daily_tx *= 1.7
    supers = {"SA-NBO": SuperAgent("SA-NBO", "Nairobi super-agent", "NBO", 60000),
              "SA-MBA": SuperAgent("SA-MBA", "Mombasa super-agent", "MBA", 22000),
              "SA-KSM": SuperAgent("SA-KSM", "Kisumu super-agent", "KSM", 24000)}
    bases = ["NBO", "NBO", "NBO", "MBA", "MBA", "KSM", "KSM", "NKR"]
    vans = {f"VAN-{k + 1}": Van(f"VAN-{k + 1}", b) for k, b in enumerate(bases)}
    return World({t.id: t for t in TOWNS}, outlets, supers, vans)


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def travel_ticks(w: World, van_town: str, outlet: Outlet) -> int:
    if van_town == outlet.town:
        return 5
    t = w.towns[van_town]
    road = km((t.lon, t.lat), (outlet.lon, outlet.lat)) * 1.35
    return max(5, round(road / 55 * 60 / TICK_MIN) + 3)


HOURS_DEP = [0.6, 1.0, 1.2, 1.1, 0.9, 0.8, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.3, 1.1, 0.8, 0.5]
HOURS_WDR = [0.5, 0.8, 1.0, 1.1, 1.1, 1.2, 1.2, 1.1, 1.1, 1.1, 1.2, 1.3, 1.3, 1.1, 0.8, 0.5]


def rates(o: Outlet, d: date, tick: int) -> tuple[float, float]:
    """Expected deposits and withdrawals per tick for an outlet: the demand model the forecast also uses."""
    h = tick * TICK_MIN // 60
    per_tick = o.daily_tx / TICKS * 1.0
    dep = per_tick * o.deposit_share * HOURS_DEP[h] / 0.98
    wdr = per_tick * (1 - o.deposit_share) * HOURS_WDR[h] / 1.06
    wd = d.weekday()
    if wd == 0:
        dep *= 1.25 if h < 6 else 1.0
    if wd == 5:
        dep, wdr = dep * 1.1, wdr * 1.1
    if wd == 6:
        dep, wdr = dep * 0.7, wdr * 0.7
    if o.market_day == wd:
        dep, wdr = dep * 1.5, wdr * 1.3
    if is_payday(d):
        wdr *= 1.7 if h >= 5 else 1.2
        dep *= 1.1
    elif d.day >= 25 or d.day <= 2:
        wdr *= 1.25
    return dep, wdr
