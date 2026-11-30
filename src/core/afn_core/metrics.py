"""Day aggregates, fairness (four-fifths rule), scorecard, costs and transactions per model call."""

import numpy as np

from afn_core import config as C

SUPPORT_RESOLVED = ("resolved", "ticket", "handoff_liquidity", "handoff_fraud", "denied")


def fairness_counts(sim) -> dict:
    """Per-day counts by region (town) and gender for the AFN lane; summed over a period later."""
    w, lane = sim.w, sim.afn
    out: dict = {"region": {}, "gender": {}}
    for i, o in enumerate(w.outlets):
        if not sim.active[i]:
            continue
        for dim, g in (("region", o.town_id), ("gender", o.owner_gender)):
            r = out[dim].setdefault(g, {"att": 0, "fo": 0, "apps": 0, "approved": 0, "outlets": 0, "suspended": 0})
            r["att"] += int(lane.att[i])
            r["fo"] += int(lane.fos[i])
            r["outlets"] += 1
            r["suspended"] += int(o.outlet_id in lane.suspended)
    hidden = {a["application_id"]: a for a in sim.plan["applications"]}
    for app in sim.applications.values():
        h = hidden.get(app["application_id"], {})
        for dim, g in (("region", app["town_id"]), ("gender", h.get("gender", "F"))):
            r = out[dim].setdefault(g, {"att": 0, "fo": 0, "apps": 0, "approved": 0, "outlets": 0, "suspended": 0})
            if app["status"] in ("approved", "escalated", "rejected"):
                r["apps"] += 1
                r["approved"] += int(app["status"] == "approved")
    return out


def fairness_rows(aggs: list[dict]) -> list[dict]:
    """Four-fifths ratio on favourable-outcome rates (no float-out, approval, not suspended); value is the raw rate."""
    tot: dict = {"region": {}, "gender": {}}
    for agg in aggs:
        for dim, groups in (agg.get("fairness") or {}).items():
            for g, r in groups.items():
                t = tot[dim].setdefault(g, {"att": 0, "fo": 0, "apps": 0, "approved": 0, "outlets": 0,
                                            "suspended": 0})
                for k in t:
                    if k == "outlets" or k == "suspended":
                        t[k] = max(t[k], r.get(k, 0))  # outlet counts are stock, not flow
                    else:
                        t[k] += r.get(k, 0)
    rows = []
    for dim in ("region", "gender"):
        groups = tot[dim]
        for metric in ("floatout_rate", "kyc_approval_rate", "suspension_rate"):
            vals = {}
            for g, r in sorted(groups.items()):
                if metric == "floatout_rate" and r["att"]:
                    vals[g] = (r["fo"] / r["att"], 1 - r["fo"] / r["att"])
                elif metric == "kyc_approval_rate" and r["apps"]:
                    vals[g] = (r["approved"] / r["apps"], r["approved"] / r["apps"])
                elif metric == "suspension_rate" and r["outlets"]:
                    vals[g] = (r["suspended"] / r["outlets"], 1 - r["suspended"] / r["outlets"])
            if not vals:
                continue
            best = max(v[1] for v in vals.values()) or 1.0
            for g, (value, fav) in vals.items():
                ratio = fav / best if best else 1.0
                rows.append({"dimension": dim, "group": g, "metric": metric, "value": round(value, 4),
                             "ratio_to_best": round(ratio, 4), "flagged": ratio < 0.8})
    return rows


def _delta(b, a):
    if b is None or a is None or b == 0:
        return None
    return round((a - b) / b * 100, 1)


