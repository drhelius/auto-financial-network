"""In-process fakes for the agents tests: a fake core (FastAPI app over httpx ASGITransport) with a small gateway,
and a fake Responses client. No network."""

import json
import re
from datetime import date as Date
from types import SimpleNamespace
from typing import Any

import httpx
from afn_shared.auth import Caller, require_caller
from afn_shared.models import (
    Contact,
    Control,
    DecisionRecord,
    DueWork,
    Injection,
    LiveStatus,
    Message,
    TickResult,
    ToolRequest,
    ToolResponse,
    sim_time,
)
from afn_shared.tools import TOOLS
from fastapi import Depends, FastAPI, HTTPException
from pydantic import ValidationError

DAY = Date(2026, 3, 2)
KEYS = {"AFN_KEY_WEB": "web-test-key", **{f"AFN_KEY_{a.upper()}": f"{a}-test-key"
                                          for a in ("liquidity", "fraud", "kyc", "support", "reporting")}}

PLACEHOLDER = re.compile(r"\{\{fig:([A-Za-z0-9_.:-]+)\}\}")
POLICY = re.compile(r"\b[A-Z]{2,4}-\d+(?:\.\d+)?\b")

RISK = [
    {"outlet_id": "OUT-001", "town_id": "T-NBO", "tier": "urban", "efloat_usd": 40, "cash_usd": 900,
     "efloat_capacity_usd": 2000, "cash_capacity_usd": 2000, "shortage": "efloat", "ticks_to_floatout": 3,
     "forecast": [40, 20, 5, 0], "fraud_flag": False, "options": [
         {"option_id": "OPT-1", "kind": "transfer", "source": "SA-NBO", "amount_usd": 400, "eta_ticks": 0,
          "cost_usd": 0.8},
         {"option_id": "OPT-2", "kind": "van", "source": "VAN-1", "amount_usd": 1500, "eta_ticks": 4, "cost_usd": 12},
         {"option_id": "OPT-3", "kind": "transfer", "source": "SA-MBA", "amount_usd": 400, "eta_ticks": 0,
          "cost_usd": 0.5, "feasible": False, "note": "reserve floor"}]},
    {"outlet_id": "OUT-002", "town_id": "T-NBO", "tier": "urban", "efloat_usd": 30, "cash_usd": 900,
     "efloat_capacity_usd": 2000, "cash_capacity_usd": 2000, "shortage": "efloat", "ticks_to_floatout": 2,
     "forecast": [30, 10, 0], "fraud_flag": True, "options": [
         {"option_id": "OPT-4", "kind": "transfer", "source": "SA-NBO", "amount_usd": 400, "eta_ticks": 0,
          "cost_usd": 0.8}]},
]
NETWORK = {"super_agents": [{"super_agent_id": "SA-NBO", "reserve_usd": 50000, "floor_usd": 10000, "available": True}],
           "vans": [{"van_id": "VAN-1", "state": "idle", "available_at_tick": 0, "lat": -1.29, "lon": 36.82}],
           "network_outages": [], "budget_remaining_usd": 500}
ALERTS = [
    {"alert_id": "AL-1", "tick": 0, "outlet_id": "OUT-010", "kind": "sim_swap", "score": 0.9,
     "text": "SIM swap then large cash-out"},
    {"alert_id": "AL-2", "tick": 0, "outlet_id": "OUT-020", "kind": "structuring", "score": 0.6,
     "text": "Several large withdrawals at a busy outlet"},
]
RING_READS = {
    "get_related_outlets": {"outlet_id": "OUT-010", "related": [{"outlet_id": "OUT-011"}, {"outlet_id": "OUT-012"}],
                            "evidence": [{"evidence_id": "EV-1", "kind": "circular_flow", "text": "circular transfers",
                                          "outlets": ["OUT-010", "OUT-011", "OUT-012"]}]},
    "get_shared_beneficiaries": {"shared_beneficiaries": [{"beneficiary": "B-77", "outlets": ["OUT-010", "OUT-011"]}],
                                 "evidence": [{"evidence_id": "EV-2", "kind": "shared_beneficiary", "text": "B-77",
                                               "outlets": ["OUT-010", "OUT-011"]}]},
    "get_sim_device_history": {"sim_swaps": [{"tick": 0}], "evidence": [
        {"evidence_id": "EV-3", "kind": "sim_swap", "text": "swap then cash-out", "outlets": ["OUT-010"]}]},
    "get_onboarding_record": {"onboarded": "2025-01-01", "links": []},
}
DECOY_READS = {
    "get_related_outlets": {"outlet_id": "OUT-020", "related": []},
    "get_shared_beneficiaries": {"shared_beneficiaries": []},
    "get_sim_device_history": {"sim_swaps": []},
    "get_onboarding_record": {"onboarded": "2023-05-01", "links": []},
}


