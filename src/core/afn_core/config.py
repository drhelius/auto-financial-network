"""Simulation constants. Everything here is synthetic; parameters marked ASSUMED are illustrative, not measured.

Only the baseline lane is calibrated (peak float-out rate about 8%, from the brief). AFN-lane parameters are policy
settings (refill target, guardrail limits), not fitted to make the AFN lane look better on a given day.
"""

from afn_shared.models import SuperAgent, Town

TOWNS: list[Town] = [
    Town(town_id="NBO", name="Nairobi", lat=-1.286, lon=36.817, tier="urban", weight=0.30),
    Town(town_id="MBA", name="Mombasa", lat=-4.043, lon=39.668, tier="urban", weight=0.15),
    Town(town_id="KSM", name="Kisumu", lat=-0.092, lon=34.768, tier="urban", weight=0.12),
    Town(town_id="NAK", name="Nakuru", lat=-0.303, lon=36.080, tier="urban", weight=0.10),
    Town(town_id="ELD", name="Eldoret", lat=0.514, lon=35.270, tier="periurban", weight=0.10),
    Town(town_id="MKS", name="Machakos", lat=-1.517, lon=37.263, tier="periurban", weight=0.08),
    Town(town_id="GAR", name="Garissa", lat=-0.453, lon=39.646, tier="rural", weight=0.07),
    Town(town_id="KTU", name="Kitui", lat=-1.367, lon=38.011, tier="rural", weight=0.08),
]
SUPER_AGENTS: list[SuperAgent] = [
    SuperAgent(super_agent_id="SA-NBO", name="Nairobi Central", town_id="NBO", lat=-1.29, lon=36.82,
               efloat_reserve_usd=60000, reserve_floor_usd=15000),
    SuperAgent(super_agent_id="SA-MBA", name="Coast Hub", town_id="MBA", lat=-4.04, lon=39.66,
               efloat_reserve_usd=35000, reserve_floor_usd=9000),
    SuperAgent(super_agent_id="SA-KSM", name="Lake Region", town_id="KSM", lat=-0.09, lon=34.77,
               efloat_reserve_usd=35000, reserve_floor_usd=9000),
]
SA_FOR = {"NBO": "SA-NBO", "NAK": "SA-NBO", "MKS": "SA-NBO", "KTU": "SA-NBO", "MBA": "SA-MBA", "GAR": "SA-MBA",
          "KSM": "SA-KSM", "ELD": "SA-KSM"}
VAN_HOMES = ["SA-NBO", "SA-NBO", "SA-MBA", "SA-KSM"]
VAN_SPEED_KMH = 45.0
ROAD_FACTOR = 1.3  # road distance / great-circle distance (ASSUMED)

TIERS = ("urban", "periurban", "rural")
CAP_RANGE = {"urban": (1600, 2500), "periurban": (1000, 1600), "rural": (400, 900)}  # USD per side
OPENING_FRACTION = (0.42, 0.58)  # opening e-float and cash as a share of capacity
NAMES = ["Baraka", "Neema", "Juma", "Amani", "Wanjiru", "Otieno", "Achieng", "Kamau", "Mwangi", "Zawadi", "Imani",
         "Faraji", "Halima", "Kibet", "Njeri", "Omondi", "Chebet", "Mutua", "Akinyi", "Wekesa", "Nyambura", "Kiprop"]
SHOP_WORDS = ["Shop", "Agency", "Mart", "Stores", "Traders", "Kiosk"]