def scorecard(summaries: list[dict], aggs: list[dict]) -> list[dict]:
    """Period scorecard over the given days (since go-live)."""
    def tot(lane: str, k: str) -> float:
        return sum((s.get("kpis") or {}).get(lane, {}).get(k, 0) or 0 for s in summaries)

    def rate(lane: str) -> float | None:
        att = tot(lane, "transactions") + tot(lane, "floatouts")
        return round(tot(lane, "floatouts") / att, 4) if att else None

    rows = []
    fb, fa = rate("baseline"), rate("afn")
    d = _delta(fb, fa)
    rows.append({"kpi": "Float-out rate", "target": "-50%", "baseline": fb, "afn": fa, "unit": "rate",
                 "delta_pct": d, "met": None if d is None else d <= -50, "provenance": "SIMULATED"})
    lb, la = round(tot("baseline", "fraud_loss_usd"), 2), round(tot("afn", "fraud_loss_usd"), 2)
    d = _delta(lb, la)
    rows.append({"kpi": "Fraud losses", "target": "-35%", "baseline": lb, "afn": la, "unit": "USD", "delta_pct": d,
                 "met": None if d is None else d <= -35, "provenance": "SIMULATED"})
    hours = [h for a in aggs for h in a.get("onboarding_hours", [])]
    med = round(float(np.median(hours)), 2) if hours else None
    rows.append({"kpi": "Onboarding time (median)", "target": "<= 48 h", "baseline": C.ONBOARDING_BASELINE_HOURS,
                 "afn": med, "unit": "hours", "delta_pct": _delta(C.ONBOARDING_BASELINE_HOURS, med),
                 "met": None if med is None else med <= 48, "provenance": "MEASURED"})
    cb, ca = tot("baseline", "contacts_to_contact_centre"), tot("afn", "contacts_to_contact_centre")
    d = _delta(cb, ca)
    rows.append({"kpi": "Contacts reaching the contact centre", "target": "-40%", "baseline": cb, "afn": ca,
                 "unit": "count", "delta_pct": d, "met": None if d is None else d <= -40, "provenance": "MEASURED"})
    fb2, fa2 = round(tot("baseline", "lost_fees_usd"), 2), round(tot("afn", "lost_fees_usd"), 2)
    rows.append({"kpi": "Lost fees", "target": "lower", "baseline": fb2, "afn": fa2, "unit": "USD",
                 "delta_pct": _delta(fb2, fa2), "met": None if not fb2 else fa2 < fb2, "provenance": "SIMULATED"})
    return rows


def costs(decisions: list[dict], kpis: dict | None, outcomes: dict) -> list[dict]:
    groups: dict[tuple, list] = {}
    for d in decisions:
        if d.get("brain") == "foundry" and not d.get("model") and not d.get("degraded"):
            continue  # no model call, e.g. a duplicate alert triaged into an open case
        groups.setdefault((d["agent"], d.get("model") or d.get("brain") or "rules"), []).append(d)
    labels = {"liquidity": "avoided float-outs", "fraud": "cases decided", "kyc": "onboarding decisions",
              "support": "resolved contacts", "reporting": "verified reports"}
    rows = []
    for (agent, model), ds in sorted(groups.items()):
        lat = sorted(x.get("latency_ms") or 0 for x in ds)
        cost = round(sum(x.get("cost_usd") or 0 for x in ds), 6)
        n_out = int(outcomes.get(agent, 0))
        rows.append({"agent": agent, "model": model, "calls": len(ds),
                     "tokens_in": int(sum(x.get("tokens_in") or 0 for x in ds)),
                     "tokens_out": int(sum(x.get("tokens_out") or 0 for x in ds)), "cost_usd": cost,
                     "outcomes": n_out, "outcome_label": labels.get(agent, "outcomes"),
                     "cost_per_outcome": round(cost / n_out, 6) if n_out else None,
                     "p50_ms": round(float(np.percentile(lat, 50)), 2) if lat else None,
                     "p95_ms": round(float(np.percentile(lat, 95)), 2) if lat else None})
    return rows


def outcomes(kpis: dict, cases: list[dict], apps: list[dict], contacts: list[dict], reports: list[dict]) -> dict:
    return {
        "liquidity": max(0, kpis["baseline"]["floatouts"] - kpis["afn"]["floatouts"]),
        "fraud": sum(1 for c in cases if c["status"] != "open"),
        "kyc": sum(1 for a in apps if a["status"] in ("approved", "escalated", "rejected")),
        "support": sum(1 for c in contacts if c["outcome"] in SUPPORT_RESOLVED),
        "reporting": sum(1 for r in reports if r["status"] == "draft"),
    }


def model_calls(decisions: list[dict]) -> int:
    return sum(1 for d in decisions if d.get("model"))


def tx_per_model_call(kpis: dict | None, decisions: list[dict]) -> float | None:
    n = model_calls(decisions)
    if not n or not kpis:
        return None
    return round(kpis["afn"]["transactions"] / n, 2)
