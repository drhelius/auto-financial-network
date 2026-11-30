"""Observation views (exact contract view models) and the deterministic remedy options."""

import numpy as np
from afn_shared.models import sim_time

from afn_core import config as C
from afn_core.forecast import project, ticks_to_floatout


def fraud_flag(sim, outlet: str) -> tuple[bool, list[str]]:
    reasons = []
    if outlet in sim.afn.watch:
        reasons.append("on watch")
    if outlet in sim.afn.hold:
        reasons.append("liquidity hold")
    for c in sim.cases.values():
        if outlet in c["outlets"] and c["status"] in ("open", "recommended"):
            reasons.append(f"in case {c['case_id']}")
    for a in sim.alerts:
        if a["outlet_id"] == outlet and a["score"] >= 0.5:
            reasons.append(f"{a['kind']} alert {a['score']:.2f}")
    return bool(reasons), reasons


def network(sim) -> dict:
    down, outages = sim.sa_down(), sim.outage_towns()
    lane = sim.afn
    return {
        "super_agents": [{"super_agent_id": s.super_agent_id, "reserve_usd": round(lane.sa[s.super_agent_id], 2),
                          "floor_usd": s.reserve_floor_usd, "available": s.super_agent_id not in down}
                         for s in sim.w.super_agents],
        "vans": [{"van_id": v["van_id"], "state": v["state"], "available_at_tick": max(sim.now(), v["avail"]),
                  "lat": p[1], "lon": p[2]} for v, p in zip(lane.vans, sim.van_positions(lane, sim.now()), strict=True)],
        "network_outages": outages,
        "budget_remaining_usd": round(C.DAILY_BUDGET_USD - lane.budget, 2),
    }


def options(sim, i: int, shortage: str) -> list[dict]:
    w, lane, t = sim.w, sim.afn, sim.now()
    o = w.outlets[i]
    held = o.outlet_id in lane.hold
    susp = o.outlet_id in lane.suspended
    out: list[dict] = []
    remaining = C.DAILY_BUDGET_USD - lane.budget
    if shortage == "efloat":
        need = max(50.0, round((C.AFN_REFILL_TARGET * w.cap_e[i] - lane.e[i]) / 10) * 10)
        down, outages = sim.sa_down(), sim.outage_towns()
        sas = sorted(w.super_agents, key=lambda s: (s.super_agent_id != o.super_agent_id, s.super_agent_id))
        for s in sas:
            sid = s.super_agent_id
            for amount in sorted({min(need, 500.0), min(need, 5000.0)}):
                note = []
                if sid in down:
                    note.append("super-agent unavailable")
                if o.town_id in outages:
                    note.append("network outage")
                if lane.sa[sid] - amount < s.reserve_floor_usd:
                    note.append("reserve floor")
                if held:
                    note.append("fraud hold")
                if susp:
                    note.append("outlet suspended")
                if remaining < C.TRANSFER_FEE_USD:
                    note.append("daily budget")
                feasible = not note
                if amount > 500:
                    note.append("needs approval (USD 500-5,000)")
                if sid != o.super_agent_id:
                    note.append("cross-region source")
                out.append({"option_id": f"T:{sid}:{int(amount)}", "kind": "transfer", "source": sid,
                            "amount_usd": float(amount), "eta_ticks": 0, "cost_usd": C.TRANSFER_FEE_USD,
                            "feasible": feasible, "note": ", ".join(note)})
    else:
        need = max(50.0, round((C.AFN_REFILL_TARGET * w.cap_c[i] - lane.c[i]) / 10) * 10)
        for v in lane.vans:
            eta, km, cost = sim.van_eta(lane, v, o.outlet_id, t)
            note = []
            if v["state"] != "idle":
                note.append(f"busy until {sim_time(min(63, v['avail']))}")
            if cost > remaining:
                note.append("daily budget")
            if held:
                note.append("fraud hold")
            if susp:
                note.append("outlet suspended")
            out.append({"option_id": f"V:{v['van_id']}", "kind": "van", "source": v["van_id"], "amount_usd": need,
                        "eta_ticks": int(eta), "cost_usd": round(cost, 2), "feasible": not note,
                        "note": ", ".join(note) or f"{km:.0f} km"})
    out.append({"option_id": "H", "kind": "hold", "source": None, "amount_usd": 0, "eta_ticks": 0, "cost_usd": 0,
                "feasible": True, "note": "no refill for the rest of the day; for fraud-flagged outlets (LIQ-3.1)"})
    return out