def _app(app_id: str, consent: bool, **checks: str) -> dict[str, Any]:
    base = {"id": "pass", "sanctions": "pass", "duplicate": "pass", "consent": "pass" if consent else "fail"}
    base.update(checks)
    return {"application_id": app_id, "date": DAY.isoformat(), "received_tick": 0, "applicant_name": "Jane Doe",
            "town_id": "T-NBO", "national_id": "ID-***1", "phone": "+254 7** *** 123", "consent": consent,
            "checks": {k: {"status": v, "detail": "consent missing" if k == "consent" and v == "fail" else ""}
                       for k, v in base.items()}}


APPLICATIONS = [_app("APP-001", True), _app("APP-002", True, sanctions="warn"), _app("APP-003", False)]
CONTACTS = [{"contact_id": "C-001", "date": DAY.isoformat(), "tick": 0, "outlet_id": "OUT-030", "channel": "ussd",
             "intent": "out_of_cash", "messages": [{"role": "outlet", "text": "I am out of cash, please help",
                                                     "tick": 0}]}]
FIGURES = [
    {"figure_id": "tx_count", "label": "Transactions", "value": 1200, "unit": "count", "source": "sum of tx"},
    {"figure_id": "tx_count_prev", "label": "Transactions (previous week)", "value": 1100, "unit": "count",
     "source": "sum of tx"},
    {"figure_id": "floatouts", "label": "Float-outs", "value": 4, "unit": "count", "source": "count"},
]

SUPPORT_OUTLET_TOOLS = {"get_float", "get_commission", "get_device_status", "request_liquidity", "report_scam",
                        "open_ticket", "handoff_human"}


def default_script() -> dict[int, DueWork]:
    return {
        0: DueWork(liquidity=True, fraud_alerts=["AL-1", "AL-2"], kyc_applications=["APP-001", "APP-002", "APP-003"],
                   support_contacts=["C-001"]),
        1: DueWork(reports=["daily_return"], attacks=[Injection(type="attack", outlets=["OUT-030", "OUT-031"])]),
    }