# ---------------------------------------------------------------- Demand (baseline calibration knobs)
TX_PER_DAY = {"urban": 230.0, "periurban": 170.0, "rural": 120.0}  # attempted transactions per outlet per day
SIZE_SIGMA = 0.35  # log-normal spread of outlet size
HOUR_WEIGHTS = [0.03, 0.05, 0.06, 0.07, 0.09, 0.10, 0.09, 0.08, 0.07, 0.06, 0.07, 0.08, 0.06, 0.04, 0.03, 0.02]
CASHOUT_SHARE = [0.40, 0.42, 0.45, 0.55, 0.64, 0.65, 0.64, 0.62, 0.55, 0.52, 0.50, 0.42, 0.40, 0.38, 0.38, 0.38]
OUTLET_BIAS_SIGMA = 0.09
MARKET_SHARE = 0.2  # outlets with a strong midday cash-out pattern
MARKET_BIAS = 0.10
WEEKDAY_VOLUME = [1.0, 0.95, 0.95, 1.0, 1.15, 0.9, 0.75]
FRIDAY_SHIFT = 0.03
PAYDAY_VOLUME = 1.3
PAYDAY_SHIFT = 0.07  # extra cash-out share 09:00-17:00 on payday
AMOUNT_MEDIAN = 16.0
AMOUNT_SIGMA = 0.6
AMOUNT_MIN, AMOUNT_MAX = 5.0, 60.0
FEE_RATE = 0.015  # ASSUMED customer fee share of value
COMMISSION_RATE = 0.006  # ASSUMED outlet commission share of value

# ---------------------------------------------------------------- Baseline operations (ASSUMED)
HELP_THRESHOLD = 0.10  # outlets call for help below 10% of capacity
TOPUP_DELAY_TICKS = 4  # e-float top-up after 1 h
VAN_CALL_DELAY_TICKS = 8  # call-centre delay before a van is dispatched (2 h), then FCFS
REFILL_TARGET = 0.6  # baseline refills to 60% of capacity
REVIEW_WEEKDAY = 0  # weekly manual fraud review on Mondays
REVIEW_TICK = 16  # 10:00
ONBOARDING_BASELINE_HOURS = 14 * 24.0
HUMAN_SLA_HOURS = 24.0  # ASSUMED human SLA for escalated applications

# ---------------------------------------------------------------- Interventions and limits
TRANSFER_FEE_USD = 0.5
VAN_FIXED_USD = 8.0
VAN_PER_KM_USD = 0.6
VAN_SERVICE_TICKS = 1
DAILY_BUDGET_USD = 1500.0  # AFN lane intervention budget per day
AFN_REFILL_TARGET = 1.0
RISK_HORIZON_TICKS = 16
LOW_STATE = 0.15  # frame state "low" below 15% of capacity
OPENING_GUARD_HOURS = 2  # overnight plan: both sides cover the first two hours of expected demand

# ---------------------------------------------------------------- Fraud
STRUCTURING_LOW, STRUCTURING_HIGH = 900.0, 995.0  # just under a USD 1,000 reporting threshold
SUSPEND_CONFIDENCE = 0.8  # simulated officer threshold
SUSPEND_MIN_EVIDENCE = 2
OFFICER_SHIFT_END_TICK = 60  # 21:00: on opened days, later requests wait for a human (history days: no shift end)
WATCH_CASHOUT_LIMIT_USD = 500.0  # FRD-3.1: single cash-out limit at a watched outlet (lapses at day end)
FRAUD_RETRY_TICKS, FRAUD_RETRIES = 2, 8  # a fraud cash-out that finds an empty till comes back 30 min later
SUSPENSION_REVIEW_DAYS = 7  # FRD-4.2: a suspended outlet reopens after the compliance review

# ---------------------------------------------------------------- Rollout defaults
# Bump when the simulation changes: on start, stored synthetic data with another version is regenerated.
DATA_VERSION = "2026-12-01.2"
DEFAULT_SEED = 42
DEFAULT_DAYS = 60
# Fixed simulated calendar: day 1 is a Monday, so day 61 (the featured day) is payday Friday 2026-11-27.
DEFAULT_START_DATE = "2026-09-28"
DEFAULT_OUTLETS = 120
SHADOW_FROM_DAY = 21
LIVE_FROM_DAY = 31
PEAK_TICKS = range(16, 32)  # 10:00-14:00
REPORT_TICK = 44  # 17:00
