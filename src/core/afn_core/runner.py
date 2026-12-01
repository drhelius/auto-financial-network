"""The runner owns the clock. Each tick: the twin steps, code raises events, agents get work, and a frame is recorded.

Live runs are paced for people to watch; evidence runs go as fast as the agents answer. Pending approvals wait for a
person; in evidence runs a simulated officer decides them, and in live runs it decides only transfers.
"""

import asyncio
import logging
import statistics
import time
from datetime import date

from afn_shared.contracts import AGENTS, CEILING, LEVELS, DecisionRecord, WorkItem

from afn_core.twin import RINGS, TICKS, Carry, DaySim, LaneCfg, hours, initial_carry, ring_members
from afn_core.world import DAYS, World, clock, day_date, day_number, is_payday, phase, rng, tick_of

log = logging.getLogger("afn.core.runner")

SPEEDS = {"1x": 2.0, "2x": 1.0, "4x": 0.5, "max": 0.0}
OFFICE = (tick_of("07:00"), tick_of("21:30"))


class Run:
    def __init__(self, rid: str, kind: str, w: World, lanes: list[LaneCfg], gateway, audit, store, controls: dict,
                 seed: int = 7):
        self.id, self.kind, self.w, self.lanes = rid, kind, w, lanes
        self.gateway, self.audit, self.store, self.controls = gateway, audit, store, controls
        self.seed = seed
        self.carries: dict[str, Carry] = {}
        self.sim: DaySim | None = None
        self.work: dict[str, WorkItem] = {}
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.open_items: dict[str, int] = {}
        self.leased: set[str] = set()
        self.decisions: dict[str, dict] = {}
        self.approvals: dict[str, dict] = {}
        self.priced: dict[str, dict] = {}
        self.idem: dict = {}
        self.feed: list[dict] = []
        self.frames: list[dict] = []
        self.days: list[dict] = []
        self.status = "ready"
        self.speed = "1x"
        self.pause_at: int | None = None
        self.paused = asyncio.Event()
        self.paused.set()
        self.stop_flag = False
        self.created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.started = time.time()
        self._seq = 0
        self._dirty: dict[str, dict[str, dict]] = {}
        self.model_cost = 0.0
        self.agent_stats = {a: {"decisions": 0, "model_decisions": 0, "executed": 0, "pending": 0, "refused": 0,
                                "shadow": 0, "fallbacks": 0, "cost": 0.0, "busy": 0} for a in AGENTS}

    # ------------------------------------------------------------ helpers used by the gateway
    def work_by_decision(self, decision_id: str) -> WorkItem | None:
        return self.work.get(decision_id)

    def lane_brain(self, cfg: LaneCfg) -> str:
        if self.controls.get("model_outage"):
            return "rules"
        return "rules" if cfg.brain == "rules" else "foundry"

    def _mark(self, kind: str, doc: dict) -> None:
        self._dirty.setdefault(kind, {})[doc["id"]] = doc

    def add_feed(self, lane: str, agent: str | None, kind: str, text: str, verdict: str | None = None,
                 decision_id: str | None = None, ref: str | None = None, severity: str = "info") -> dict:
        self._seq += 1
        t = max(0, self.sim.tick)
        item = {"id": f"F{self._seq:05d}", "tick": t, "clock": clock(t), "day": self.sim.date.isoformat(),
                "lane": lane, "agent": agent, "kind": kind, "text": text, "verdict": verdict,
                "decision_id": decision_id, "ref": ref, "severity": severity}
        self.feed.append(item)
        return item

    def on_verdict(self, lane, agent, tool, args, verdict, rule, message, decision_id, seq, approval=None) -> None:
        st = self.agent_stats[agent]
        if verdict in st:
            st[verdict] += 1
        dec = self.decisions.setdefault(decision_id, {"id": decision_id, "lane": lane, "agent": agent, "stub": True,
                                                      "tick": self.sim.tick, "actions": []})
        if dec is not None:
            dec.setdefault("actions", []).append({"tool": tool, "verdict": verdict, "rule": rule, "message": message,
                                                  "audit_seq": seq, "tick": self.sim.tick,
                                                  "by": approval and approval.get("decided_by")})
            self._mark("decision", dec)
        if approval is not None:
            text = (f"{approval['decided_by']} approved: {approval['summary']}" if approval["status"] == "approved"
                    else f"{approval['decided_by']} rejected: {approval['summary']}")
            self.add_feed(lane, agent, "approval_decided", text, verdict, decision_id, approval["id"],
                          "good" if verdict == "executed" else "warn")

    def create_approval(self, lane, agent, tool, args, rule, message, decision_id) -> str:
        aid = f"APR-{self.sim.n:02d}-{len(self.approvals) + 1:03d}"
        summary = approval_summary(tool, args)
        r = rng(self.seed, self.sim.n, "officer", aid)
        delay = r.randrange(8, 14) if tool == "request_suspension" else r.randrange(4, 9)
        a = {"id": aid, "lane": lane, "agent": agent, "tool": tool, "args": args, "rule": rule, "message": message,
             "decision_id": decision_id, "status": "pending", "tick": self.sim.tick, "clock": clock(self.sim.tick),
             "summary": summary, "officer_at": self.sim.tick + delay, "day": self.sim.date.isoformat()}
        self.approvals[aid] = a
        self._mark("approval", a)
        self.add_feed(lane, agent, "approval_needed", f"Waiting for a person: {summary}", "pending", decision_id,
                      aid, "warn")
        return aid

    def handoff(self, lane, agent: str, kind: str, ref: str, payload: dict) -> None:
        ev = self.sim.event(lane, agent, kind, ref, payload)
        self._issue([ev])

    def on_suspension(self, lane, case: dict) -> None:
        ev = self.sim.report_event(lane, "str", case["id"])
        self.prepare_report(lane, lane.reports[ev["ref"]])
        self._issue([ev])

    # ------------------------------------------------------------ work for the agents app
    def _issue(self, events: list[dict]) -> None:
        if self.controls.get("kill_switch"):
            return
        for ev in events:
            cfg = next(c for c in self.lanes if c.id == ev["lane"])
            lane = self.sim.lanes[ev["lane"]]
            if not lane.afn:
                continue
            if ev["kind"] == "report_due" and ev["payload"].get("kind") == "cbk":
                self.prepare_report(lane, lane.reports[ev["ref"]])
            if ev["kind"] == "kyc_application" and lane.live:
                lane.carry.apps[ev["ref"]]["agent_seen"] = True
            wid = f"W-{self.id[-4:]}-{ev['lane'][:3]}-{ev['id'][3:]}"
            item = WorkItem(id=wid, run_id=self.id, lane=ev["lane"], brain=self.lane_brain(cfg), agent=ev["agent"],
                            kind=ev["kind"], ref=ev["ref"], tick=self.sim.tick, clock=clock(self.sim.tick),
                            payload=ev["payload"] | {"phase": self.sim.phase, "day": self.sim.date.isoformat(),
                                                     "outage_drill": bool(self.controls.get("model_outage"))})
            self.work[wid] = item
            self.open_items[wid] = self.sim.tick
            self.agent_stats[ev["agent"]]["busy"] += 1
            self.queue.put_nowait(wid)
            self._world_feed(ev, lane)

    def _world_feed(self, ev: dict, lane) -> None:
        if ev["lane"] != self.primary_lane():
            return
        k = ev["kind"]
        if k == "fraud_alert":
            a = lane.alerts[ev["ref"]]
            self.add_feed(ev["lane"], None, "alert", f"Fraud alert in {self.w.towns[a['town']].name}: "
                          f"{len(a['outlets'])} outlets, {len(a['signals'])} signals", ref=ev["ref"], severity="bad")
        elif k == "support_message":
            c = lane.conversations[ev["ref"]]
            self.add_feed(ev["lane"], None, "message", f"{c['outlet']} wrote on {channel_name(c['channel'])}: "
                          f"“{c['turns'][0]['text'][:90]}”", ref=ev["ref"])
        elif k == "kyc_application" and not ev["payload"].get("backlog"):
            self.add_feed(ev["lane"], None, "application", f"New outlet application {ev['ref']}", ref=ev["ref"])

    async def next_work(self, agent_filter: set[str] | None, wait: float, limit: int = 8) -> list[WorkItem]:
        out: list[WorkItem] = []
        try:
            wid = await asyncio.wait_for(self.queue.get(), wait)
            out.append(self.work[wid])
            while len(out) < limit and not self.queue.empty():
                out.append(self.work[self.queue.get_nowait()])
        except TimeoutError:
            return []
        for item in out:
            self.leased.add(item.id)
        return out

    def complete(self, wid: str, rec: DecisionRecord | None, error: str | None = None) -> None:
        item = self.work.get(wid)
        if item is None:
            return
        self.open_items.pop(wid, None)
        self.leased.discard(wid)
        st = self.agent_stats[item.agent]
        st["busy"] = max(0, st["busy"] - 1)
        lane = self.sim.lanes.get(item.lane)
        if rec is not None:
            d = rec.model_dump(mode="json")
            d["tick"] = d.get("tick", item.tick)
            d["done_tick"] = self.sim.tick
            d["day"] = item.payload.get("day", self.sim.date.isoformat())
            d["actions"] = self.decisions.get(rec.id, {}).get("actions", []) or d.get("actions", [])
            cost = sum(u.cost_usd for u in rec.usage)
            d["cost_usd"] = round(cost, 5)
            self.model_cost += cost
            st["decisions"] += 1
            st["model_decisions"] += rec.brain == "foundry"
            st["cost"] += cost
            if rec.brain == "rules" and item.brain == "foundry":
                st["fallbacks"] += 1
            self.decisions[rec.id] = d
            self._mark("decision", d)
            if item.lane == self.primary_lane():
                verdicts = [a["verdict"] for a in d["actions"] if a["verdict"] != "ok"]
                v = verdict_of(verdicts)
                self.add_feed(item.lane, item.agent, "decision", rec.headline, v, rec.id, item.ref,
                              {"executed": "good", "pending": "warn", "refused": "bad"}.get(v or "", "info"))
        if item.agent == "float" and lane is not None and rec is not None and rec.choice.get("kind") == "wait":
            lane.cooldown[item.ref] = self.sim.tick + 24
        if item.kind == "support_message" and lane is not None:
            conv = lane.conversations.get(item.ref)
            if conv and lane.live and conv["status"] == "open":
                conv["status"] = "staff"
                lane.m["contacts"] += 1
        if item.kind == "kyc_application" and lane is not None and lane.live:
            app = lane.carry.apps.get(item.ref)
            if app and app["status"] == "received" and app["id"] not in lane.carry.kyc_queue:
                lane.carry.kyc_queue.append(app["id"])
        if error:
            log.warning("work %s failed: %s", wid, error)

    def observe(self, wid: str) -> dict:
        item = self.work[wid]
        lane = self.sim.lanes[item.lane]
        t = self.sim.tick
        if item.agent == "float":
            view = lane.options(item.ref, t, item.payload.get("side"))
            for o in view["options"]:
                self.priced[(item.lane, o["id"])] = o | {"outlet": item.ref}
            view["trigger"] = item.kind
            view["reason"] = item.payload.get("reason")
            view["fraud"] = self.gateway._read(self, lane, item, "check_fraud_risk", {"outlet_id": item.ref}, None)
            view["clock"] = clock(t)
            return view
        if item.agent == "fraud":
            return self.gateway._read(self, lane, item, "get_alert", {"alert_id": item.ref}, None)
        if item.agent == "kyc":
            a = lane.carry.apps[item.ref]
            return {"application_id": a["id"], "town": self.w.towns[a["town"]].name, "checks": a["checks"],
                    "notes": a["notes"], "language": a["language"], "again": item.payload.get("again", False),
                    "waiting_hours": round(hours(self.sim.n, t) - a["arrived_h"], 1)}
        if item.agent == "support":
            c = lane.conversations[item.ref]
            return {"conversation_id": c["id"], "outlet": c["outlet"], "channel": c["channel"],
                    "language": c["language"], "message": c["turns"][0]["text"],
                    "reply_limit": {"ussd": 182, "sms": 320, "whatsapp": 480}[c["channel"]]}
        if item.agent == "reporting":
            rep = lane.reports[item.ref]
            return {"report_id": rep["id"], "kind": rep["kind"], "figures": rep.get("figures", {}),
                    "policy": ["REG-1.1", "REG-1.2", "AML-4.1"]}
        return {}

    def prepare_report(self, lane, rep: dict) -> None:
        m = lane.metrics()
        if rep["kind"] == "cbk":
            approved = [a for a in lane.carry.apps.values() if a.get("decided_h") and
                        a["decided_h"] >= hours(self.sim.n, 0)]
            figs = {
                "date": (self.sim.date.strftime("%A %-d %B %Y"), "calendar"),
                "transactions": (f"{m['attempted']:,}", "twin.transactions"),
                "value_usd": (f"USD {m['value']:,.0f}", "twin.transactions.value"),
                "float_outs": (f"{m['failed']:,}", "twin.float_outs"),
                "float_out_rate": (f"{m['float_out_rate'] * 100:.1f}%", "twin.float_outs / transactions"),
                "lost_fees_usd": (f"USD {m['lost_fees']:,.0f}", "twin.float_outs × fee"),
                "fraud_loss_usd": (f"USD {m['fraud_loss']:,.0f}", "twin.fraud"),
                "cases_opened": (str(len(lane.cases)), "afn.cases"),
                "suspensions": (str(m["suspensions"]), "afn.approvals"),
                "applications": (str(m["kyc_received"]), "twin.applications"),
                "outlets_approved": (str(len(approved)), "afn.kyc"),
                "contacts": (f"{m['contacts']:,}", "afn.support"),
            }
        else:
            case = lane.cases[rep["case"]]
            loss = sum(s["amount"] for o in case.get("suspended", []) for s in lane.swaps.get(o, []))
            figs = {
                "date": (self.sim.date.strftime("%-d %B %Y"), "calendar"),
                "case_id": (case["id"], "afn.cases"),
                "outlets": (", ".join(case.get("suspended", [])), "afn.cases"),
                "outlet_count": (str(len(case.get("suspended", []))), "afn.cases"),
                "value_at_stake_usd": (f"USD {loss:,.0f}", "twin.fraud"),
                "evidence_count": (str(len(case["evidence"])), "afn.cases"),
            }
        rep["figures"] = {k: {"value": v, "source": s} for k, (v, s) in figs.items()}
        self._mark("report", rep)

    # ------------------------------------------------------------ the day loop
    def primary_lane(self) -> str:
        return "afn"

    def open_day(self, n: int, phase_override: str | None = None) -> None:
        self.sim = DaySim(self.w, n, self.lanes, self.carries, self.seed, self.controls, phase_override)
        self.sim.tick = -1
        self.priced.clear()
        self.idem.clear()

    async def run_day(self, n: int, batch: bool, phase_override: str | None = None) -> dict:
        self.open_day(n, phase_override)
        events = self.sim.open()
        self.sim.tick = 0
        self._issue(events)
        self.sim.tick = -1
        for _t in range(TICKS):
            if self.stop_flag:
                break
            await self.paused.wait()
            t0 = time.time()
            events = self.sim.step()
            self._issue(events)
            await self._barrier(batch)
            self._officer(batch)
            if self.sim.tick == TICKS - 1:
                await self._barrier(True)
                self._officer(batch, closing=True)
            frame = self.frame()
            self.frames.append(frame) if not batch or self.keep_frames(n) else None
            await self._persist(frame if (not batch or self.keep_frames(n)) else None)
            if not batch:
                if self.pause_at is not None and self.sim.tick >= self.pause_at:
                    self.pause_at = None
                    self.speed = "1x"
                    self.paused.clear()
                delay = SPEEDS.get(self.speed, 2.0) - (time.time() - t0)
                if delay > 0:
                    await asyncio.sleep(delay)
        summary = self.day_summary()
        self.days.append(summary)
        return summary

    def case_view(self, lane, c: dict) -> dict:
        sig = {s["id"]: s for s in lane.signals}
        return c | {"signals": [sig[s] | {"clock": clock(sig[s]["tick"])} for s in c["evidence"] + c["new_signals"]
                                if s in sig and sig[s]["outlet"] in c["outlets"]],
                    "flows": [{"from": a, "to": b, "clock": clock(t)} for a, b, t in lane.flows
                              if a in c["outlets"] or b in c["outlets"]],
                    "approval": next((a for a in self.approvals.values() if a["lane"] == lane.id
                                      and a["tool"] == "request_suspension" and a["args"]["case_id"] == c["id"]), None)}

    def keep_frames(self, n: int) -> bool:
        return self.kind == "evidence" and n == DAYS

    async def _barrier(self, batch: bool) -> None:
        deadline = time.time() + (900 if batch else 25)
        while time.time() < deadline:
            waiting = [w for w, t in self.open_items.items()
                       if batch or self.work[w].agent == "float"]
            if not waiting or self.stop_flag:
                return
            await asyncio.sleep(0.05 if batch else 0.1)

    def _officer(self, batch: bool, closing: bool = False) -> None:
        t = self.sim.tick
        for a in list(self.approvals.values()):
            if a["status"] != "pending" or a["day"] != self.sim.date.isoformat():
                continue
            if not batch and a["tool"] != "transfer_efloat":
                continue
            due = a["officer_at"] <= t and OFFICE[0] <= t <= OFFICE[1]
            if due or (closing and batch):
                ok = a["tool"] != "transfer_efloat" or a["args"]["amount_usd"] <= 5000
                self.gateway.decide_approval(self, a, "approve" if ok else "reject", "simulated officer", "simulated")
                self._mark("approval", a)
        if closing and not batch:
            for a in self.approvals.values():
                if a["status"] == "pending" and a["tool"] == "transfer_efloat":
                    a["status"] = "expired"
                    self._mark("approval", a)

    async def _persist(self, frame: dict | None) -> None:
        dirty, self._dirty = self._dirty, {}
        if self.sim.tick == TICKS - 1 or frame is not None:
            for lane in self.sim.lanes.values():
                if lane.id != self.primary_lane() and self.kind == "evidence":
                    continue
                for c in lane.cases.values():
                    dirty.setdefault("case", {})[f"{c['id']}"] = self.case_view(lane, c)
                for c in lane.conversations.values():
                    if c["status"] != "open" or frame is not None:
                        dirty.setdefault("conversation", {})[c["id"]] = {**c, "lane": lane.id}
                for r in lane.reports.values():
                    dirty.setdefault("report", {})[r["id"]] = {**r, "lane": lane.id}

        def write():
            for kind, docs in dirty.items():
                if self.kind == "evidence" and kind in ("conversation", "case", "report") and \
                        not self.keep_frames(self.sim.n):
                    continue
                self.store.save_docs(self.id, kind, list(docs.values()))
            if frame is not None:
                self.store.save_frames(self.id, [frame])
            self.audit.flush()

        await asyncio.to_thread(write)

    # ------------------------------------------------------------ frames and summaries
    def frame(self) -> dict:
        t = self.sim.tick
        lanes = {}
        for lid, lane in self.sim.lanes.items():
            m = lane.metrics()
            lanes[lid] = {k: m[k] for k in ("attempted", "failed", "float_out_rate", "lost_fees", "fraud_loss",
                                            "contacts", "messages", "kyc_received", "kyc_approved", "kyc_median_h",
                                            "transfers", "vans", "suspensions", "false_suspensions", "alerts",
                                            "intervention_cost", "self_help", "value", "reports")}
            lanes[lid]["outlets"] = [[round(min(1.5, lane.cash[i] / o.capital), 2),
                                      round(min(1.5, lane.ef[i] / o.capital), 2), lane.status[i]]
                                     for i, o in enumerate(self.w.outlets)]
            lanes[lid]["moves"] = [{"kind": m_["kind"], "from": m_["from"], "to": m_["to"], "start": m_["start"],
                                    "eta": m_["eta"]} for m_ in lane.moves]
        new_feed = [f for f in self.feed if f.get("frame") is None]
        for f in new_feed:
            f["frame"] = t
        primary = self.sim.lanes[self.primary_lane()]
        pending = [a for a in self.approvals.values() if a["status"] == "pending"]
        return {"run_id": self.id, "tick": t, "clock": clock(t), "day": self.sim.date.isoformat(), "n": self.sim.n,
                "phase": self.sim.phase, "payday": is_payday(self.sim.date), "lanes": lanes, "feed": new_feed,
                "agents": {a: {**self.agent_stats[a], "cost": round(self.agent_stats[a]["cost"], 4),
                               "level": self.gateway.level(a), "ceiling": CEILING[a],
                               "level_name": LEVELS[self.gateway.level(a)]} for a in AGENTS},
                "approvals": [{k: a[k] for k in ("id", "agent", "tool", "summary", "clock", "rule", "decision_id")}
                              for a in pending],
                "outages": [{"town": o[0], "from": clock(o[1]), "to": clock(o[2])} for o in self.sim.draws.outages
                            if o[1] <= t <= o[2]],
                "controls": {"kill_switch": bool(self.controls.get("kill_switch")),
                             "model_outage": bool(self.controls.get("model_outage"))},
                "gateway": dict(self.gateway.stats), "model_cost": round(self.model_cost, 4),
                "watch": sorted(primary.watch), "suspended": sorted(primary.carry.suspended)}

    def day_summary(self) -> dict:
        out = {"n": self.sim.n, "date": self.sim.date.isoformat(), "phase": self.sim.phase,
               "payday": is_payday(self.sim.date), "lanes": {}}
        for lid, lane in self.sim.lanes.items():
            m = lane.metrics()
            m.pop("kyc_hours", None)
            m["kyc_hours"] = lane.m["kyc_hours"]
            m["fair"] = fairness(self.w, lane)
            today = [d for d in self.decisions.values() if d.get("lane") == lid and d.get("day") ==
                     self.sim.date.isoformat() and not d.get("stub")]
            m["model_cost"] = round(sum(d.get("cost_usd", 0) for d in today), 4)
            m["decisions"] = len(today)
            m["model_decisions"] = sum(1 for d in today if d.get("brain") == "foundry")
            m["fallbacks"] = sum(1 for d in today if d.get("fallback_reason"))
            out["lanes"][lid] = m
        return out

    def summary(self) -> dict:
        return {"id": self.id, "kind": self.kind, "created": self.created, "status": self.status,
                "lanes": [c.__dict__ for c in self.lanes], "seed": self.seed, "days": self.days,
                "day": self.sim.date.isoformat() if self.sim else None,
                "tick": self.sim.tick if self.sim else None, "speed": self.speed,
                "gateway": dict(self.gateway.stats), "rules": dict(self.gateway.rules),
                "model_cost": round(self.model_cost, 4)}