class FakeCore:
    def __init__(self, ticks: int = 3, script: dict[int, DueWork] | None = None, pace_seconds: float = 0):
        self.ticks = ticks
        self.script = default_script() if script is None else script
        self.day: Date | None = None
        self.kind: str | None = None
        self.pacing: str | None = None
        self.status: str | None = None
        self.tick = -1
        self.control = Control(pace_seconds=pace_seconds)
        self.opened: list[dict] = []
        self.closed = 0
        self.decisions: list[DecisionRecord] = []
        self.calls: list[tuple[str, str, ToolRequest, ToolResponse]] = []
        self.contacts: dict[str, Contact] = {c["contact_id"]: Contact.model_validate(c) for c in CONTACTS}
        self.watch: set[str] = {"OUT-002"}
        self.idem: dict[str, ToolResponse] = {}
        self.cases = 0
        self.app = self._build()

    @property
    def transport(self) -> httpx.AsyncBaseTransport:
        return httpx.ASGITransport(app=self.app)

    def by_agent(self, agent: str, role: str | None = None) -> list[DecisionRecord]:
        return [d for d in self.decisions if d.agent == agent and (role is None or d.role == role)]

    # ------------------------------------------------------------ gateway
    def gateway(self, caller: str, tool: str, req: ToolRequest) -> ToolResponse:
        if req.idempotency_key in self.idem:
            return self.idem[req.idempotency_key]
        spec = TOOLS.get(tool)
        if spec is None:
            return ToolResponse(verdict="denied", rule_id="NOT_FOUND", message="unknown tool")
        if caller not in spec.agents:
            return ToolResponse(verdict="denied", rule_id="SCOPE_TOOL", message="tool not allowed")
        try:
            args = spec.args.model_validate(req.args).model_dump()
        except ValidationError:
            return ToolResponse(verdict="denied", rule_id="SCHEMA_INVALID", message="bad arguments")
        if tool in SUPPORT_OUTLET_TOOLS:
            contact = self.contacts.get(req.context_ref or "")
            if contact is None or contact.outlet_id != args.get("outlet_id"):
                return ToolResponse(verdict="denied", rule_id="SCOPE_SESSION_OUTLET", message="session outlet")
        resp = self._handle(tool, args) if spec.kind == "act" else ToolResponse(verdict="read",
                                                                               result=self._read(tool, args))
        if spec.kind == "act":
            self.idem[req.idempotency_key] = resp
        return resp

    def _handle(self, tool: str, a: dict[str, Any]) -> ToolResponse:
        ok = ToolResponse(verdict="executed", message="done")
        if tool == "transfer_float":
            if a["amount_usd"] > 5000:
                return ToolResponse(verdict="denied", rule_id="LIMIT_TRANSFER_MAX", message="above max")
            if a["outlet_id"] in self.watch:
                return ToolResponse(verdict="denied", rule_id="FRAUD_HOLD", message="hold")
            if a["amount_usd"] > 500:
                return ToolResponse(verdict="pending_approval", rule_id="LIMIT_TRANSFER_APPROVAL", approval_id="AP-1")
            return ok
        if tool == "dispatch_van" and a["outlet_id"] in self.watch:
            return ToolResponse(verdict="denied", rule_id="FRAUD_HOLD", message="hold")
        if tool == "open_case":
            self.cases += 1
            return ToolResponse(verdict="executed", result={"case_id": f"CASE-{self.cases}"})
        if tool == "place_watch":
            self.watch.add(a["outlet_id"])
            return ok
        if tool == "request_suspension_approval":
            if len(a["evidence_ids"]) < 2:
                return ToolResponse(verdict="denied", rule_id="EVIDENCE_REQUIRED", message="evidence")
            return ToolResponse(verdict="pending_approval", approval_id="AP-SUS-1")
        if tool == "approve_outlet":
            app = next((x for x in APPLICATIONS if x["application_id"] == a["application_id"]), None)
            if app is None or any(c["status"] != "pass" for c in app["checks"].values()):
                return ToolResponse(verdict="denied", rule_id="KYC_CHECKS_INCOMPLETE", message="checks")
            return ok
        if tool == "save_draft":
            known = {f["figure_id"] for f in FIGURES}
            texts = [a["title"]] + [s["heading"] + " " + s["text"] for s in a["sections"]]
            for t in texts:
                if any(f not in known for f in PLACEHOLDER.findall(t)) or re.search(
                        r"\d", POLICY.sub("", PLACEHOLDER.sub("", t))):
                    return ToolResponse(verdict="denied", rule_id="REPORT_UNVERIFIED", message="unverified")
            return ToolResponse(verdict="executed", result={"report_id": "RPT-1"})
        return ok

    def _read(self, tool: str, a: dict[str, Any]) -> dict[str, Any]:
        if tool == "get_alert":
            return next((x for x in ALERTS if x["alert_id"] == a["alert_id"]), {})
        if tool in RING_READS:
            outlet = a.get("outlet_id") or (a.get("outlet_ids") or [""])[0]
            return RING_READS[tool] if outlet == "OUT-010" else DECOY_READS[tool]
        if tool == "check_fraud_risk":
            return {"outlet_id": a["outlet_id"], "on_watch": a["outlet_id"] in self.watch}
        if tool in ("verify_id", "screen_sanctions", "check_duplicate", "check_consent"):
            name = {"verify_id": "id", "screen_sanctions": "sanctions", "check_duplicate": "duplicate",
                    "check_consent": "consent"}[tool]
            app = next(x for x in APPLICATIONS if x["application_id"] == a["application_id"])
            return app["checks"][name]
        if tool == "get_float":
            return {"outlet_id": a["outlet_id"], "efloat_usd": 1250.0, "cash_usd": 830.0}
        if tool == "get_report_data":
            return {"kind": a["kind"], "figures": FIGURES, "context": {"note": "payday surge"}}
        if tool == "get_options":
            return next((r for r in RISK if r["outlet_id"] == a["outlet_id"]), {})
        return {"outlet_id": a.get("outlet_id")}

    # ------------------------------------------------------------ app
    def _build(self) -> FastAPI:
        app = FastAPI()
        core = self

        def agent(c: Caller = Depends(require_caller)) -> Caller:
            if c.kind != "agent":
                raise HTTPException(403, "agent key required")
            return c

        def web(c: Caller = Depends(require_caller)) -> Caller:
            if c.kind != "web":
                raise HTTPException(403, "web key required")
            return c

        @app.post("/days")
        def open_day(body: dict, _: Caller = Depends(agent)) -> dict:
            if core.status in ("open", "awaiting_approval"):
                raise HTTPException(409, "a day is already open")
            core.opened.append(body)
            core.day, core.kind, core.pacing, core.status, core.tick = DAY, body["kind"], body["pacing"], "open", -1
            return {"date": DAY.isoformat(), "kind": body["kind"], "status": "open"}

        @app.post("/days/{day}/tick")
        def tick(day: str, _: Caller = Depends(agent)) -> TickResult:
            if core.status != "open":
                raise HTTPException(409, "DAY_NOT_OPEN")
            core.tick += 1
            done = core.tick >= core.ticks - 1
            return TickResult(date=DAY, tick=core.tick, sim_time=sim_time(core.tick), done=done, status="open",
                              due=core.script.get(core.tick, DueWork()))

        @app.post("/days/{day}/close")
        def close(day: str, _: Caller = Depends(agent)) -> dict:
            core.closed += 1
            core.status = "closed"
            return {"date": day, "status": "closed"}

        @app.get("/live")
        def live(_: Caller = Depends(web)) -> LiveStatus:
            return LiveStatus(date=core.day, kind=core.kind, status=core.status, pacing=core.pacing,
                              tick=max(core.tick, 0), paused=core.control.paused,
                              pace_seconds=core.control.pace_seconds)

        @app.get("/control")
        def control(_: Caller = Depends(web)) -> Control:
            return core.control

        @app.get("/world")
        def world(_: Caller = Depends(require_caller)) -> dict:
            return {"outlets": [{"outlet_id": "OUT-030", "super_agent_id": "SA-NBO"},
                                {"outlet_id": "OUT-031", "super_agent_id": "SA-NBO"}]}

        @app.get("/days/{day}/observe/{name}/{view}")
        def observe(day: str, name: str, view: str, c: Caller = Depends(agent)) -> Any:
            if c.name != name:
                raise HTTPException(403, "scope")
            return {("liquidity", "risk"): RISK, ("liquidity", "network"): NETWORK, ("fraud", "alerts"): ALERTS,
                    ("kyc", "pending"): APPLICATIONS, ("support", "contacts"): CONTACTS}.get((name, view), [])

        @app.post("/days/{day}/tools/{tool}")
        def tools(day: str, tool: str, req: ToolRequest, c: Caller = Depends(agent)) -> ToolResponse:
            resp = core.gateway(c.name, tool, req)
            core.calls.append((c.name, tool, req, resp))
            return resp

        @app.post("/days/{day}/decisions")
        def decisions(day: str, rec: DecisionRecord, c: Caller = Depends(agent)) -> dict:
            if c.name != rec.agent:
                raise HTTPException(403, "decision agent mismatch")
            core.decisions.append(rec)
            return {"ok": True}

        @app.post("/contacts")
        def contacts(body: dict, c: Caller = Depends(agent)) -> Contact:
            if c.name != "support":
                raise HTTPException(403, "support only")
            cid = f"C-CHAT-{len(core.contacts) + 1}"
            contact = Contact(contact_id=cid, date=core.day or DAY, tick=max(core.tick, 0), outlet_id=body["outlet_id"],
                              channel="chat", intent="chat",
                              messages=[Message(role="outlet", text=body["message"], tick=max(core.tick, 0))])
            core.contacts[cid] = contact
            return contact

        return app


