"""core: the digital twin, the Policy Gateway, approvals and the audit trail. It never calls a model.

Callers prove who they are with a key: the agents app's orchestrator, each agent (for its own tools) and web. Web
passes the signed-in person and their role; only operators change anything.
"""

import asyncio
import gzip
import json
import logging
import os
import time
from pathlib import Path
from typing import Annotated, Any

from afn_shared.contracts import AGENTS, CEILING, DecisionRecord, ToolRequest
from fastapi import Body, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from afn_core import cues
from afn_core.audit import GENESIS, Audit, entry_hash
from afn_core.gateway import POLICIES, Gateway
from afn_core.runner import SPEEDS, Run, evidence_lanes, kpis, live_lanes, steady_carries
from afn_core.store import open_store
from afn_core.twin import initial_carry
from afn_core.world import DAYS, LIVE_FROM, SHADOW_FROM, TICKS, build_world, clock, day_date, tick_of

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
logging.getLogger("azure").setLevel(logging.WARNING)
log = logging.getLogger("afn.core")

REPO = Path(__file__).resolve().parents[min(3, len(Path(__file__).resolve().parents) - 1)]
EVIDENCE_DIR = Path(os.environ.get("AFN_EVIDENCE") or REPO / "evidence")


def _keys() -> dict[str, str]:
    keys = {"orchestrator": os.environ.get("AFN_KEY_ORCHESTRATOR", "dev-orchestrator"),
            "web": os.environ.get("AFN_KEY_WEB", "dev-web")}
    for a in AGENTS:
        keys[a] = os.environ.get(f"AFN_KEY_{a.upper()}", f"dev-{a}")
    return {v: k for k, v in keys.items()}


class State:
    def __init__(self) -> None:
        self.w = build_world()
        self.store = open_store()
        self.audit = Audit(self.store)
        self.controls: dict[str, Any] = {"kill_switch": False, "model_outage": False,
                                         "levels": dict(CEILING)}
        self.gateway = Gateway(self.audit, self.controls)
        self.run: Run | None = None
        self.task: asyncio.Task | None = None
        self.replay: dict | None = None
        self.changes: list[dict] = []
        self._files: dict[str, tuple[float, Any]] = {}

    def file(self, name: str) -> Any:
        f = EVIDENCE_DIR / name
        if not f.exists():
            return None
        m = f.stat().st_mtime
        cached = self._files.get(name)
        if cached is None or cached[0] != m:
            cached = (m, json.loads(f.read_text()))
            self._files[name] = cached
        return cached[1]

    @property
    def evidence(self) -> dict | None:
        return self.file("evidence.json")

    @evidence.setter
    def evidence(self, value) -> None:
        self._files.pop("evidence.json", None)


S = State()
KEYS = _keys()
app = FastAPI(title="AFN core", docs_url=None, redoc_url=None)


# ---------------------------------------------------------------- identity

class Caller(BaseModel):
    who: str
    user: str | None = None
    role: str = "viewer"


def caller(x_afn_key: Annotated[str | None, Header()] = None, x_afn_user: Annotated[str | None, Header()] = None,
           x_afn_role: Annotated[str | None, Header()] = None) -> Caller:
    who = KEYS.get(x_afn_key or "")
    if who is None:
        raise HTTPException(401, "unknown caller")
    return Caller(who=who, user=x_afn_user, role=x_afn_role or "viewer")


def orchestrator(c: Annotated[Caller, Depends(caller)]) -> Caller:
    if c.who != "orchestrator":
        raise HTTPException(403, "orchestrator only")
    return c


def web(c: Annotated[Caller, Depends(caller)]) -> Caller:
    if c.who != "web":
        raise HTTPException(403, "web only")
    return c


def operator(c: Annotated[Caller, Depends(web)]) -> Caller:
    if c.role != "operator":
        raise HTTPException(403, "operators only")
    return c


def current() -> Run:
    if S.run is None or S.run.sim is None:
        raise HTTPException(409, "no run")
    return S.run


def change(c: Caller, what: str, detail: dict) -> None:
    run = S.run
    lane = "afn"
    entry = S.audit.append(run.id if run else "none", lane, agent=None, tool="control", args=detail, verdict="executed",
                           rule=None, message=what, actor=c.user or "operator", actor_kind="person",
                           clock=clock(max(0, run.sim.tick)) if run and run.sim else None)
    S.changes.append(entry)
    if run and run.sim:
        run.add_feed(lane, None, "control", f"{c.user or 'An operator'}: {what}", ref=str(entry["seq"]),
                     severity="warn")


