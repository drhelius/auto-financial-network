"""Backfill 60 days in-process and print baseline vs AFN averages for the live window."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src/shared"), str(ROOT / "src/core")]
os.environ["AFN_STORE"] = "sqlite"
os.environ["AFN_SQLITE_PATH"] = str(Path(tempfile.mkdtemp()) / "bench.sqlite")
os.environ.setdefault("AFN_RUNS_DIR", tempfile.mkdtemp())

from afn_core.service import Service  # noqa: E402
from afn_core.store import open_store  # noqa: E402

store = open_store()
svc = Service(store, ROOT / "knowledge", Path(os.environ["AFN_RUNS_DIR"]))
svc.startup(auto_seed=False, background=False)
svc.backfill({}, background=False)
print("seeding", svc.seeding)
days = svc.store.days_list()
keys = ["floatout_rate", "floatout_rate_peak", "lost_fees_usd", "fraud_loss_usd", "interventions",
        "intervention_cost_usd", "contacts_to_contact_centre", "onboarding_median_hours"]
for label, sel in (("live (31-60)", [d for d in days if d["rollout"] == "live"]),
                   ("shadow (21-30)", [d for d in days if d["rollout"] == "shadow"])):
    print(f"== {label}: {len(sel)} days")
    for k in keys:
        b = [d["kpis"]["baseline"][k] for d in sel if d["kpis"]["baseline"][k] is not None]
        a = [d["kpis"]["afn"][k] for d in sel if d["kpis"]["afn"][k] is not None]
        mb = sum(b) / len(b) if b else float("nan")
        ma = sum(a) / len(a) if a else float("nan")
        print(f"  {k:28s} baseline {mb:10.4f}   afn {ma:10.4f}")

for name, lane in (svc.carry.get("lanes") or {}).items():
    print(f"carry {name}: suspended {len(lane.get('suspended', []))}, watch {len(lane.get('watch', []))}")

if "--featured" in sys.argv:
    out = svc.open_day({"kind": "featured", "preset": "payday", "brain": "rules", "pacing": "instant"})
    print("== featured payday (rules brain)")
    for k in keys:
        print(f"  {k:28s} baseline {out['kpis']['baseline'][k]!s:>10}   afn {out['kpis']['afn'][k]!s:>10}")
    print("  tick  float-outs base/afn  fraud loss base/afn")
    for f in (svc.store.part_get(out["date"], "frames") or [])[::6]:
        b, a = f["kpis_cum"]["baseline"], f["kpis_cum"]["afn"]
        print(f"  {f['sim_time']}  {b['floatouts']:6d} {a['floatouts']:6d}   {b['fraud_loss_usd']:9.0f} "
              f"{a['fraud_loss_usd']:9.0f}")

if "--detail" in sys.argv:
    import collections

    live = [d for d in days if d["rollout"] == "live"]
    side, town, tools, rules = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    for d in live:
        for e in svc.store.events_get(d["date"]):
            if e["type"] == "floatout":
                side[e["data"]["shortage"]] += 1
                town[e["data"]["town_id"]] += 1
        for dec in svc.store.decisions_get(d["date"]):
            if dec["agent"] == "liquidity":
                for tc in dec["tool_calls"]:
                    tools[(tc["tool"], tc["verdict"])] += 1
                    if tc.get("rule_id"):
                        rules[tc["rule_id"]] += 1
    print("AFN float-out episodes by side", dict(side))
    print("by town", dict(town))
    print("liquidity tool calls", dict(tools))
    print("denials", dict(rules))
