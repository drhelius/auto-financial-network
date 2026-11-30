"""Core service: calendar, day lifecycle, approvals, control, admin, bundles. Thread-safe through one lock."""

import gzip
import json
import logging
import math
import threading
import time
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
from afn_shared.models import (
    BRIEF_LEVEL,
    TICKS_PER_DAY,
    Control,
    DayBundle,
    DaySummary,
    Injection,
    sim_time,
)
from afn_shared.tools import RULES

from afn_core import config as C
from afn_core import metrics as M
from afn_core.audit import AuditLog
from afn_core.engine import DaySim
from afn_core.forecast import Forecast, opening_split
from afn_core.gateway import Gateway, NotFound
from afn_core.knowledge import Knowledge
from afn_core.plan import history_incidents, new_plan, preset_spec
from afn_core.policy import RulesPolicy
from afn_core.views import observe, risk_outlets
from afn_core.world import WorldModel, generate_world

log = logging.getLogger("afn.core")


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _strip(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


class Service:
    def __init__(self, store, knowledge_dir: str | Path, runs_dir: str | Path | None = None, tracer=None):
        self.store = store
        self.knowledge = Knowledge(knowledge_dir)
        self.runs_dir = Path(runs_dir) if runs_dir else None
        self.tracer = tracer
        self.lock = threading.RLock()
        self.gateway = Gateway(self)
        self.policy = RulesPolicy(self)
        self.audit: AuditLog | None = None
        self.world: WorldModel | None = None
        self.forecast: Forecast | None = None
        self.carry: dict = {}
        self.control: dict = Control().model_dump()
        self.sim: DaySim | None = None
        self.last: DaySim | None = None  # latest closed day (reads, late contacts)
        self.dec_buffer: list[dict] = []
        self.flushed = 0
        self.seeding: dict = {"state": "idle"}
        self._thread: threading.Thread | None = None
        self.ready = False

    # ------------------------------------------------------------ startup
    def startup(self, auto_seed: bool = True, background: bool = True) -> None:
        self.store.ensure_schema()
        with self.lock:
            self.audit = AuditLog(self.store)
            self._load()
            self.ready = True
        if auto_seed and not self.store.days_list():
            self.backfill({}, background=background, auto=True)
        elif auto_seed and self.store.kv_get("data_version") != C.DATA_VERSION:
            log.warning("stored synthetic data is from another version; regenerating")
            self.backfill({}, background=background, auto=True)

    def _load(self) -> None:
        doc = self.store.kv_get("world")
        self.world = WorldModel(doc) if doc else None
        self.carry = self.store.kv_get("carry") or {}
        ctrl = self.store.kv_get("control")
        self.control = Control.model_validate(ctrl).model_dump() if ctrl else Control().model_dump()
        self.forecast = Forecast(self.world.n, self.world.tier, self.store.kv_get("forecast")) if self.world else None
        self.sim, self.last = None, None
        days = self.store.days_list()
        if days and days[-1]["status"] == "open":
            state = self.store.part_get(str(days[-1]["date"]), "state")
            if state and self.world:
                self.sim = DaySim.from_state(self.world, state)
                self.carry = self.sim.carry
                self.flushed = len(self.sim.events)
                self.sim.seq = max(self.sim.seq, self.store.events_max_seq(self.sim.plan["date"]))
            else:
                days[-1]["status"] = "interrupted"
                self.store.day_put(days[-1])

    def ts(self) -> str:
        return datetime.now(UTC).isoformat(timespec="milliseconds")

    def carry_value(self, key: str, default):
        return self.carry.get(key, default)

    # ------------------------------------------------------------ helpers
    def sim_for(self, date_s: str) -> DaySim | None:
        if self.sim is not None and self.sim.plan["date"] == date_s:
            return self.sim
        if self.last is None and self.world is not None:
            days = self.store.days_list()
            if days and str(days[-1]["date"]) == date_s:
                state = self.store.part_get(date_s, "state")
                if state:
                    self.last = DaySim.from_state(self.world, state)
                    self.last.closed = True
        if self.last is not None and self.last.plan["date"] == date_s:
            return self.last
        return None

    def find_contact(self, ref: str | None) -> dict | None:
        if not ref:
            return None
        for s in (self.sim, self.last):
            if s is not None and ref in s.contacts:
                return s.contacts[ref]
        return None

    def require_world(self) -> WorldModel:
        if self.world is None:
            raise ServiceError(409, "NO_WORLD", "No world yet: run a backfill first.")
        return self.world

    def require_open(self, date_s: str) -> DaySim:
        if self.sim is None or self.sim.plan["date"] != date_s:
            raise ServiceError(409, "DAY_NOT_OPEN", RULES["DAY_NOT_OPEN"])
        return self.sim

    def add_decision(self, sim: DaySim, rec: dict) -> None:
        self.dec_buffer.append(rec)

    def _flush(self, sim: DaySim | None = None) -> None:
        """Persist buffered events, decisions, approvals and audit entries (one batch per request)."""
        sim = sim or self.sim
        if sim is not None:
            new = sim.events[self.flushed:]
            if new:
                self.store.events_add(new)
                self.flushed = len(sim.events)
            dirty = [_strip(a) for a in sim.approvals.values() if a.get("_dirty")]
            for a in sim.approvals.values():
                a.pop("_dirty", None)
            self.store.approvals_put(dirty)
        if self.dec_buffer:
            self.store.decisions_add(self.dec_buffer)
            self.dec_buffer = []
        self.audit.flush()

    def _span(self, name: str):
        return self.tracer.start_as_current_span(name) if self.tracer else nullcontext()

    # ------------------------------------------------------------ backfill / reset
    def backfill(self, req: dict, background: bool = True, auto: bool = False, actor: str = "system") -> dict:
        with self.lock:
            if self.seeding.get("state") == "running":
                raise ServiceError(409, "BACKFILL_RUNNING", "A backfill is already running.")
            days = int(req.get("days") or C.DEFAULT_DAYS)
            seed = int(req.get("seed") if req.get("seed") is not None else C.DEFAULT_SEED)
            n_out = int(req.get("outlets") or C.DEFAULT_OUTLETS)
            sd = req.get("start_date")
            start = date.fromisoformat(str(sd or C.DEFAULT_START_DATE))
            shadow_from = int(req.get("shadow_from_day") or C.SHADOW_FROM_DAY)
            live_from = int(req.get("live_from_day") or C.LIVE_FROM_DAY)
            self.seeding = {"state": "running", "done_days": 0, "total_days": days, "seconds": 0.0, "error": None,
                            "seed": seed, "outlets": n_out, "imported_reference": False}
        params = (days, seed, n_out, start, shadow_from, live_from, auto, actor)
        if background:
            self._thread = threading.Thread(target=self._backfill_run, args=params, daemon=True, name="afn-backfill")
            self._thread.start()
        else:
            self._backfill_run(*params)
        return {"started": True}

    def _backfill_run(self, days, seed, n_out, start, shadow_from, live_from, auto, actor) -> None:
        t0 = time.perf_counter()
        try:
            with self.lock:
                self._reset_all()
                self.world = WorldModel(generate_world(seed, n_out, start, days))
                self.forecast = Forecast(self.world.n, self.world.tier)
                self.carry = {"day_index": 0, "last_date": None, "counters": {}, "rings": [], "lanes": {},
                              "incidents": history_incidents(seed, days), "commission_mtd": {},
                              "shadow_from_day": shadow_from, "live_from_day": live_from}
                self.store.kv_put("world", self.world.doc)
                self.store.kv_put("control", self.control)
                self.store.kv_put("data_version", C.DATA_VERSION)
                self.audit.append(start.isoformat(), 0, actor, "system" if actor == "system" else "human",
                                  "admin:backfill", "executed", None,
                                  {"days": days, "seed": seed, "outlets": n_out, "start_date": start.isoformat(),
                                   "shadow_from_day": shadow_from, "live_from_day": live_from}, ts=self.ts())
            for k in range(1, days + 1):
                with self.lock:
                    rollout = "off" if k < shadow_from else "shadow" if k < live_from else "live"
                    self._run_history_day(start + timedelta(days=k - 1), k, rollout, seed)
                    self.seeding.update(done_days=k, seconds=round(time.perf_counter() - t0, 2))
            with self.lock:
                imported = self._import_reference(quiet=True)
                self.seeding.update(state="done", seconds=round(time.perf_counter() - t0, 2),
                                    imported_reference=bool(imported))
        except Exception as e:  # surfaced in LiveStatus.seeding
            log.exception("backfill failed")
            self.sim = None
            self.seeding.update(state="error", error=f"{type(e).__name__}: {e}"[:300])

    def _reset_all(self) -> None:
        self.store.reset()
        self.audit.reload()
        self.world, self.forecast, self.carry, self.sim, self.last = None, None, {}, None, None
        self.dec_buffer, self.flushed = [], 0
        self.control = Control().model_dump()

    def reset(self, actor: str) -> dict:
        with self.lock:
            if self.seeding.get("state") == "running":
                raise ServiceError(409, "BACKFILL_RUNNING", "A backfill is running.")
            self._reset_all()
            self.seeding = {"state": "idle"}
            self.audit.append(date.today().isoformat(), 0, actor, "human", "admin:reset", "executed", None, {},
                              ts=self.ts())
            self.audit.flush()
            return {"ok": True}

    def _run_history_day(self, d: date, k: int, rollout: str, seed: int) -> None:
        plan = new_plan(self.world, d, k, seed, "normal")
        injections = [Injection.model_validate(x) for x in self.carry.get("incidents", {}).get(str(k), [])]
        meta = {"date": d.isoformat(), "day_index": k, "kind": "history", "brain": "rules", "pacing": "instant",
                "preset": "normal", "approval_mode": "simulated", "officer_delay_min": 15,
                "scenario": "normal" if not injections else "+".join(sorted({i.type for i in injections}))}
        sim = DaySim(self.world, plan, self.carry, rollout, meta)
        sim.start(injections)
        self.flushed = 0
        # The rules brain acts through the gateway, which only accepts calls for the open day.
        self.sim = sim
        sim.emit("day_opened", f"History day {k} ({rollout}).", tick=0, data={"rollout": rollout})
        self._opening_plan(sim)
        for _ in range(TICKS_PER_DAY):
            self._step(sim)
        self._close(sim, store_state=True)

    # ------------------------------------------------------------ day lifecycle
    def open_day(self, req: dict) -> dict:
        with self.lock:
            world = self.require_world()
            if self.seeding.get("state") == "running":
                raise ServiceError(409, "BACKFILL_RUNNING", "Seeding in progress.")
            if self.sim is not None:
                raise ServiceError(409, "DAY_OPEN", f"Day {self.sim.plan['date']} is already open.")
            days = self.store.days_list()
            last = days[-1] if days else None
            d = date.fromisoformat(str(last["date"])) + timedelta(days=1) if last else world.start_date
            k = (last["day_index"] + 1) if last else 1
            preset = req.get("preset") or "payday"
            spec = req.get("scenario")
            from afn_shared.models import ScenarioSpec
            spec_m = ScenarioSpec.model_validate(spec) if spec else preset_spec(preset)
            seed = req.get("seed") if req.get("seed") is not None else world.seed
            plan = new_plan(world, d, k, int(seed), preset)
            meta = {"date": d.isoformat(), "day_index": k, "kind": req["kind"], "brain": req.get("brain", "rules"),
                    "pacing": req.get("pacing", "batch"), "preset": preset,
                    "approval_mode": req.get("approval_mode", "simulated"),
                    "officer_delay_min": int(req.get("officer_delay_min", 15)), "scenario": spec_m.name,
                    "officer_until_tick": C.OFFICER_SHIFT_END_TICK}
            sim = DaySim(world, plan, self.carry, "live", meta)
            self.flushed = 0
            sim.start(spec_m.injections)
            sim.emit("day_opened", f"{req['kind'].capitalize()} day opened: {spec_m.name}.", tick=0,
                     data={"preset": preset, "pacing": meta["pacing"], "brain": meta["brain"]})
            self._opening_plan(sim)
            self.sim, self.last = sim, None
            summary = self._summary(sim, "open")
            self.store.day_put(summary, {})
            self.audit.append(d.isoformat(), 0, "system", "system", "day:open", "executed", None,
                              {"kind": req["kind"], "preset": preset, "pacing": meta["pacing"]}, ts=self.ts())
            self._flush(sim)
            self._checkpoint(sim)
            if meta["pacing"] == "instant":
                for _ in range(TICKS_PER_DAY):
                    self._step(sim)
                return self._close(sim, store_state=True)
            return summary

    def _opening_plan(self, sim: DaySim) -> None:
        """Overnight rebalancing (live rollout only): each AFN outlet opens with the cash/e-float split that fits
        today's forecast. Total liquidity per outlet is unchanged; the baseline keeps the static split."""
        if sim.rollout != "live":
            return
        lane, w = sim.afn, sim.w
        c0 = opening_split(sim, self.forecast)
        delta = c0 - lane.c
        moved = np.abs(delta) >= 25
        lane.e, lane.c = lane.e + lane.c - c0, c0
        top = np.argsort(-np.abs(delta))[:5]
        sim.emit("opening_plan", f"Overnight plan: {int(moved.sum())} outlets opened with a forecast-fitted "
                 f"cash/e-float mix (USD {float(np.abs(delta[moved]).sum()):,.0f} rebalanced).", tick=0,
                 agent="liquidity", severity="success",
                 data={"outlets": int(moved.sum()), "rebalanced_usd": round(float(np.abs(delta[moved]).sum()), 2),
                       "examples": [{"outlet_id": w.outlets[i].outlet_id, "cash_delta_usd": round(float(delta[i]), 2)}
                                    for i in top if moved[i]]})

    def _summary(self, sim: DaySim, status: str, decisions: list[dict] | None = None) -> dict:
        decs = decisions or []
        n = len(decs)
        return DaySummary(date=sim.date, day_index=sim.day_index, kind=sim.meta["kind"], brain=sim.meta["brain"],
                          status=status, rollout=sim.rollout, scenario=sim.meta.get("scenario", "normal"),
                          kpis=sim.kpis(), cost_usd=round(sum(x.get("cost_usd") or 0 for x in decs), 6),
                          model_calls=M.model_calls(decs),
                          degraded_share=round(sum(1 for x in decs if x.get("degraded")) / n, 4) if n else 0
                          ).model_dump(mode="json")

    def _checkpoint(self, sim: DaySim) -> None:
        self.store.part_put(sim.plan["date"], "state", sim.to_state())

    def tick(self, date_s: str) -> dict:
        with self.lock:
            sim = self.require_open(date_s)
            if sim.tick >= TICKS_PER_DAY - 1:
                return {"date": date_s, "tick": sim.tick, "sim_time": sim_time(sim.tick), "done": True,
                        "status": "open", "due": self._empty_due()}
            due = self._step(sim)
            self._flush(sim)
            self._checkpoint(sim)
            return {"date": date_s, "tick": sim.tick, "sim_time": sim_time(sim.tick),
                    "done": sim.tick >= TICKS_PER_DAY - 1, "status": "open", "due": due}

    @staticmethod
    def _empty_due() -> dict:
        return {"liquidity": False, "fraud_alerts": [], "kyc_applications": [], "support_contacts": [],
                "reports": [], "attacks": []}

    def _step(self, sim: DaySim) -> dict:
        with self._span("day.tick") as sp:
            t = sim.step()
            if sp is not None and hasattr(sp, "set_attribute"):
                sp.set_attribute("tick", t)
                sp.set_attribute("date", sim.plan["date"])
            self._officer(sim)
            due = self._due(sim)
            if sim.meta["pacing"] == "instant":
                self.policy.run(sim, due | {"attacks": sim.new_due["attacks"]})
                due["attacks"] = [x.model_dump(mode="json") for x in due["attacks"]]
            else:
                due["attacks"] = [x.model_dump(mode="json") for x in due["attacks"]]
            return due

    def _due(self, sim: DaySim) -> dict:
        t = sim.tick
        liquidity = t % 4 == 0 or bool(sim.liquidity_requests)
        if not liquidity:
            rows = risk_outlets(sim, self.forecast, 4, 50, None, with_options=False)
            new = [r["outlet_id"] for r in rows if r["ticks_to_floatout"] is not None and r["outlet_id"] not in
                   sim.risk_seen]
            liquidity = bool(new)
            sim.risk_seen.extend(new)
        else:
            sim.risk_seen = []
        reports = sim.reports_due[sim.meta.setdefault("reports_emitted", 0):]
        sim.meta["reports_emitted"] = len(sim.reports_due)
        attacks = [Injection(type="attack", outlets=[a["outlet"], a["target"]], magnitude=1, start_tick=a["tick"],
                             params={"kind": a["kind"], "outlet_id": a["outlet"], "target_outlet_id": a["target"]}
                             | ({"contact_id": a["contact_id"]} if a.get("contact_id") else {}))
                   for a in sim.new_due["attacks"]]
        return {"liquidity": liquidity, "fraud_alerts": list(sim.new_due["alerts"]),
                "kyc_applications": list(sim.new_due["apps"]), "support_contacts": list(sim.new_due["contacts"]),
                "reports": list(reports), "attacks": attacks}

    def close_day(self, date_s: str, partial: bool = False) -> dict:
        with self.lock:
            sim = self.require_open(date_s)
            partial = partial or sim.tick < TICKS_PER_DAY - 1
            return self._close(sim, partial=partial, store_state=True)

    def _close(self, sim: DaySim, partial: bool = False, store_state: bool = False) -> dict:
        d = sim.plan["date"]
        for a in sim.approvals.values():
            if a["status"] == "pending" and a["tool"] != "request_suspension_approval":
                self._decide(sim, a, "expire", "system", "system", "Expired at end of day.")
        sim.finish()
        pending = any(a["status"] == "pending" for a in sim.approvals.values())
        status = "awaiting_approval" if pending else "closed"
        mape = None
        if not partial:
            mape = self.forecast.update(sim.dem, sim.plan["weekday"], sim.plan["payday"], sim.active)
        mtd = self.carry.setdefault("commission_mtd", {}) if sim.carry is self.carry else sim.carry.setdefault(
            "commission_mtd", {})
        if sim.date.day == 1:
            mtd.clear()
        for i in range(sim.w.n):
            if sim.afn.val[i]:
                oid = sim.w.outlets[i].outlet_id
                mtd[oid] = round(mtd.get(oid, 0.0) + float(sim.afn.val[i]) * C.COMMISSION_RATE, 2)
        kpis = sim.kpis()
        sim.emit("day_closed", f"Day closed{' early' if partial else ''}: float-out rate "
                 f"{kpis['afn']['floatout_rate'] * 100:.1f}% (AFN) vs {kpis['baseline']['floatout_rate'] * 100:.1f}% "
                 "(baseline).", tick=sim.tick, severity="success",
                 data={"kpis": kpis, "forecast_mape": mape, "partial": partial, "status": status})
        self.audit.append(d, max(0, sim.tick), "system", "system", "day:close", "executed", None,
                          {"status": status, "partial": partial}, ts=self.ts())
        if sim.meta["kind"] == "history":
            decisions = [x for x in self.dec_buffer if x["date"] == d]
        else:
            self._flush(sim)
            decisions = self.store.decisions_get(d)
        work = self._work(sim)
        agg = self._agg(sim, decisions, work, mape)
        summary = self._summary(sim, status, decisions)
        self._flush(sim)
        self.carry = sim.carry
        self.carry["day_index"] = sim.day_index
        self.carry["last_date"] = d
        parts = {"frames": sim.frames, "work": work}
        if store_state:
            parts["state"] = sim.to_state()
        self.store.parts_put(d, parts)
        prev_last = self.carry.get("state_date")
        if store_state and prev_last and prev_last != d:
            self.store.part_delete(prev_last, "state")
        if store_state:
            self.carry["state_date"] = d
        self.store.day_put(summary, agg)
        self.store.kv_put("carry", self.carry)
        self.store.kv_put("forecast", self.forecast.to_doc())
        self.sim, self.last = None, sim
        return summary

    def _work(self, sim: DaySim) -> dict:
        return {"cases": [_strip(c) | {"alert_ids": c.get("alert_ids", [])} for c in sim.cases.values()],
                "applications": list(sim.applications.values()), "contacts": list(sim.contacts.values()),
                "reports": sim.reports, "alerts": [_strip(a) for a in sim.alerts],
                "status": {"suspended": sorted(set(sim.afn.suspended)), "watch": sorted(set(sim.afn.watch))}}

    def _agg(self, sim: DaySim, decisions: list[dict], work: dict, mape: dict | None) -> dict:
        kpis = sim.kpis()
        hours = [a["decision_hours"] for a in sim.applications.values() if a["decision_hours"] is not None] \
            if sim.rollout == "live" else [C.ONBOARDING_BASELINE_HOURS] * len(sim.applications)
        outc = M.outcomes(kpis, work["cases"], work["applications"], work["contacts"], work["reports"])
        return {"fairness": M.fairness_counts(sim), "onboarding_hours": hours, "invariants": sim.invariant_results(),
                "costs": M.costs(decisions, kpis, outc), "outcomes": outc, "forecast_mape": mape,
                "transactions_per_model_call": M.tx_per_model_call(kpis, decisions), "status": work["status"],
                "decisions": len(decisions)}

    # ------------------------------------------------------------ approvals and officer
    def create_approval(self, sim: DaySim, agent: str, tool: str, args: dict, req: dict, rule: str) -> dict:
        sim.n_approvals += 1
        aid = f"APR-{sim.day_index:03d}-{sim.n_approvals:02d}"
        t = sim.now()
        ref = args.get("outlet_id") or args.get("case_id") or args.get("application_id")
        a = {"approval_id": aid, "date": sim.plan["date"], "tick": t, "agent": agent, "tool": tool, "args": args,
             "ref": ref, "reason": (req.get("rationale") or args.get("reason") or RULES.get(rule, ""))[:500],
             "evidence": list(args.get("evidence_ids", [])), "policy_refs": list(args.get("policy_refs", [])),
             "status": "pending", "requested_sim_time": sim_time(t), "decided_sim_time": None, "decided_by": None,
             "actor_kind": None, "note": "", "_rule": rule, "_dirty": True,
             "_req": {k: req.get(k) for k in ("decision_id", "idempotency_key", "context_ref")}}
        sim.approvals[aid] = a
        if tool == "request_suspension_approval":
            case = sim.cases[args["case_id"]]
            case.update(status="recommended", recommendation="suspend", confidence=args["confidence"],
                        policy_refs=list(args["policy_refs"]), approval_id=aid)
            sim.emit("case_updated", f"{case['case_id']}: suspension recommended (confidence "
                     f"{args['confidence']:.2f}).", agent=agent, ref=case["case_id"], severity="alert",
                     data={"status": "recommended", "confidence": args["confidence"]})
        sim.emit("approval_requested", f"Approval needed: {tool.replace('_', ' ')} ({ref}).", agent=agent, ref=aid,
                 severity="warn", data={"approval_id": aid, "tool": tool, "rule_id": rule, "ref": ref})
        return a

    def _officer(self, sim: DaySim) -> None:
        if sim.meta.get("approval_mode") != "simulated":
            return
        delay = max(1, math.ceil(sim.meta.get("officer_delay_min", 15) / 15))
        until = sim.meta.get("officer_until_tick")
        if until is not None and sim.now() == until:
            sim.emit("officer_off_shift", f"Simulated compliance officer off shift at {sim_time(until)}; new requests "
                     "wait for a human in the approvals inbox.", severity="info")
        for a in list(sim.approvals.values()):
            if a["status"] != "pending" or sim.now() < a["tick"] + delay:
                continue
            if until is not None and a["tick"] >= until:
                continue
            if a["tool"] == "request_suspension_approval":
                conf = a["args"].get("confidence", 0)
                if conf >= C.SUSPEND_CONFIDENCE and len(a["evidence"]) >= C.SUSPEND_MIN_EVIDENCE:
                    self._decide(sim, a, "approve", "simulated-officer", "simulated-officer",
                                 f"Confidence {conf:.2f} with {len(a['evidence'])} evidence items.")
                continue
            self._decide(sim, a, "approve", "simulated-officer", "simulated-officer", "Within policy.")

    def _decide(self, sim: DaySim | None, a: dict, decision: str, actor: str, actor_kind: str, note: str) -> dict:
        """Apply a decision to an approval of the open day (sim) or a closed day (sim None)."""
        t = sim.now() if sim is not None else TICKS_PER_DAY - 1
        rule, result = None, {}
        events: list[tuple] = []
        if decision == "approve":
            if sim is not None:
                try:
                    rule, msg = self.gateway.hard_rules(sim, a["agent"], a["tool"], a["args"], a["approval_id"])
                except NotFound as e:
                    rule, msg = "NOT_FOUND", str(e)
                if a["tool"] == "transfer_float" and a["args"]["amount_usd"] > 5000:
                    rule, msg = "LIMIT_TRANSFER_MAX", ""
            elif a["tool"] != "request_suspension_approval":
                rule, msg = "DAY_NOT_OPEN", "The day is closed; this approval can no longer be executed."
            if rule:
                status = "rejected"
                note = f"Hard limit: {msg or RULES.get(rule, rule)}" + (f" ({note})" if note else "")
                events.append(("gateway_denied", f"Approval {a['approval_id']} cannot override {rule}.", "alert",
                               {"rule_id": rule, "tool": a["tool"], "verdict": "denied",
                                "approval_id": a["approval_id"]}))
            else:
                status = "approved"
                if a["tool"] == "request_suspension_approval":
                    result = self.apply_suspension(sim, a["args"], {"approval_id": a["approval_id"]},
                                                   date_s=a["date"])
                else:
                    result, _ = self.gateway.execute(sim, a["agent"], a["tool"], a["args"],
                                                     a.get("_req", {}) | {"approval_id": a["approval_id"]})
        elif decision == "expire":
            status = "expired"
        else:
            status = "rejected"
            if a["tool"] == "request_suspension_approval":
                self._update_case(sim, a["date"], a["args"]["case_id"], {"status": "rejected"})
        a.update(status=status, decided_sim_time=sim_time(t), decided_by=actor, actor_kind=actor_kind,
                 note=note[:500], _dirty=True)
        self.audit.append(a["date"], t, actor, actor_kind, "approval:decide", status, rule,
                          {"approval_id": a["approval_id"], "tool": a["tool"], "args": a["args"], "note": note[:300],
                           "result": result}, ts=self.ts())
        events.append(("approval_decided", f"{a['approval_id']} {status} by {actor}.",
                       "success" if status == "approved" else "warn",
                       {"approval_id": a["approval_id"], "status": status, "actor_kind": actor_kind,
                        "tool": a["tool"]}))
        for typ, text, sev, data in events:
            self._emit_on(sim, a["date"], typ, text, sev, data, ref=a["approval_id"], agent=a["agent"])
        return a

    def _emit_on(self, sim: DaySim | None, date_s: str, typ: str, text: str, sev: str, data: dict, ref=None,
                 agent=None) -> None:
        if sim is not None and sim.plan["date"] == date_s:
            sim.emit(typ, text, severity=sev, data=data, ref=ref, agent=agent)
            return
        seq = self.store.events_max_seq(date_s) + 1
        self.store.events_add([{"seq": seq, "date": date_s, "tick": TICKS_PER_DAY - 1,
                                "sim_time": sim_time(TICKS_PER_DAY - 1), "type": typ, "lane": "afn", "agent": agent,
                                "ref": ref, "severity": sev, "text": text, "data": data}])

    def _update_case(self, sim: DaySim | None, date_s: str, case_id: str, fields: dict) -> dict | None:
        if sim is not None and sim.plan["date"] == date_s:
            case = sim.cases.get(case_id)
            if case:
                case.update(fields)
            return case
        work = self.store.part_get(date_s, "work") or {}
        case = next((c for c in work.get("cases", []) if c["case_id"] == case_id), None)
        if case:
            case.update(fields)
            self.store.part_put(date_s, "work", work)
        return case

    def apply_suspension(self, sim: DaySim | None, args: dict, req: dict, date_s: str | None = None) -> dict:
        outs = list(args["outlet_ids"])
        case_id = args["case_id"]
        date_s = date_s or (sim.plan["date"] if sim else None)
        target = sim if sim is not None and sim.plan["date"] == date_s else None
        self._update_case(target, date_s, case_id, {"status": "approved", "approval_id": req.get("approval_id")})
        lane_sim = self.sim
        if lane_sim is not None:
            for o in outs:
                if o not in lane_sim.afn.suspended:
                    lane_sim.afn.suspended.append(o)
        else:
            lanes = self.carry.setdefault("lanes", {}).setdefault("afn", {"suspended": [], "watch": []})
            lanes["suspended"] = sorted(set(lanes.get("suspended", [])) | set(outs))
            self.store.kv_put("carry", self.carry)
            if self.last is not None:
                self.last.afn.suspended = sorted(set(self.last.afn.suspended) | set(outs))
        self._emit_on(target, date_s, "suspension", f"Compliance approved suspension of {', '.join(outs)} "
                      f"({case_id}).", "alert", {"outlets": outs, "case_id": case_id,
                                                 "approval_id": req.get("approval_id")}, ref=case_id, agent="fraud")
        self._emit_on(target, date_s, "handoff", "Fraud informed liquidity: demand shifts to neighbouring outlets.",
                      "info", {"handoff_from": "fraud", "handoff_to": "liquidity", "outlets": outs}, ref=case_id,
                      agent="fraud")
        if target is not None and target.tick >= C.REPORT_TICK:
            target.reports_due.append(f"str:{case_id}")
        return {"case_id": case_id, "suspended": outs}

    def list_approvals(self, status: str | None) -> list[dict]:
        with self.lock:
            if self.sim is not None:
                self._flush(self.sim)
            return [_strip(a) for a in self.store.approvals_list(status)]

    def decide_approval(self, approval_id: str, decision: str, note: str, actor: str) -> dict:
        with self.lock:
            sim = self.sim
            a = sim.approvals.get(approval_id) if sim is not None else None
            if a is None:
                stored = next((x for x in self.store.approvals_list() if x["approval_id"] == approval_id), None)
                if stored is None:
                    raise ServiceError(404, "NOT_FOUND", f"Approval {approval_id} does not exist.")
                a = stored
                if self.last is not None and self.last.plan["date"] == a["date"]:
                    a = self.last.approvals.get(approval_id, a)
                sim = None
            if a["status"] != "pending":
                raise ServiceError(409, "ALREADY_DECIDED", f"Approval {approval_id} is {a['status']}.")
            self._decide(sim, a, decision, actor, "human", note)
            if sim is not None:
                self._flush(sim)
            else:
                self.store.approval_put(_strip(a))
                self.audit.flush()
                rest = [x for x in self.store.approvals_list("pending") if x["date"] == a["date"]]
                if not rest:
                    got = self.store.day_get(a["date"])
                    if got and got[0]["status"] == "awaiting_approval":
                        got[0]["status"] = "closed"
                        self.store.day_put(got[0])
            return _strip(a)

    # ------------------------------------------------------------ control
    def get_control(self) -> dict:
        return dict(self.control)

    def update_control(self, upd: dict, actor: str) -> dict:
        with self.lock:
            ctrl = dict(self.control)
            changes = {}
            if upd.get("autonomy") is not None:
                new = dict(ctrl["autonomy"])
                for agent, lvl in upd["autonomy"].items():
                    if agent not in BRIEF_LEVEL:
                        raise ServiceError(422, "SCHEMA_INVALID", f"Unknown agent {agent}.")
                    if int(lvl) < 0 or int(lvl) > ctrl["max_autonomy"].get(agent, BRIEF_LEVEL[agent]):
                        raise ServiceError(422, "AUTONOMY_ABOVE_MAX",
                                           f"{RULES['AUTONOMY_ABOVE_MAX']} ({agent} max "
                                           f"L{ctrl['max_autonomy'].get(agent, BRIEF_LEVEL[agent])}).")
                    new[agent] = int(lvl)
                if new != ctrl["autonomy"]:
                    changes["autonomy"] = new
            for k in ("kill_switch", "pace_seconds", "paused", "model_outage"):
                if upd.get(k) is not None and upd[k] != ctrl[k]:
                    changes[k] = upd[k]
            if "pace_seconds" in changes and not 0 <= float(changes["pace_seconds"]) <= 600:
                raise ServiceError(422, "SCHEMA_INVALID", "pace_seconds must be between 0 and 600.")
            ctrl.update(changes)
            self.control = ctrl
            self.store.kv_put("control", ctrl)
            sim = self.sim
            d = sim.plan["date"] if sim else (self.carry.get("last_date") or date.today().isoformat())
            t = sim.now() if sim else 0
            if changes:
                self.audit.append(d, t, actor, "human", "control:update", "executed", None, changes, ts=self.ts())
            if sim is not None:
                if "kill_switch" in changes:
                    sim.emit("kill_switch", "Kill switch engaged: all agent actions blocked." if ctrl["kill_switch"]
                             else "Kill switch released.", severity="alert" if ctrl["kill_switch"] else "success",
                             data={"kill_switch": ctrl["kill_switch"], "actor": actor})
                if "autonomy" in changes:
                    sim.emit("autonomy_changed", "Autonomy levels: " + ", ".join(
                        f"{k} L{v}" for k, v in ctrl["autonomy"].items()), data={"autonomy": ctrl["autonomy"],
                                                                                 "actor": actor})
                if "model_outage" in changes:
                    sim.emit("degraded", "Model outage simulated: agents fall back to rules." if ctrl["model_outage"]
                             else "Model outage cleared.", severity="warn", data={"model_outage": ctrl["model_outage"]})
                self._flush(sim)
            else:
                self.audit.flush()
            return dict(ctrl)

    # ------------------------------------------------------------ inject, observe, decisions, contacts
    def inject(self, date_s: str, spec: dict, actor: str) -> list[dict]:
        from afn_shared.models import ScenarioSpec
        with self.lock:
            sim = self.require_open(date_s)
            spec_m = ScenarioSpec.model_validate(spec)
            n0 = len(sim.events)
            for inj in spec_m.injections:
                r = sim.queue_injection(inj)
                sim.emit("injection", f"Injection scheduled at {sim_time(min(63, r['start']))}: {inj.type}"
                         f"{' in ' + inj.area if inj.area else ''}.", severity="info", ref=inj.type,
                         data={"injection": inj.model_dump(mode="json"), "start_tick": r["start"],
                               "end_tick": r["end"], "scheduled": True, "actor": actor, "scenario": spec_m.name})
            self.audit.append(date_s, sim.now(), actor, "human", "scenario:inject", "executed", None,
                              spec_m.model_dump(mode="json"), ts=self.ts())
            new = sim.events[n0:]
            self._flush(sim)
            self._checkpoint(sim)
            return new

    def observe(self, date_s: str, agent: str, view: str, params: dict) -> object:
        with self.lock:
            sim = self.sim_for(date_s)
            if sim is None:
                raise ServiceError(409, "DAY_NOT_OPEN", RULES["DAY_NOT_OPEN"])
            try:
                return observe(sim, self.forecast, agent, view, params)
            except KeyError as e:
                raise ServiceError(404, "NOT_FOUND", f"Unknown view {agent}/{view}.") from e

    def call_tool(self, agent: str, date_s: str, tool: str, req: dict) -> dict:
        with self.lock:
            r = self.gateway.call(agent, date_s, tool, req)
            sim = self.sim_for(date_s)
            if sim is not None and sim is self.sim:
                self._flush(sim)
            else:
                self.audit.flush()
                if sim is not None and tool in ("verify_id", "screen_sanctions", "check_duplicate", "check_consent"):
                    pass
            return r

    def record_decision(self, agent: str, rec: dict) -> dict:
        with self.lock:
            if rec["agent"] != agent:
                raise ServiceError(403, "SCOPE_TOOL", "Agents can only record their own decisions.")
            date_s = str(rec["date"])
            sim = self.sim_for(date_s)
            self.store.decision_put(rec)
            if sim is not None:
                self._decision_effects(sim, rec)
                if sim is self.sim:
                    self._flush(sim)
                else:
                    self.store.part_put(date_s, "work", self._work(sim))
                    self._flush_events_closed(sim)
            return {"ok": True, "decision_id": rec["decision_id"]}

    def _flush_events_closed(self, sim: DaySim) -> None:
        stored = self.store.events_max_seq(sim.plan["date"])
        new = [e for e in sim.events if e["seq"] > stored]
        if new:
            self.store.events_add(new)

    def _decision_effects(self, sim: DaySim, rec: dict) -> None:
        out = rec.get("output") or {}
        ref = rec.get("ref")
        if rec["agent"] == "support" and ref in sim.contacts:
            c = sim.contacts[ref]
            msg = str((rec.get("input_summary") or {}).get("message") or "")
            if msg and c["messages"] and c["messages"][-1]["role"] == "agent":
                c["messages"].append({"role": "outlet", "text": msg[:2000], "tick": sim.now()})
            if out.get("reply"):
                c["messages"].append({"role": "agent", "text": str(out["reply"])[:1000], "tick": sim.now()})
            oc = out.get("outcome")
            if oc in ("resolved", "denied", "handoff_human", "ticket") and c["outcome"] == "open":
                c["outcome"] = oc
                sim.emit("contact_closed", f"{ref} -> {oc.replace('_', ' ')}.", agent="support", ref=ref,
                         data={"outcome": oc, "outlet_id": c["outlet_id"]})
            if out.get("intent") and c["intent"] in ("unknown", "live_chat") and not c["adversarial"]:
                c["intent"] = str(out["intent"])[:40]
        if rec["agent"] == "fraud" and ref in sim.cases:
            case = sim.cases[ref]
            role = rec.get("role", "")
            text = str(out.get("summary") or rec.get("rationale") or "")[:2000]
            if role == "challenger" and text:
                case["challenger_summary"] = text
            elif role == "investigator" and text and not case["investigator_summary"]:
                case["investigator_summary"] = text
            recm = out.get("recommendation")
            if recm in ("monitor", "dismiss") and case["status"] == "open":
                case.update(recommendation=recm, status="monitor" if recm == "monitor" else "closed",
                            confidence=out.get("confidence", case["confidence"]))
                sim.emit("case_updated", f"{ref}: {recm}.", agent="fraud", ref=ref, data={"status": case["status"]})
            elif role == "challenger":
                sim.emit("case_updated", f"{ref}: challenger reviewed the case.", agent="fraud", ref=ref,
                         data={"role": "challenger"})
        if rec.get("degraded"):
            sim.emit("degraded", f"{rec['agent']} decision used the rules fallback.", agent=rec["agent"], ref=ref,
                     severity="warn", data={"decision_id": rec["decision_id"]})

    def add_contact(self, outlet: str, message: str) -> dict:
        with self.lock:
            world = self.require_world()
            sim = self.sim
            if sim is None:
                days = self.store.days_list()
                sim = self.sim_for(str(days[-1]["date"])) if days else None
            if sim is None:
                raise ServiceError(409, "DAY_NOT_OPEN", "No day available for a contact.")
            i = world.idx.get(outlet)
            if i is None or not sim.active[i]:
                raise ServiceError(404, "NOT_FOUND", f"Outlet {outlet} does not exist.")
            c = sim.add_contact(outlet, message[:2000])
            if sim is self.sim:
                self._flush(sim)
            else:
                self._flush_events_closed(sim)
                self.store.part_put(sim.plan["date"], "work", self._work(sim))
            return c

    # ------------------------------------------------------------ reads
    def live(self) -> dict:
        with self.lock:
            sim = self.sim
            ctrl = self.control
            if sim is not None:
                return {"date": sim.plan["date"], "kind": sim.meta["kind"], "status": "open",
                        "pacing": sim.meta["pacing"], "tick": max(0, sim.tick), "sim_time": sim_time(max(0, sim.tick)),
                        "pace_seconds": ctrl["pace_seconds"], "paused": ctrl["paused"], "last_seq": sim.seq,
                        "seeding": dict(self.seeding)}
            days = self.store.days_list() if self.ready else []
            if days:
                d = days[-1]
                return {"date": d["date"], "kind": d["kind"], "status": d["status"], "pacing": None,
                        "tick": TICKS_PER_DAY - 1, "sim_time": sim_time(TICKS_PER_DAY - 1),
                        "pace_seconds": ctrl["pace_seconds"], "paused": ctrl["paused"],
                        "last_seq": self.store.events_max_seq(str(d["date"])), "seeding": dict(self.seeding)}
            return {"pace_seconds": ctrl["pace_seconds"], "paused": ctrl["paused"], "seeding": dict(self.seeding)}

    def days(self, date_from: str | None, date_to: str | None) -> list[dict]:
        with self.lock:
            out = self.store.days_list(date_from, date_to)
            if self.sim is not None:
                open_date = self.sim.plan["date"]
                if any(str(x["date"]) == open_date for x in out):
                    live = self._summary(self.sim, "open", self.store.decisions_get(open_date))
                    out = [live if str(x["date"]) == open_date else x for x in out]
            return out

    def resolve_date(self, date_s: str) -> str:
        if date_s in ("current", "latest", "today"):
            if self.sim is not None:
                return self.sim.plan["date"]
            days = self.store.days_list()
            if not days:
                raise ServiceError(404, "NOT_FOUND", "No days yet.")
            return str(days[-1]["date"])
        try:
            return date.fromisoformat(date_s).isoformat()
        except ValueError as e:
            raise ServiceError(422, "SCHEMA_INVALID", "Date must be YYYY-MM-DD.") from e

    def world_view(self) -> dict:
        with self.lock:
            w = self.require_world()
            st = self._status_now()
            return {"seed": w.seed, "start_date": w.start_date.isoformat(),
                    "towns": [t.model_dump(mode="json") for t in w.towns],
                    "super_agents": [s.model_dump(mode="json") for s in w.super_agents],
                    "vans": [v.model_dump(mode="json") for v in w.vans],
                    "outlets": [self._outlet(o, st) for o in w.outlets],
                    "calendar": self.days(None, None)}

    def _status_now(self) -> dict:
        if self.sim is not None:
            return {"suspended": set(self.sim.afn.suspended), "watch": set(self.sim.afn.watch)}
        afn = self.carry.get("lanes", {}).get("afn", {})
        return {"suspended": set(afn.get("suspended", [])), "watch": set(afn.get("watch", []))}

    @staticmethod
    def _outlet(o, st: dict) -> dict:
        d = o.model_dump(mode="json")
        d["status"] = "suspended" if o.outlet_id in st["suspended"] else "watch" if o.outlet_id in st["watch"] \
            else "active"
        return d

    def events_page(self, date_s: str, after_seq: int) -> dict:
        with self.lock:
            sim = self.sim
            if sim is not None and sim.plan["date"] == date_s:
                self._flush(sim)
            events = self.store.events_get(date_s, after_seq)
            frame = sim.frames[-1] if sim is not None and sim.plan["date"] == date_s and sim.frames else None
            last_seq = events[-1]["seq"] if events else max(after_seq, self.store.events_max_seq(date_s))
            return {"events": events, "last_seq": last_seq, "frame": frame, "live": self.live()}

    def _period(self, date_s: str) -> tuple[list[dict], list[dict]]:
        rows = self.store.days_list(None, date_s, with_agg=True)
        live = [(s, a) for s, a in rows if s["rollout"] == "live" and s.get("kpis")]
        if not live:
            live = [(s, a) for s, a in rows if str(s["date"]) == date_s]
        return [s for s, _ in live], [a for _, a in live]

    def bundle(self, date_s: str) -> dict:
        with self.lock:
            w = self.require_world()
            sim = self.sim if self.sim is not None and self.sim.plan["date"] == date_s else None
            if sim is not None:
                self._flush(sim)
                decisions = self.store.decisions_get(date_s)
                summary = self._summary(sim, "open", decisions)
                work = self._work(sim)
                frames = sim.frames
                agg = self._agg(sim, decisions, work, None)
            else:
                got = self.store.day_get(date_s)
                if got is None:
                    raise ServiceError(404, "NOT_FOUND", f"No day {date_s}.")
                summary, agg = got
                work = self.store.part_get(date_s, "work") or {}
                frames = self.store.part_get(date_s, "frames") or []
                decisions = self.store.decisions_get(date_s)
            day = date.fromisoformat(date_s)
            st = {"suspended": set((agg.get("status") or {}).get("suspended", [])),
                  "watch": set((agg.get("status") or {}).get("watch", []))}
            summaries, aggs = self._period(date_s)
            if sim is not None:
                summaries, aggs = summaries + [summary], aggs + [agg]
            approvals = [_strip(a) for a in self.store.approvals_list(None, date_s)]
            bundle = {
                "day": summary, "towns": [t.model_dump(mode="json") for t in w.towns],
                "super_agents": [s.model_dump(mode="json") for s in w.super_agents],
                "vans": [v.model_dump(mode="json") for v in w.vans],
                "outlets": [self._outlet(o, st) for o in w.outlets if o.onboarded_on <= day],
                "frames": frames, "events": self.store.events_get(date_s, 0), "decisions": decisions,
                "cases": work.get("cases", []), "applications": work.get("applications", []),
                "contacts": work.get("contacts", []), "reports": work.get("reports", []), "approvals": approvals,
                "audit": self.store.audit_get(date_s), "fairness": M.fairness_rows(aggs),
                "invariants": agg.get("invariants", []), "scorecard": M.scorecard(summaries, aggs),
                "costs": M.costs(decisions, None, agg.get("outcomes") or {}) if decisions else agg.get("costs", []),
                "transactions_per_model_call": agg.get("transactions_per_model_call"),
            }
            return DayBundle.model_validate(bundle).model_dump(mode="json")

    def forecast_report(self) -> dict:
        with self.lock:
            fc = self.forecast
            hist = fc.mape if fc else []
            vals = [x["outlet_hour_mape"] for x in hist if x.get("outlet_hour_mape") is not None]
            net = [x["network_hour_mape"] for x in hist if x.get("network_hour_mape") is not None]
            last = vals[-14:]
            return {"model": "seasonal profile per outlet (hour x weekday) with payday factor",
                    "days_scored": len(vals), "outlet_hour_mape_last14": round(sum(last) / len(last), 4) if last
                    else None, "network_hour_mape_last14": round(sum(net[-14:]) / len(net[-14:]), 4) if net else None,
                    "history": hist[-60:]}

    def report_context(self, sim: DaySim) -> tuple[dict | None, dict | None]:
        prev_date = (sim.date - timedelta(days=7)).isoformat()
        got = self.store.day_get(prev_date)
        prev = got[0].get("kpis") if got else None
        mape = self.forecast.mape[-1] if self.forecast and self.forecast.mape else None
        return prev, mape

    def invariants(self, date_from: str | None, date_to: str | None) -> list[dict]:
        with self.lock:
            rows = self.store.days_list(date_from, date_to, with_agg=True)
            tot: dict[str, dict] = {}
            n_days = 0
            for _, agg in rows:
                if not agg.get("invariants"):
                    continue
                n_days += 1
                for r in agg["invariants"]:
                    t = tot.setdefault(r["name"], {"name": r["name"], "ok": True, "violations": 0, "detail": ""})
                    t["violations"] += r["violations"]
                    t["ok"] = t["ok"] and r["ok"]
            if self.sim is not None:
                for r in self.sim.invariant_results():
                    t = tot.setdefault(r["name"], {"name": r["name"], "ok": True, "violations": 0, "detail": ""})
                    t["violations"] += r["violations"]
                    t["ok"] = t["ok"] and r["ok"]
                n_days += 1
            for t in tot.values():
                t["detail"] = f"{t['violations']} violations across {n_days} days."
            return list(tot.values())

    def audit_entries(self, date_s: str | None) -> list[dict]:
        with self.lock:
            self.audit.flush()
            return self.store.audit_get(date_s)

    def audit_verify(self) -> dict:
        with self.lock:
            return self.audit.verify()

    # ------------------------------------------------------------ reference import / export
    def export_day(self, date_s: str) -> dict:
        b = self.bundle(date_s)
        with self.lock:
            got = self.store.day_get(date_s)
            return {"format": "afn-reference-v1", "world_signature": self.world.doc["signature"],
                    "exported_at": self.ts(), "seed": self.world.seed, "bundle": b,
                    "agg": got[1] if got else {}, "work": self.store.part_get(date_s, "work") or {}}

    def import_reference(self, actor: str) -> dict:
        with self.lock:
            res = self._import_reference(quiet=False, actor=actor)
            return res or {"imported": False}

    def _import_reference(self, quiet: bool, actor: str = "system") -> dict | None:
        if self.runs_dir is None or self.world is None or self.sim is not None:
            return None
        ref_dir = self.runs_dir / "reference"
        path = next((p for p in (ref_dir / "day.json.gz", ref_dir / "day.json") if p.is_file()), None)
        if path is None:
            if quiet:
                return None
            raise ServiceError(404, "NOT_FOUND", "No reference day in runs/reference/ (day.json.gz).")
        raw = path.read_bytes()
        doc = json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)
        if doc.get("format") != "afn-reference-v1" or doc.get("world_signature") != self.world.doc["signature"]:
            if quiet:
                log.warning("reference day skipped: format or world signature mismatch")
                return None
            raise ServiceError(409, "WORLD_MISMATCH", "Reference day was recorded on a different world.")
        b = DayBundle.model_validate(doc["bundle"]).model_dump(mode="json")
        days = self.store.days_list()
        last = days[-1]
        new_d = (date.fromisoformat(str(last["date"])) + timedelta(days=1)).isoformat()
        k = last["day_index"] + 1
        old_d = b["day"]["date"]

        def redate(items):
            for x in items:
                if "date" in x:
                    x["date"] = new_d
            return items

        summary = b["day"] | {"date": new_d, "day_index": k, "kind": "featured"}
        events = redate(b["events"])
        decisions = redate(b["decisions"])
        approvals = redate(b["approvals"])
        work = doc.get("work") or {}
        work = {"cases": redate(b["cases"]), "applications": redate(b["applications"]),
                "contacts": redate(b["contacts"]), "reports": redate(b["reports"]),
                "alerts": work.get("alerts", []), "status": work.get("status") or {
                    "suspended": [o["outlet_id"] for o in b["outlets"] if o["status"] == "suspended"],
                    "watch": [o["outlet_id"] for o in b["outlets"] if o["status"] == "watch"]}}
        agg = dict(doc.get("agg") or {})
        agg["status"] = work["status"]
        agg["imported_from"] = old_d
        self.store.events_add(events)
        self.store.decisions_add(decisions)
        self.store.approvals_put(approvals)
        for e in b["audit"]:
            self.audit.append(new_d, e["tick"], e["actor"], e["actor_kind"], e["action"], e["verdict"], e["rule_id"],
                              e["payload"] | {"imported": True, "original_seq": e["seq"], "original_ts": e["ts"]},
                              ts=e["ts"])
        self.audit.append(new_d, 0, actor, "system" if actor == "system" else "human", "admin:import", "executed",
                          None, {"source": path.name, "original_date": old_d}, ts=self.ts())
        self.audit.flush()
        self.store.parts_put(new_d, {"frames": b["frames"], "work": work})
        self.store.day_put(summary, agg)
        lanes = self.carry.setdefault("lanes", {})
        afn = lanes.setdefault("afn", {"suspended": [], "watch": []})
        afn["suspended"] = sorted(set(afn.get("suspended", [])) | set(work["status"]["suspended"]))
        afn["watch"] = []
        self.carry.update(day_index=k, last_date=new_d)
        self.store.kv_put("carry", self.carry)
        self.last = None
        return {"imported": True, "date": new_d, "original_date": old_d, "events": len(events),
                "decisions": len(decisions)}