# ---------------------------------------------------------------- health

@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True, "store": S.store.kind, "run": S.run.id if S.run else None,
            "evidence": bool(S.evidence), "policies": len(POLICIES)}


# ---------------------------------------------------------------- agents app

@app.get("/work")
async def get_work(_: Annotated[Caller, Depends(orchestrator)], wait: float = 20) -> list[dict]:
    if S.run is None or S.run.sim is None:
        await asyncio.sleep(min(wait, 5))
        return []
    items = await S.run.next_work(None, min(wait, 25))
    return [i.model_dump() for i in items]


@app.get("/observe/{work_id}")
def observe(work_id: str, _: Annotated[Caller, Depends(orchestrator)]) -> dict:
    run = current()
    if work_id not in run.work:
        raise HTTPException(404, "unknown work")
    return run.observe(work_id)


@app.post("/work/{work_id}/done")
def done(work_id: str, _: Annotated[Caller, Depends(orchestrator)], body: dict = Body(...)) -> dict:
    run = current()
    rec = DecisionRecord.model_validate(body["decision"]) if body.get("decision") else None
    run.complete(work_id, rec, body.get("error"))
    return {"ok": True}


@app.post("/tools/{name}")
def tool(name: str, req: ToolRequest, c: Annotated[Caller, Depends(caller)]) -> dict:
    if c.who not in AGENTS:
        raise HTTPException(403, "agents only")
    run = current()
    if run.id != req.run_id:
        raise HTTPException(409, "stale run")
    return S.gateway.call(run, c.who, name, req).model_dump()


@app.get("/controls/agents")
def controls_for_agents(_: Annotated[Caller, Depends(caller)]) -> dict:
    return {"kill_switch": S.controls["kill_switch"], "model_outage": S.controls["model_outage"]}


# ---------------------------------------------------------------- what the screens read

def replay_tick() -> int:
    rp = S.replay
    if rp is None:
        return TICKS
    return rp["cursor"]


@app.get("/world")
def world(_: Annotated[Caller, Depends(web)]) -> dict:
    w = S.w
    return {"towns": [t.__dict__ for t in w.towns.values()],
            "outlets": [{"id": o.id, "name": o.name, "owner": o.owner, "gender": o.gender, "town": o.town,
                         "lon": round(o.lon, 4), "lat": round(o.lat, 4), "type": o.type, "capital": o.capital,
                         "language": o.language} for o in w.outlets],
            "supers": [s.__dict__ for s in w.supers.values()], "vans": [v.__dict__ for v in w.vans.values()],
            "calendar": {"days": DAYS, "shadow_from": SHADOW_FROM, "live_from": LIVE_FROM,
                         "first": day_date(1).isoformat(), "last": day_date(DAYS).isoformat()},
            "levels": CEILING, "speeds": list(SPEEDS), "cues": cues.CUES}


@app.get("/state")
def state(_: Annotated[Caller, Depends(web)]) -> dict:
    if S.replay:
        rp = S.replay
        return {"mode": "replay", "run": rp["run"], "tick": rp["cursor"], "speed": rp["speed"],
                "paused": rp["paused"], "controls": S.controls}
    run = S.run
    if run is None:
        return {"mode": "idle", "controls": S.controls, "evidence": bool(S.evidence)}
    return {"mode": run.kind, "run": run.summary(), "tick": run.sim.tick if run.sim else -1, "speed": run.speed,
            "paused": not run.paused.is_set(), "pause_at": run.pause_at, "controls": S.controls,
            "queue": run.queue.qsize(), "open_work": len(run.open_items)}


@app.get("/frames")
def frames(_: Annotated[Caller, Depends(web)], after: int = -1) -> dict:
    if S.replay:
        rp = S.replay
        fr = [f for f in rp["frames"] if after < f["tick"] <= rp["cursor"]]
        return {"run_id": rp["run"]["id"], "mode": "replay", "frames": fr}
    run = S.run
    if run is None:
        return {"run_id": None, "mode": "idle", "frames": []}
    fr = [f for f in run.frames if f["tick"] > after and f["day"] == (run.sim.date.isoformat() if run.sim else "")]
    if run.kind == "evidence":
        fr = run.frames[-1:] if run.frames else []
    return {"run_id": run.id, "mode": run.kind, "frames": fr}


