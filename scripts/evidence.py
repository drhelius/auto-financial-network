"""Run the 61-day evidence on a running core (local or deployed) and print the results.

  python scripts/evidence.py                    # core at http://localhost:8001, models if the agents app has them
  python scripts/evidence.py --no-rules-lane    # skip the rules-only lane

core writes evidence/evidence.json (every day, every lane) and evidence/featured.json.gz (the payday, for replay).
"""

import argparse
import json
import os
import time

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--core", default=os.environ.get("AFN_CORE_URL", "http://localhost:8001"))
ap.add_argument("--first", type=int, default=1)
ap.add_argument("--last", type=int, default=61)
ap.add_argument("--no-rules-lane", action="store_true")
args = ap.parse_args()
h = {"X-AFN-Key": os.environ.get("AFN_KEY_WEB", "dev-web"), "X-AFN-User": "evidence", "X-AFN-Role": "operator"}
c = httpx.Client(base_url=args.core, headers=h, timeout=60)
run = c.post("/run/evidence", json={"first": args.first, "last": args.last,
                                    "rules_lane": not args.no_rules_lane}).json()
print("started", run["id"], flush=True)
while True:
    time.sleep(20)
    st = c.get("/state").json()
    r = st.get("run") or {}
    print(r.get("day"), r.get("tick"), r.get("status"), flush=True)
    if r.get("status") in ("finished", "failed", "stopped"):
        break
ev = c.get("/evidence").json()
print(json.dumps(ev.get("kpis"), indent=1))