def fairness(w: World, lane) -> dict:
    groups: dict[str, list[int]] = {}
    for i, o in enumerate(w.outlets):
        for g in (f"gender:{o.gender}", f"region:{'rural' if w.towns[o.town].rural else 'urban'}"):
            x = groups.setdefault(g, [0, 0])
            x[0] += lane.m["attempted_by_outlet"][i]
            x[1] += lane.m["failed_by_outlet"][i]
    return {g: {"attempted": a, "failed": f} for g, (a, f) in groups.items()}


def verdict_of(verdicts: list[str]) -> str | None:
    for v in ("refused", "pending", "executed", "shadow"):
        if v in verdicts:
            return v
    return None


def channel_name(c: str) -> str:
    return {"ussd": "USSD", "sms": "SMS", "whatsapp": "WhatsApp"}[c]


def approval_summary(tool: str, a: dict) -> str:
    if tool == "transfer_efloat":
        return f"transfer USD {a['amount_usd']:,.0f} to {a['outlet_id']}"
    if tool == "request_suspension":
        return f"suspend {len(a['outlet_ids'])} outlets ({a['case_id']})"
    if tool == "dispatch_van":
        return f"send {a['van_id']} to {a['outlet_id']}"
    return tool.replace("_", " ")


# ---------------------------------------------------------------- run factories