def _docs(kind: str) -> list[dict]:
    if S.replay:
        t = replay_tick()
        out = [d for d in S.replay["docs"].get(kind, []) if d.get("tick", 0) <= t]
        if kind == "decision":
            out = [d | {"actions": [a for a in d.get("actions", []) if a.get("tick", 0) <= t]} for d in out]
        return out
    run = S.run
    if run is None or run.sim is None:
        return []
    lane = run.sim.lanes.get("afn")
    if kind == "decision":
        return [d for d in run.decisions.values() if not d.get("stub") and d.get("lane") == "afn"]
    if kind == "approval":
        return [a for a in run.approvals.values() if a.get("lane") == "afn"]
    if lane is None:
        return []
    if kind == "case":
        return list(lane.cases.values())
    if kind == "conversation":
        return list(lane.conversations.values())
    if kind == "report":
        return list(lane.reports.values())
    if kind == "application":
        return [a for a in lane.carry.apps.values() if a.get("day") == run.sim.n or a["status"] in
                ("received", "escalated", "waiting_info") or (a.get("decided_h") or -1e9) >=
                (run.sim.n - 1) * 24]
    return []


@app.get("/decisions")
def decisions(_: Annotated[Caller, Depends(web)], agent: str | None = None, limit: int = 40) -> list[dict]:
    ds = [d for d in _docs("decision") if agent in (None, d["agent"])]
    ds.sort(key=lambda d: (d.get("tick", 0), d["id"]), reverse=True)
    return ds[:limit]


@app.get("/decisions/{decision_id}")
def decision(decision_id: str, _: Annotated[Caller, Depends(web)]) -> dict:
    for d in _docs("decision"):
        if d["id"] == decision_id:
            return d
    d = S.store.doc("decision", decision_id)
    if d is None:
        raise HTTPException(404, "unknown decision")
    return d


@app.get("/cases")
def cases(_: Annotated[Caller, Depends(web)]) -> list[dict]:
    run = S.run
    out = []
    for c in _docs("case"):
        c = dict(c)
        if run and run.sim and not S.replay:
            c = run.case_view(run.sim.lanes["afn"], c)
        ap = c.get("approval")
        if S.replay and ap and (ap.get("decided_tick") or 0) > replay_tick():
            c["approval"] = ap | {"status": "pending", "decided_by": None, "outcome": None}
            c["suspended"] = []
        out.append(c)
    return out


@app.get("/conversations")
def conversations(_: Annotated[Caller, Depends(web)]) -> list[dict]:
    return sorted(_docs("conversation"), key=lambda c: c["tick"], reverse=True)


@app.get("/applications")
def applications(_: Annotated[Caller, Depends(web)]) -> list[dict]:
    return sorted(_docs("application"), key=lambda a: a.get("arrived_h", 0), reverse=True)


@app.get("/reports")
def reports(_: Annotated[Caller, Depends(web)]) -> list[dict]:
    return _docs("report")


@app.get("/approvals")
def approvals(_: Annotated[Caller, Depends(web)], status: str | None = None) -> list[dict]:
    return [a for a in _docs("approval") if status in (None, a["status"])]


@app.post("/approvals/{approval_id}")
def decide(approval_id: str, c: Annotated[Caller, Depends(operator)], body: dict = Body(...)) -> dict:
    run = current()
    a = run.approvals.get(approval_id)
    if a is None or a["status"] != "pending":
        raise HTTPException(409, "not pending")
    decision = body.get("decision")
    if decision not in ("approve", "reject"):
        raise HTTPException(422, "approve or reject")
    S.gateway.decide_approval(run, a, decision, c.user or "operator", "person", body.get("note", ""))
    run._mark("approval", a)
    return a


@app.get("/evidence")
def evidence(_: Annotated[Caller, Depends(web)]) -> dict:
    if not S.evidence:
        return {"available": False}
    return {"available": True} | {k: v for k, v in S.evidence.items() if k != "featured"}


@app.get("/evals")
def evals(_: Annotated[Caller, Depends(web)]) -> dict:
    data = S.file("evals.json")
    return {"available": False} if not data else {"available": True} | data