def risk_outlets(sim, fc, horizon: int = C.RISK_HORIZON_TICKS, limit: int = 12, extra: list[str] | None = None,
                 with_options: bool = True) -> list[dict]:
    w, lane = sim.w, sim.afn
    e_path, c_path, h = project(sim, fc, horizon)
    te = np.maximum(50.0, 0.05 * w.cap_e)
    tc = np.maximum(50.0, 0.05 * w.cap_c)
    ttf_e = ticks_to_floatout(e_path, lane.e, te)
    ttf_c = ticks_to_floatout(c_path, lane.c, tc)
    extra = set(extra or [])
    rows = []
    for i in np.nonzero(sim.active)[0]:
        oid = w.outlets[i].outlet_id
        if oid in lane.suspended:
            continue
        fe, fcash = ttf_e[i], ttf_c[i]
        if fe is None and fcash is None and oid not in extra:
            continue
        if fcash is not None and (fe is None or fcash < fe or (fcash == fe and lane.c[i] / w.cap_c[i] <
                                                               lane.e[i] / w.cap_e[i])):
            side, ttf, path = "cash", fcash, c_path[i]
        elif fe is not None:
            side, ttf, path = "efloat", fe, e_path[i]
        else:
            side = "cash" if lane.c[i] / w.cap_c[i] < lane.e[i] / w.cap_e[i] else "efloat"
            ttf, path = None, c_path[i] if side == "cash" else e_path[i]
        rows.append((ttf if ttf is not None else 999, i, side, ttf, path))
    rows.sort(key=lambda r: (r[0], r[1]))
    out = []
    for _, i, side, ttf, path in rows[:limit]:
        o = w.outlets[i]
        flag, _ = fraud_flag(sim, o.outlet_id)
        out.append({"outlet_id": o.outlet_id, "town_id": o.town_id, "tier": o.tier,
                    "efloat_usd": round(float(lane.e[i]), 2), "cash_usd": round(float(lane.c[i]), 2),
                    "efloat_capacity_usd": o.efloat_capacity_usd, "cash_capacity_usd": o.cash_capacity_usd,
                    "shortage": side, "ticks_to_floatout": ttf,
                    "forecast": [round(float(x), 1) for x in path[:h]], "fraud_flag": flag,
                    "options": options(sim, i, side) if with_options else []})
    return out


def alert_view(a: dict) -> dict:
    return {k: a[k] for k in ("alert_id", "tick", "outlet_id", "kind", "score", "text")}


def contact_view(c: dict, full: bool = False) -> dict:
    v = dict(c)
    if not full:
        v["messages"] = c["messages"][:1]
    return v


def observe(sim, fc, agent: str, view: str, params: dict) -> object:
    if agent == "liquidity" and view == "risk":
        return risk_outlets(sim, fc, int(params.get("horizon_ticks", C.RISK_HORIZON_TICKS)),
                            int(params.get("limit", 12)), sim.liquidity_requests)
    if agent == "liquidity" and view == "network":
        return network(sim)
    if agent == "fraud" and view == "alerts":
        in_case = {a for c in sim.cases.values() for a in c.get("alert_ids", [])}
        return [alert_view(a) for a in sim.alerts if a["alert_id"] not in in_case]
    if agent == "kyc" and view == "pending":
        return [a for a in sim.applications.values() if a["status"] in ("received", "checking")]
    if agent == "support" and view == "contacts":
        return [contact_view(c) for c in sim.contacts.values() if c["outcome"] == "open"]
    if agent == "reporting" and view == "due":
        drafted = {(r["kind"], r.get("case_id")) for r in sim.reports if r["status"] == "draft"}
        out = []
        for d in sim.reports_due:
            kind, _, case_id = d.partition(":")
            if (kind, case_id or None) not in drafted:
                out.append({"kind": kind, "case_id": case_id or None})
        return out
    raise KeyError(view)