def live_lanes() -> list[LaneCfg]:
    return [LaneCfg("baseline", "today"), LaneCfg("afn", "afn")]


def evidence_lanes(with_rules: bool) -> list[LaneCfg]:
    return live_lanes() + ([LaneCfg("rules", "afn", "rules")] if with_rules else [])


def steady_carries(w: World, n: int, lanes: list[LaneCfg]) -> dict[str, Carry]:
    out = {}
    for c in lanes:
        out[c.id] = initial_carry(w, n, 40 if c.ops == "today" else 4)
        for ring in RINGS:
            if ring["day"] < n:
                out[c.id].burned.update(ring_members(w, ring["id"]))
        if c.ops == "afn":
            for a in out[c.id].apps.values():
                a["agent_seen"] = True
    return out


def day_for(d: date | None) -> int:
    return day_number(d) if d else DAYS


def median(xs: list[float]) -> float | None:
    return round(statistics.median(xs), 1) if xs else None


def kpis(days: list[dict], lane: str, phase_filter: str = "live") -> dict:
    ds = [d["lanes"][lane] for d in days if d["phase"] == phase_filter and lane in d["lanes"]]
    att = sum(d["attempted"] for d in ds)
    hrs = [h for d in ds for h in d.get("kyc_hours", [])]
    return {"days": len(ds), "attempted": att, "failed": sum(d["failed"] for d in ds),
            "float_out_rate": round(sum(d["failed"] for d in ds) / max(1, att), 4),
            "fraud_loss": round(sum(d["fraud_loss"] for d in ds), 2), "contacts": sum(d["contacts"] for d in ds),
            "messages": sum(d["messages"] for d in ds), "kyc_median_h": median(hrs),
            "kyc_p90_h": round(sorted(hrs)[int(len(hrs) * 0.9)], 1) if hrs else None,
            "lost_fees": round(sum(d["lost_fees"] for d in ds), 2),
            "intervention_cost": round(sum(d["intervention_cost"] for d in ds), 2),
            "model_cost": round(sum(d.get("model_cost", 0) for d in ds), 4),
            "suspensions": sum(d["suspensions"] for d in ds),
            "false_suspensions": sum(d["false_suspensions"] for d in ds)}


__all__ = ["Run", "live_lanes", "evidence_lanes", "steady_carries", "day_for", "kpis", "phase", "day_date",
           "ring_members", "SPEEDS"]