def _replay_audit() -> list[dict]:
    rp = S.replay
    now = rp["frames"][rp["cursor"]]["clock"] if rp["frames"] and rp["cursor"] >= 0 else ""
    return [e for e in rp["audit"] if (e.get("clock") or "") <= now]


@app.get("/audit")
def audit(_: Annotated[Caller, Depends(web)], limit: int = 30) -> list[dict]:
    if S.replay and S.replay["audit"]:
        return list(reversed([e for e in _replay_audit() if e.get("lane") == "afn"][-limit:]))
    S.audit.flush()
    tail = S.audit.seq
    return list(reversed(S.store.audit(max(0, tail - limit), limit)))


@app.get("/audit/verify")
def audit_verify(_: Annotated[Caller, Depends(web)]) -> dict:
    if S.replay and S.replay["audit"]:
        entries = _replay_audit()
        prev, broken = (entries[0]["prev"] if entries else GENESIS), None
        for e in entries:
            if e["prev"] != prev or entry_hash(prev, e) != e["hash"]:
                broken = e["seq"]
                break
            prev = e["hash"]
        return {"entries": len(entries), "ok": broken is None, "broken_at": broken, "head": prev, "recorded": True}
    return S.audit.verify() | {"ledger": S.store.ledger()}


@app.get("/trust")
def trust(_: Annotated[Caller, Depends(web)]) -> dict:
    run = S.run
    out: dict[str, Any] = {"gateway": dict(S.gateway.stats), "rules": dict(S.gateway.rules),
                           "controls": S.controls, "changes": S.changes[-10:]}
    if run and run.sim:
        out["agents"] = run.agent_stats
        out["model_cost"] = round(run.model_cost, 4)
        out["lanes"] = {lid: lane.metrics() | {"kyc_hours": None} for lid, lane in run.sim.lanes.items()}
    return out


# ---------------------------------------------------------------- operator controls

@app.get("/controls")
def get_controls(_: Annotated[Caller, Depends(web)]) -> dict:
    return S.controls


@app.post("/controls")
def set_controls(c: Annotated[Caller, Depends(operator)], body: dict = Body(...)) -> dict:
    for k in ("kill_switch", "model_outage"):
        if k in body and bool(body[k]) != S.controls[k]:
            S.controls[k] = bool(body[k])
            label = {"kill_switch": "kill switch", "model_outage": "model outage drill"}[k]
            change(c, f"{label} {'on' if S.controls[k] else 'off'}", {k: S.controls[k]})
    for a, lv in (body.get("levels") or {}).items():
        if a in CEILING:
            lv = max(0, min(CEILING[a], int(lv)))
            if lv != S.controls["levels"][a]:
                S.controls["levels"][a] = lv
                change(c, f"{a} agent set to L{lv}", {"agent": a, "level": lv})
    return S.controls


async def _run_live(run: Run, n: int) -> None:
    try:
        run.status = "running"
        await run.run_day(n, batch=False, phase_override="live")
        run.status = "finished"
    except Exception:
        log.exception("live run failed")
        run.status = "failed"
    finally:
        S.store.save_run(run.summary())


async def _run_evidence(run: Run, first: int, last: int) -> None:
    try:
        run.status = "running"
        for n in range(first, last + 1):
            if run.stop_flag:
                break
            s = await run.run_day(n, batch=True)
            log.info("evidence day %s %s %s", n, s["phase"],
                     {k: (v["failed"], round(v["fraud_loss"]), v["contacts"]) for k, v in s["lanes"].items()})
        run.status = "finished" if not run.stop_flag else "stopped"
        S.evidence = export_evidence(run)
    except Exception:
        log.exception("evidence run failed")
        run.status = "failed"
    finally:
        S.store.save_run(run.summary())


def _stop_current() -> None:
    S.replay = None
    S.gateway.stats = {k: 0 for k in S.gateway.stats}
    S.gateway.rules = {}
    if S.run is not None:
        S.run.stop_flag = True
        S.run.paused.set()


