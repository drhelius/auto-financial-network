"""Record a closed featured day as the reference day shipped in runs/reference/day.json.gz.

Reads the afn-reference-v1 export from a running core (default: the local dev stack started by scripts/dev.sh) and
writes it gzipped. Core imports it on first start when a fresh deployment has no featured day, so graders see a
model-driven day without spending tokens. The world signature (seed, outlet count) must match the deployment.

    python scripts/record_reference.py              # latest featured day
    python scripts/record_reference.py 2026-11-27   # a given day
"""
import argparse
import gzip
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


DONE = ("closed", "awaiting_approval")  # awaiting_approval: closed with a suspension left for a human


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("day", nargs="?", help="ISO date of a closed featured day (default: latest featured day)")
    ap.add_argument("--core", default=os.environ.get("AFN_CORE_URL", "http://localhost:8101"))
    ap.add_argument("--out", type=Path, default=ROOT / "runs/reference/day.json.gz")
    args = ap.parse_args()

    headers = {"X-AFN-Key": os.environ.get("AFN_KEY_WEB", "web-dev-key"), "X-AFN-User": "record-reference",
               "X-AFN-Role": "operator"}
    with httpx.Client(base_url=args.core, headers=headers, timeout=120) as http:
        day = args.day
        if day is None:
            days = http.get("/days").raise_for_status().json()
            featured = [d for d in days if d["kind"] == "featured" and d["status"] in DONE]
            if not featured:
                print("no closed featured day to record", file=sys.stderr)
                return 1
            day = featured[-1]["date"]
        doc = http.get(f"/admin/export/{day}").raise_for_status().json()

    b = doc["bundle"]
    if b["day"]["kind"] != "featured" or b["day"]["status"] not in DONE:
        print(f"{day} is {b['day']['kind']}/{b['day']['status']}; record a closed featured day", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), mtime=0))
    k = b["day"]["kpis"]
    print(f"recorded {day} -> {args.out.relative_to(ROOT)} ({args.out.stat().st_size / 1e6:.1f} MB): "
          f"{len(b['decisions'])} decisions, {len(b['events'])} events, cost USD {b['day']['cost_usd']:.2f}, "
          f"float-out {k['baseline']['floatout_rate']:.2%} -> {k['afn']['floatout_rate']:.2%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