# ---------------------------------------------------------------- fake Responses client
def fcall(name: str, args: dict[str, Any], call_id: str = "call-1") -> SimpleNamespace:
    return SimpleNamespace(type="function_call", name=name, arguments=json.dumps(args), call_id=call_id)


def reply(text: str | dict, rid: str = "resp-x", tokens: tuple[int, int] = (100, 20)) -> SimpleNamespace:
    body = text if isinstance(text, str) else json.dumps(text)
    return SimpleNamespace(id=rid, output=[], output_text=body,
                           usage=SimpleNamespace(input_tokens=tokens[0], output_tokens=tokens[1],
                                                 input_tokens_details=SimpleNamespace(cached_tokens=0)))


def calls(*items: SimpleNamespace, rid: str = "resp-call") -> SimpleNamespace:
    r = reply("", rid)
    r.output = list(items)
    return r


class FakeResponses:
    """`handler(kwargs, n)` returns a response object or raises; every call's kwargs are kept."""

    def __init__(self, handler):
        self.handler = handler
        self.requests: list[dict[str, Any]] = []
        self.responses = self

    def with_options(self, **_: Any) -> "FakeResponses":
        return self

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        result = self.handler(kwargs, len(self.requests))
        if hasattr(result, "__await__"):
            result = await result
        return result