@app.post("/run/start")
async def run_start(c: Annotated[Caller, Depends(operator)], body: dict = Body(default={})) -> dict:
    _stop_current()
    if S.task:
        await asyncio.sleep(0.3)
    n = int(body.get("day", DAYS))
    rid = f"LIVE-{time.strftime('%m%d-%H%M%S')}"
    run = Run(rid, "live", S.w, live_lanes(), S.gateway, S.audit, S.store, S.controls, seed=int(body.get("seed", 7)))
    run.carries = steady_carries(S.w, n, run.lanes)
    run.speed = body.get("speed", "1x")
    if body.get("until"):
        run.pause_at = tick_of(body["until"])
        run.speed = "max"
    S.run = run
    S.task = asyncio.create_task(_run_live(run, n))
    change(c, f"started a live run of {day_date(n).strftime('%a %d %b')}", {"run": rid, "day": n})
    return run.summary()


@app.post("/run/evidence")
async def run_evidence(c: Annotated[Caller, Depends(operator)], body: dict = Body(default={})) -> dict:
    _stop_current()
    first, last = int(body.get("first", 1)), int(body.get("last", DAYS))
    rid = f"EVIDENCE-{time.strftime('%m%d-%H%M%S')}"
    run = Run(rid, "evidence", S.w, evidence_lanes(bool(body.get("rules_lane", True))), S.gateway, S.audit, S.store,
              S.controls, seed=int(body.get("seed", 7)))
    run.carries = {cfg.id: initial_carry(S.w, first) for cfg in run.lanes}
    S.run = run
    S.task = asyncio.create_task(_run_evidence(run, first, last))
    change(c, f"started the evidence run, days {first}–{last}", {"run": rid})
    return run.summary()


@app.post("/run/{action}")
async def run_action(action: str, c: Annotated[Caller, Depends(operator)], body: dict = Body(default={})) -> dict:
    if S.replay and action in ("pause", "resume", "speed", "stop"):
        rp = S.replay
        if action == "pause":
            rp["paused"] = True
        elif action == "resume":
            rp["paused"] = False
        elif action == "speed":
            rp["speed"] = body.get("speed", "1x")
        else:
            S.replay = None
        return {"ok": True}
    run = current()
    if action == "pause":
        run.paused.clear()
    elif action == "resume":
        run.paused.set()
    elif action == "speed":
        run.speed = body.get("speed", "1x") if body.get("speed") in SPEEDS else "1x"
    elif action == "until":
        run.pause_at = tick_of(body["clock"])
        run.speed = "max"
        run.paused.set()
    elif action == "stop":
        run.stop_flag = True
        run.paused.set()
    else:
        raise HTTPException(404, "unknown action")
    return run.summary()


@app.post("/cue/{name}")
def cue(name: str, c: Annotated[Caller, Depends(operator)], body: dict = Body(default={})) -> dict:
    run = current()
    if run.kind != "live":
        raise HTTPException(409, "cues work in live runs")
    try:
        text = cues.apply(run, name, body)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    run.add_feed("afn", None, "cue", text, severity="info")
    return {"ok": True, "text": text}


@app.post("/replay")
async def replay(c: Annotated[Caller, Depends(operator)], body: dict = Body(default={})) -> dict:
    _stop_current()
    src = body.get("run_id", "evidence")
    if src == "evidence":
        f = EVIDENCE_DIR / "featured.json.gz"
        if not f.exists():
            raise HTTPException(404, "no recorded day")
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            data = _one_day(json.load(fh))
    else:
        run = S.store.run(src)
        if run is None:
            raise HTTPException(404, "unknown run")
        data = {"run": run, "frames": S.store.frames(src),
                "docs": {k: S.store.docs(src, k) for k in ("decision", "approval", "case", "conversation",
                                                            "report", "application")}}
    S.replay = {"run": data["run"], "frames": data["frames"], "docs": data["docs"], "audit": data.get("audit", []),
                "cursor": -1, "speed": body.get("speed", "1x"), "paused": False}
    S.task = asyncio.create_task(_play())
    return {"ok": True, "frames": len(data["frames"])}


