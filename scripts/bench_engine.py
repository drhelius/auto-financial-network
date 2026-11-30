"""Engine throughput: seconds per simulated day (rules brain, instant pacing) for several network sizes.

Usage: python scripts/bench_engine.py [outlets ...]   (default: 120 1000 10000; 3 live days each)
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src/shared"), str(ROOT / "src/core")]
os.environ["AFN_STORE"] = "sqlite"
os.environ.setdefault("AFN_RUNS_DIR", tempfile.mkdtemp())

from afn_core.service import Service  # noqa: E402
from afn_core.store import open_store  # noqa: E402

DAYS = 3
sizes = [int(x) for x in sys.argv[1:]] or [120, 1000, 10000]
print(f"{'outlets':>8} {'days':>5} {'s/day':>8} {'ticks/s':>8}")
for n in sizes:
    os.environ["AFN_SQLITE_PATH"] = str(Path(tempfile.mkdtemp()) / "bench.sqlite")
    svc = Service(open_store(), ROOT / "knowledge", Path(os.environ["AFN_RUNS_DIR"]))
    svc.startup(auto_seed=False, background=False)
    t0 = time.perf_counter()
    svc.backfill({"days": DAYS, "outlets": n, "shadow_from_day": 1, "live_from_day": 1}, background=False)
    dt = time.perf_counter() - t0
    assert svc.seeding.get("state") == "done", svc.seeding
    print(f"{n:>8} {DAYS:>5} {dt / DAYS:>8.2f} {64 * DAYS / dt:>8.1f}")