def _one_day(data: dict) -> dict:
    docs = data["docs"]
    day = data["frames"][-1]["day"] if data["frames"] else None
    docs["approval"] = [a for a in docs.get("approval", []) if a.get("lane", "afn") == "afn" and a.get("day", day) == day]
    mine = {a["id"] for a in docs["approval"]}
    decisions = sorted((d for d in docs.get("decision", []) if d.get("lane", "afn") == "afn"),
                       key=lambda d: d.get("done_tick", d["tick"]))
    reads = data["frames"][0]["gateway"].get("reads", 0) if data["frames"] else 0
    for f in data["frames"]:
        done = [d for d in decisions if d.get("done_tick", d["tick"]) <= f["tick"]]
        for agent, st in f["agents"].items():
            own = [d for d in done if d["agent"] == agent]
            st.update(decisions=len(own), model_decisions=sum(1 for d in own if d.get("brain") == "foundry"),
                      fallbacks=sum(1 for d in own if d.get("fallback_reason")),
                      cost=round(sum(d.get("cost_usd", 0) for d in own), 4))
        verdicts = [a["verdict"] for d in done for a in d.get("actions", []) if a.get("tick", 0) <= f["tick"]]
        f["gateway"] = {**{v: verdicts.count(v) for v in ("executed", "pending", "refused", "shadow")},
                        "reads": f["gateway"].get("reads", 0) - reads}
        f["model_cost"] = round(sum(d.get("cost_usd", 0) for d in done), 4)
        f["approvals"] = [a for a in f.get("approvals", []) if a["id"] in mine]
    seen = {s["id"]: s for d in decisions if d["agent"] == "fraud" for s in d["saw"].get("signals", [])}
    for c in docs.get("case", []):
        sigs = c.get("signals") or [{"id": i, "outlet": seen[i]["outlet"], "kind": seen[i].get("kind"),
                                     "text": seen[i]["what"], "clock": seen[i]["at"]}
                                    for i in c["evidence"] + c["new_signals"] if i in seen]
        c["signals"] = [x for x in sigs if x["outlet"] in c["outlets"]]
        c.setdefault("flows", [])
        c["approval"] = next((a for a in docs["approval"] if a["tool"] == "request_suspension"
                              and a["args"].get("case_id") == c["id"]), None)
    return data


async def _play() -> None:
    rp = S.replay
    while S.replay is rp and rp["cursor"] < len(rp["frames"]) - 1:
        if not rp["paused"]:
            rp["cursor"] += 1
        await asyncio.sleep(SPEEDS.get(rp["speed"], 2.0) or 0.05)


@app.get("/runs")
def runs(_: Annotated[Caller, Depends(web)]) -> list[dict]:
    return [{k: r.get(k) for k in ("id", "kind", "created", "status", "day", "tick")} for r in S.store.runs()][:20]


# ---------------------------------------------------------------- evidence export

def export_evidence(run: Run) -> dict:
    days = run.days
    lanes = [c.id for c in run.lanes]
    out = {"run_id": run.id, "created": run.created, "seed": run.seed, "lanes": lanes,
           "calendar": {"days": DAYS, "shadow_from": SHADOW_FROM, "live_from": LIVE_FROM},
           "days": [{"n": d["n"], "date": d["date"], "phase": d["phase"], "payday": d["payday"],
                     "lanes": {lid: {k: v for k, v in m.items() if k not in ("kyc_hours",)} |
                               {"kyc_hours": m.get("kyc_hours", [])} for lid, m in d["lanes"].items()}}
                    for d in days],
           "kpis": {lid: kpis(days, lid) for lid in lanes},
           "gateway": dict(run.gateway.stats), "rules": dict(run.gateway.rules),
           "agents": run.agent_stats, "model_cost": round(run.model_cost, 4),
           "audit": run.audit.verify()}
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    (EVIDENCE_DIR / "evidence.json").write_text(json.dumps(out, indent=1, default=str))
    frames = [f | {"lanes": {k: v for k, v in f["lanes"].items() if k in ("baseline", "afn")}} for f in run.frames]
    feat = {"run": {"id": run.id + "-featured", "kind": "replay", "day": days[-1]["date"] if days else None},
            "frames": frames,
            "docs": {k: S.store.docs(run.id, k) for k in ("decision", "approval", "case", "conversation", "report")}}
    feat["docs"]["decision"] = [d for d in feat["docs"]["decision"] if d.get("lane") == "afn" and
                                d.get("payload_day", d.get("day")) in (None, days[-1]["date"] if days else None)]
    feat["audit"] = [e for e in S.store.audit(0, 10 ** 7) if e.get("run_id") == run.id and
                     e.get("day") == (days[-1]["date"] if days else None)]
    with gzip.open(EVIDENCE_DIR / "featured.json.gz", "wt", encoding="utf-8") as f:
        json.dump(feat, f, default=str, separators=(",", ":"))
    return out
