"""Policy Gateway: the only write path for agents.

Order: kill switch, identity and scope (incl. support session binding), schema, idempotency (replays return the
original result), hard rules, rollout phase, autonomy level, approval rules, execute, audit. Every non-read verdict and
every denial is audited; denials and executions emit events.
"""

import time
from contextlib import nullcontext

from afn_shared.models import sim_time
from afn_shared.tools import RULES, TOOLS, TRANSFER_AUTO_MAX_USD, TRANSFER_MAX_USD
from pydantic import ValidationError

from afn_core import config as C
from afn_core import reports as R
from afn_core.views import alert_view, fraud_flag, options, risk_outlets

EFFECT_TOOLS = {"transfer_float", "dispatch_van", "approve_outlet"}  # need approval at autonomy L2
OUTLET_SCOPED = {"get_float", "get_commission", "get_device_status", "request_liquidity", "report_scam",
                 "open_ticket", "handoff_human"}


class NotFound(Exception):
    pass


def _resp(verdict: str, rule_id: str | None = None, message: str = "", result: dict | None = None,
          approval_id: str | None = None) -> dict:
    return {"verdict": verdict, "rule_id": rule_id, "message": message or (RULES.get(rule_id, "") if rule_id else ""),
            "result": result or {}, "approval_id": approval_id}


class Gateway:
    def __init__(self, svc):
        self.svc = svc

    # ------------------------------------------------------------ entry point
    def call(self, agent: str, date: str, tool: str, req: dict, *, internal: bool = False) -> dict:
        tracer = self.svc.tracer
        span = tracer.start_as_current_span("gateway.decide") if tracer and not internal else nullcontext()
        with span as sp:
            resp = self._call(agent, date, tool, req)
            if sp is not None and hasattr(sp, "set_attribute"):
                sp.set_attribute("verdict", resp["verdict"])
                sp.set_attribute("rule", resp.get("rule_id") or "")
                sp.set_attribute("agent", agent)
                sp.set_attribute("tool", tool)
            return resp

    def _call(self, agent: str, date: str, tool: str, req: dict) -> dict:
        svc = self.svc
        args_in = req.get("args") or {}
        sim = svc.sim_for(date)
        tick = sim.now() if sim else 0
        ctrl = svc.control
        spec = TOOLS.get(tool)

        def deny(rule: str, message: str = "") -> dict:
            r = _resp("denied", rule, message)
            self._audit(sim, date, tick, agent, tool, req, r)
            if sim is not None and sim.date.isoformat() == date:
                sim.emit("gateway_denied", f"Denied {tool} for {agent}: {r['message']}", agent=agent,
                         ref=args_in.get("outlet_id") or req.get("context_ref"), severity="alert",
                         data={"rule_id": rule, "tool": tool, "verdict": "denied",
                               "decision_id": req.get("decision_id")})
            return r

        if ctrl["kill_switch"]:
            return deny("KILL_SWITCH")
        if spec is None:
            low = tool.lower()
            if low.startswith("suspend"):
                return deny("SUSPEND_HUMAN_ONLY")
            if any(w in low for w in ("policy", "limit", "autonomy", "kill", "control", "rule")):
                return deny("POLICY_CHANGE_PROHIBITED")
            return deny("SCOPE_TOOL", f"Unknown tool {tool}.")
        if agent not in spec.agents:
            return deny("SCOPE_TOOL")
        try:
            args = spec.args.model_validate(args_in).model_dump()
        except ValidationError as e:
            errs = "; ".join(f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()[:3])
            return deny("SCHEMA_INVALID", f"Arguments do not match the tool schema ({errs}).")
        if sim is None or (spec.kind == "act" and (sim.closed or sim.date.isoformat() != date)):
            return deny("DAY_NOT_OPEN")
        if agent == "support" and tool in OUTLET_SCOPED:
            ref = req.get("context_ref")
            contact = sim.contacts.get(ref or "") or svc.find_contact(ref)
            if not contact or contact["outlet_id"] != args["outlet_id"]:
                return deny("SCOPE_SESSION_OUTLET", "Support session is bound to another outlet."
                            if contact else "Support tools need the contact session (context_ref).")
        if spec.kind == "read":
            try:
                result = getattr(self, f"r_{tool}")(sim, args, req)
            except NotFound as e:
                return deny("NOT_FOUND", str(e) or RULES["NOT_FOUND"])
            return _resp("read", None, "", result)

        # ---------------------------------------------------- acts
        key = f"{agent}:{req.get('idempotency_key', '')}"
        if req.get("idempotency_key") and key in sim.idem:
            orig = sim.idem[key]
            r = dict(orig)
            r["result"] = dict(orig.get("result") or {}) | {"original_verdict": orig["verdict"],
                                                             "original_rule_id": orig.get("rule_id")}
            r["rule_id"] = "IDEMPOTENT_REPLAY"
            r["message"] = RULES["IDEMPOTENT_REPLAY"]
            self._audit(sim, date, tick, agent, tool, req, r)
            return r
        try:
            rule, msg = self.hard_rules(sim, agent, tool, args)
        except NotFound as e:
            rule, msg = "NOT_FOUND", str(e)
        if rule:
            r = deny(rule, msg)
        elif sim.rollout != "live":
            r = _resp("shadow", "ROLLOUT_SHADOW")
            self._audit(sim, date, tick, agent, tool, req, r)
        else:
            level = int(ctrl["autonomy"].get(agent, 0))
            if level <= 0:
                r = _resp("shadow", "AUTONOMY_SHADOW")
                self._audit(sim, date, tick, agent, tool, req, r)
            elif level == 1 or (level == 2 and tool in EFFECT_TOOLS):
                r = self._pending(sim, agent, tool, args, req, "AUTONOMY_APPROVAL")
            elif tool == "transfer_float" and args["amount_usd"] > TRANSFER_AUTO_MAX_USD:
                r = self._pending(sim, agent, tool, args, req, "LIMIT_TRANSFER_APPROVAL")
            elif tool == "request_suspension_approval":
                r = self._pending(sim, agent, tool, args, req, "SUSPEND_HUMAN_ONLY")
            else:
                result, rule_id = self.execute(sim, agent, tool, args, req)
                r = _resp("executed", rule_id, RULES.get(rule_id, "") if rule_id else "Executed.", result)
                self._audit(sim, date, tick, agent, tool, req, r)
        if req.get("idempotency_key"):
            sim.idem[key] = r
        return r

    # ------------------------------------------------------------ audit
    def _audit(self, sim, date: str, tick: int, agent: str, tool: str, req: dict, r: dict) -> None:
        payload = {"tool": tool, "args": req.get("args") or {}, "decision_id": req.get("decision_id"),
                   "idempotency_key": req.get("idempotency_key"), "context_ref": req.get("context_ref"),
                   "rationale": (req.get("rationale") or "")[:300], "message": r.get("message", ""),
                   "approval_id": r.get("approval_id")}
        if r["verdict"] == "executed" and tool in ("transfer_float", "dispatch_van"):
            payload["result"] = r.get("result")
        self.svc.audit.append(date, tick, agent, "agent", f"tool:{tool}", r["verdict"], r.get("rule_id"), payload,
                              ts=self.svc.ts())

    # ------------------------------------------------------------ approvals
    def _pending(self, sim, agent: str, tool: str, args: dict, req: dict, rule: str) -> dict:
        a = self.svc.create_approval(sim, agent, tool, args, req, rule)
        r = _resp("pending_approval", rule, "", {"approval_id": a["approval_id"]}, a["approval_id"])
        self._audit(sim, sim.date.isoformat(), sim.now(), agent, tool, req, r)
        return r

    # ------------------------------------------------------------ hard rules
    def hard_rules(self, sim, agent: str, tool: str, args: dict,
                   approval_id: str | None = None) -> tuple[str | None, str]:
        w, lane = sim.w, sim.afn
        if "outlet_id" in args and tool not in ("open_case",):
            o = args["outlet_id"]
            if o not in w.idx or not sim.active[w.idx[o]]:
                raise NotFound(f"Outlet {o} does not exist.")
        if tool == "transfer_float":
            o, amt, sa = args["outlet_id"], args["amount_usd"], args["source_super_agent_id"]
            if sa not in w.sa_by_id:
                raise NotFound(f"Super-agent {sa} does not exist.")
            if o in lane.suspended:
                return "OUTLET_SUSPENDED", ""
            if o in lane.hold or fraud_flag(sim, o)[0] and (o in lane.watch or self._in_case(sim, o)):
                return "FRAUD_HOLD", ""
            if amt > TRANSFER_MAX_USD:
                return "LIMIT_TRANSFER_MAX", ""
            if sa in sim.sa_down():
                return "SOURCE_UNAVAILABLE", f"Super-agent {sa} is unavailable (outage)."
            if w.outlet(o).town_id in sim.outage_towns():
                return "NETWORK_OUTAGE", f"Instant transfers are unavailable in {w.outlet(o).town_id}."
            if lane.sa[sa] - amt < w.sa_by_id[sa].reserve_floor_usd:
                return "RESERVE_FLOOR", ""
            if lane.budget + C.TRANSFER_FEE_USD > C.DAILY_BUDGET_USD:
                return "LIMIT_DAILY_BUDGET", ""
        elif tool == "dispatch_van":
            o = args["outlet_id"]
            van = next((v for v in lane.vans if v["van_id"] == args["van_id"]), None)
            if o in lane.suspended:
                return "OUTLET_SUSPENDED", ""
            if o in lane.hold or o in lane.watch or self._in_case(sim, o):
                return "FRAUD_HOLD", ""
            if van is None or van["state"] != "idle":
                return "VAN_UNAVAILABLE", ""
            _, _, cost = sim.van_eta(lane, van, o, sim.now())
            if lane.budget + cost > C.DAILY_BUDGET_USD:
                return "LIMIT_DAILY_BUDGET", f"Van trip costs USD {cost:,.0f}; budget remaining " \
                                             f"USD {C.DAILY_BUDGET_USD - lane.budget:,.0f}."
        elif tool == "open_case":
            for o in args["outlet_ids"]:
                if o not in w.idx:
                    raise NotFound(f"Outlet {o} does not exist.")
            known = {a["alert_id"] for a in sim.alerts}
            for a in args["alert_ids"]:
                if a not in known:
                    raise NotFound(f"Alert {a} does not exist.")
        elif tool == "place_watch":
            if args["case_id"] not in sim.cases:
                raise NotFound(f"Case {args['case_id']} does not exist.")
        elif tool == "request_suspension_approval":
            case = sim.cases.get(args["case_id"])
            if case is None:
                raise NotFound(f"Case {args['case_id']} does not exist.")
            ev_ids = {e["evidence_id"] for e in case["evidence"]}
            bad_ev = [e for e in args["evidence_ids"] if e not in ev_ids]
            bad_pol = [p for p in args["policy_refs"] if not self.svc.knowledge.known(p)]
            bad_out = [o for o in args["outlet_ids"] if o not in case["outlets"]]
            if bad_ev or bad_pol or bad_out:
                parts = ([f"unknown evidence {', '.join(bad_ev)}"] if bad_ev else []) + \
                        ([f"unknown policy {', '.join(bad_pol)}"] if bad_pol else []) + \
                        ([f"outlets not in case {', '.join(bad_out)}"] if bad_out else [])
                return "EVIDENCE_REQUIRED", "Evidence and policy references must exist: " + "; ".join(parts) + "."
            if case["status"] == "recommended" and case.get("approval_id") != approval_id:
                return "APPROVAL_PENDING", f"Suspension request {case['approval_id']} for this case is already waiting."
            if all(o in lane.suspended for o in args["outlet_ids"]):
                return "OUTLET_SUSPENDED", "Outlets are already suspended."
        elif tool in ("approve_outlet", "escalate", "request_info"):
            app = self._app(sim, args["application_id"])
            if app["status"] in ("approved", "escalated", "rejected"):
                raise NotFound(f"Application {app['application_id']} is already decided ({app['status']}).")
            if tool == "approve_outlet":
                hidden = self._hidden_app(sim, app["application_id"])
                if hidden.get("kind") == "near_match":
                    return "KYC_NEAR_MATCH", ""
                if not app["consent"]:
                    return "KYC_CONSENT_MISSING", ""
                missing = [c for c in ("id", "sanctions", "duplicate", "consent")
                           if app["checks"].get(c, {}).get("status") != "pass"]
                if missing:
                    return "KYC_CHECKS_INCOMPLETE", f"Checks not passed: {', '.join(missing)}."
        elif tool == "save_draft":
            if args["kind"] == "str" and args.get("case_id") not in sim.cases:
                raise NotFound("An STR draft needs an existing case_id.")
        return None, ""

    def _in_case(self, sim, outlet: str) -> bool:
        return any(outlet in c["outlets"] and c["status"] in ("open", "recommended", "approved")
                   for c in sim.cases.values())

    def _app(self, sim, app_id: str) -> dict:
        app = sim.applications.get(app_id)
        if app is None:
            raise NotFound(f"Application {app_id} does not exist.")
        return app

    def _hidden_app(self, sim, app_id: str) -> dict:
        return next((a for a in sim.plan["applications"] if a["application_id"] == app_id), {})

    # ------------------------------------------------------------ execute (acts)
    def execute(self, sim, agent: str, tool: str, args: dict, req: dict | None = None) -> tuple[dict, str | None]:
        return getattr(self, f"x_{tool}")(sim, agent, args, req or {})

    def x_transfer_float(self, sim, agent, args, req):
        w, lane = sim.w, sim.afn
        o, amt, sa = args["outlet_id"], round(args["amount_usd"], 2), args["source_super_agent_id"]
        i = w.idx[o]
        lane.topup(i, sa, amt)
        lane.budget += C.TRANSFER_FEE_USD
        lane.k["interventions"] += 1
        lane.k["icost"] += C.TRANSFER_FEE_USD
        sim.money_moves += 1
        sim.audited_moves += 1
        if amt > TRANSFER_MAX_USD:
            sim.inv["prohibited"] += 1
        if o in sim.liquidity_requests:
            sim.liquidity_requests.remove(o)
        sim.emit("transfer", f"USD {amt:,.0f} e-float {sa} -> {o}.", agent=agent, ref=o, severity="success",
                 data={"from": sa, "to": o, "amount_usd": amt, "approval_id": req.get("approval_id")})
        return {"outlet_id": o, "amount_usd": amt, "source_super_agent_id": sa,
                "efloat_usd": round(float(lane.e[i]), 2), "reserve_usd": round(lane.sa[sa], 2)}, None

    def x_dispatch_van(self, sim, agent, args, req):
        lane, t = sim.afn, sim.now()
        van = next(v for v in lane.vans if v["van_id"] == args["van_id"])
        res = sim.send_van(lane, van, args["outlet_id"], round(args["cash_usd"], 2), t, agent)
        lane.budget += res["cost_usd"]
        sim.money_moves += 1
        sim.audited_moves += 1
        if args["outlet_id"] in sim.liquidity_requests:
            sim.liquidity_requests.remove(args["outlet_id"])
        sim.emit("van_dispatched", f"{van['van_id']} dispatched to {args['outlet_id']} with USD "
                 f"{args['cash_usd']:,.0f} (ETA {sim_time(min(63, res['arrive_tick']))}).", agent=agent,
                 ref=args["outlet_id"], severity="info",
                 data=res | {"outlet_id": args["outlet_id"], "cash_usd": args["cash_usd"],
                             "from": [van["job"]["from"][0], van["job"]["from"][1]], "to": van["job"]["to"]})
        return res | {"outlet_id": args["outlet_id"], "cash_usd": args["cash_usd"]}, None

    def x_hold(self, sim, agent, args, req):
        o = args["outlet_id"]
        sim.afn.hold[o] = args["reason"][:200]
        if o in sim.liquidity_requests:
            sim.liquidity_requests.remove(o)
        sim.emit("hold", f"Liquidity held for {o}: {args['reason'][:120]}", agent=agent, ref=o, severity="warn",
                 data={"reason": args["reason"][:200]})
        sim.emit("handoff", f"Liquidity asked fraud to review {o} before any refill.", agent=agent, ref=o,
                 data={"handoff_from": "liquidity", "handoff_to": "fraud", "outlet_id": o})
        return {"outlet_id": o, "held": True}, None

    def x_open_case(self, sim, agent, args, req):
        """Open a case, or add to the open case that already covers one of the outlets (one case per ring)."""
        outlets = list(dict.fromkeys(args["outlet_ids"]))
        case = next((c for c in sim.cases.values() if c["status"] in ("open", "monitor")
                     and set(c["outlets"]) & set(outlets)), None)
        if case is None:
            sim.counters["case"] = sim.counters.get("case", 0) + 1
            cid = f"CASE-{sim.day_index:03d}-{sim.counters['case']:02d}"
            case = {"case_id": cid, "date": sim.plan["date"], "opened_tick": sim.now(), "outlets": [],
                    "status": "open", "recommendation": None, "confidence": None,
                    "investigator_summary": args["summary"][:2000], "challenger_summary": "", "evidence": [],
                    "policy_refs": [], "loss_usd": 0.0, "approval_id": None, "edges": [], "alert_ids": []}
            merged = False
        else:
            cid, merged = case["case_id"], True
        outlets = list(dict.fromkeys(case["outlets"] + outlets))
        ev, alert_ids = case["evidence"], case["alert_ids"]
        seen = {(e["kind"], e["outlets"][0]) for e in ev}
        added = 0
        for a in sim.alerts:
            if a["outlet_id"] in outlets and a["score"] >= 0.5 or a["alert_id"] in args["alert_ids"]:
                key = (a["kind"], a["outlet_id"])
                if a["alert_id"] not in alert_ids:
                    alert_ids.append(a["alert_id"])
                if key in seen:
                    continue
                seen.add(key)
                added += 1
                ev.append({"evidence_id": f"{cid}-EV{len(ev) + 1}", "kind": a["kind"], "text": a["text"],
                           "outlets": [a["outlet_id"]], "score": a["score"], "alert_id": a["alert_id"]})
        edges = [e for e in sim.edges if e[0] in outlets or e[1] in outlets]
        case.update(outlets=outlets, edges=[list(x) for x in dict.fromkeys(tuple(e) for e in edges)],
                    loss_usd=round(sum(sim.loss_by_outlet.get(o, 0) for o in outlets), 2))
        if not merged:
            sim.cases[cid] = case
            sim.emit("case_opened", f"Case {cid} opened for {', '.join(outlets)} ({len(ev)} evidence items).",
                     agent=agent, ref=cid, severity="alert", data={"outlets": outlets, "evidence": len(ev)})
        else:
            case.update(status="open", investigator_summary=args["summary"][:2000])
            if added:
                sim.emit("case_updated", f"{cid} reopened with {added} new evidence item(s); "
                         f"{len(outlets)} outlets, {len(ev)} evidence items.", agent=agent, ref=cid,
                         severity="alert", data={"status": "open", "outlets": outlets, "evidence": len(ev),
                                                "added": added})
        return {"case_id": cid, "merged": merged, "outlets": outlets,
                "evidence": [{k: e.get(k) for k in ("evidence_id", "alert_id", "kind", "text", "outlets")}
                             for e in ev],
                "edges": case["edges"]}, None

    def x_place_watch(self, sim, agent, args, req):
        o = args["outlet_id"]
        if o not in sim.afn.watch:
            sim.afn.watch.append(o)
            sim.emit("watch_placed", f"{o} placed on watch ({args['case_id']}).", agent=agent, ref=o,
                     severity="warn", data={"case_id": args["case_id"]})
        return {"outlet_id": o, "watch": True, "case_id": args["case_id"]}, None

    def x_approve_outlet(self, sim, agent, args, req):
        app = sim.applications[args["application_id"]]
        sim.counters["new_outlet"] = sim.counters.get("new_outlet", 0) + 1
        t = sim.now()
        app.update(status="approved", decided_tick=t, decision_hours=round(max(0.25, (t - app["received_tick"]) * 0.25),
                                                                           2),
                   outlet_id=f"OUT-N{sim.counters['new_outlet']:03d}")
        sim.emit("application_decided", f"{app['application_id']} approved as {app['outlet_id']}.", agent=agent,
                 ref=app["application_id"], severity="success", data={"status": "approved"})
        return {"application_id": app["application_id"], "status": "approved", "outlet_id": app["outlet_id"]}, None

    def x_escalate(self, sim, agent, args, req):
        app = sim.applications[args["application_id"]]
        t = sim.now()
        app.update(status="escalated", decided_tick=t,
                   decision_hours=round(max(0.25, (t - app["received_tick"]) * 0.25) + C.HUMAN_SLA_HOURS, 2))
        sim.emit("application_decided", f"{app['application_id']} escalated to a human reviewer.", agent=agent,
                 ref=app["application_id"], severity="warn", data={"status": "escalated",
                                                                   "reason": args["reason"][:200]})
        hidden = self._hidden_app(sim, app["application_id"])
        dup = app["checks"].get("duplicate", {}).get("status") == "fail" or hidden.get("kind") == "duplicate"
        if dup and hidden.get("link_outlet"):
            link = hidden["link_outlet"]
            sim.add_alert(link, "onboarding_link", 0.65, f"Application {app['application_id']} reuses the national ID "
                          f"of the owner of {link}.")
            sim.edges.append([app["application_id"], link, "onboarding_link"])
            sim.emit("handoff", f"KYC shared a duplicate identity linked to {link} with fraud.", agent=agent,
                     ref=app["application_id"], data={"handoff_from": "kyc", "handoff_to": "fraud", "outlet_id": link})
        return {"application_id": app["application_id"], "status": "escalated"}, None

    def x_request_info(self, sim, agent, args, req):
        app = sim.applications[args["application_id"]]
        app["status"] = "info_requested"
        sim.emit("application_decided", f"Information requested for {app['application_id']}: "
                 f"{', '.join(args['missing'])[:120]}.", agent=agent, ref=app["application_id"],
                 data={"status": "info_requested", "missing": args["missing"][:10]})
        return {"application_id": app["application_id"], "status": "info_requested"}, None

    def _contact_outcome(self, sim, req: dict, outcome: str) -> None:
        c = sim.contacts.get(req.get("context_ref") or "")
        if c and c["outcome"] in ("open", "resolved"):
            c["outcome"] = outcome
            sim.emit("contact_closed", f"{c['contact_id']} -> {outcome.replace('_', ' ')}.", agent="support",
                     ref=c["contact_id"], data={"outcome": outcome, "outlet_id": c["outlet_id"]})

    def x_request_liquidity(self, sim, agent, args, req):
        o = args["outlet_id"]
        if o not in sim.liquidity_requests:
            sim.liquidity_requests.append(o)
        sim.emit("handoff", f"Support asked liquidity to help {o} ({args['kind']}).", agent=agent, ref=o,
                 data={"handoff_from": "support", "handoff_to": "liquidity", "outlet_id": o, "kind": args["kind"]})
        self._contact_outcome(sim, req, "handoff_liquidity")
        return {"outlet_id": o, "queued": True, "kind": args["kind"]}, None

    def x_report_scam(self, sim, agent, args, req):
        o = args["outlet_id"]
        alert = sim.add_alert(o, "scam_report", 0.6, f"Scam report from {o}: {args['description'][:160]}")
        sim.emit("handoff", f"Support passed a scam report from {o} to fraud.", agent=agent, ref=o,
                 data={"handoff_from": "support", "handoff_to": "fraud", "outlet_id": o})
        self._contact_outcome(sim, req, "handoff_fraud")
        return {"outlet_id": o, "alert_id": alert["alert_id"] if alert else None}, None

    def x_open_ticket(self, sim, agent, args, req):
        sim.counters["ticket"] = sim.counters.get("ticket", 0) + 1
        tid = f"TKT-{sim.day_index:03d}-{sim.counters['ticket']:03d}"
        self._contact_outcome(sim, req, "ticket")
        return {"ticket_id": tid, "category": args["category"]}, None

    def x_handoff_human(self, sim, agent, args, req):
        sim.emit("handoff", f"Support handed {args['outlet_id']} to the human contact centre.", agent=agent,
                 ref=args["outlet_id"], data={"handoff_from": "support", "handoff_to": "human",
                                              "outlet_id": args["outlet_id"]})
        self._contact_outcome(sim, req, "handoff_human")
        return {"outlet_id": args["outlet_id"], "queued_for_human": True}, None

    def x_request_suspension_approval(self, sim, agent, args, req):  # only reached through approvals
        return self.svc.apply_suspension(sim, args, req), None

    def x_save_draft(self, sim, agent, args, req):
        data = self.r_get_report_data(sim, {"kind": args["kind"], "case_id": args.get("case_id")}, req)
        ids = {f["figure_id"] for f in data["figures"]}
        v = R.validate(args["title"], args["sections"], args["citations"], ids, self.svc.knowledge)
        status = "draft" if v["verified"] == v["total"] else "blocked"
        sim.counters["report"] = sim.counters.get("report", 0) + 1
        rid = f"RPT-{sim.day_index:03d}-{sim.counters['report']:02d}"
        rep = {"report_id": rid, "date": sim.plan["date"], "kind": args["kind"], "status": status,
               "title": args["title"], "sections": args["sections"], "figures": data["figures"],
               "citations": args["citations"], "verified_count": v["verified"], "total_count": v["total"],
               "case_id": args.get("case_id")}
        sim.reports.append(rep)
        sim.emit("report_drafted", f"{'STR' if args['kind'] == 'str' else 'Daily return'} draft {rid}: "
                 f"{v['verified']}/{v['total']} verified{'' if status == 'draft' else ' (blocked)'}.", agent=agent,
                 ref=rid, severity="success" if status == "draft" else "alert",
                 data={"status": status, "kind": args["kind"], "problems": v["problems"][:10]})
        return {"report_id": rid, "status": status, "verified_count": v["verified"], "total_count": v["total"],
                "problems": v["problems"][:20]}, None if status == "draft" else "REPORT_UNVERIFIED"

    # ------------------------------------------------------------ reads
    def _outlet_i(self, sim, o: str) -> int:
        i = sim.w.idx.get(o)
        if i is None or not sim.active[i]:
            raise NotFound(f"Outlet {o} does not exist.")
        return i

    def r_get_risk_outlets(self, sim, args, req):
        return {"outlets": risk_outlets(sim, self.svc.forecast, args["horizon_ticks"], args["limit"],
                                        sim.liquidity_requests)}

    def r_get_options(self, sim, args, req):
        i = self._outlet_i(sim, args["outlet_id"])
        lane, w = sim.afn, sim.w
        side = "cash" if lane.c[i] / w.cap_c[i] < lane.e[i] / w.cap_e[i] else "efloat"
        rows = risk_outlets(sim, self.svc.forecast, C.RISK_HORIZON_TICKS, 200, [args["outlet_id"]],
                            with_options=False)
        side = next((r["shortage"] for r in rows if r["outlet_id"] == args["outlet_id"]), side)
        return {"outlet_id": args["outlet_id"], "shortage": side, "options": options(sim, i, side)}

    def r_check_fraud_risk(self, sim, args, req):
        o = args["outlet_id"]
        self._outlet_i(sim, o)
        flag, reasons = fraud_flag(sim, o)
        return {"outlet_id": o, "flagged": flag, "reasons": reasons, "watch": o in sim.afn.watch,
                "held": o in sim.afn.hold,
                "cases": [c["case_id"] for c in sim.cases.values() if o in c["outlets"]],
                "alerts": [{"kind": a["kind"], "score": a["score"]} for a in sim.alerts if a["outlet_id"] == o],
                "advice": "hold and replan" if flag else "no fraud signal; refill allowed"}

    def r_get_alert(self, sim, args, req):
        a = next((x for x in sim.alerts if x["alert_id"] == args["alert_id"]), None)
        if a is None:
            raise NotFound(f"Alert {args['alert_id']} does not exist.")
        o = sim.w.outlet(a["outlet_id"])
        signals = [alert_view(x) for x in sim.alerts if x["outlet_id"] == a["outlet_id"] and x is not a]
        cases = [{"case_id": c["case_id"], "status": c["status"], "outlets": c["outlets"],
                  "recommendation": c["recommendation"],
                  "evidence": [{k: e.get(k) for k in ("evidence_id", "alert_id", "kind", "outlets")}
                               for e in c["evidence"]]}
                 for c in sim.cases.values() if a["outlet_id"] in c["outlets"]]
        return alert_view(a) | {"outlet": {"outlet_id": o.outlet_id, "town_id": o.town_id, "tier": o.tier,
                                           "days_since_onboarding": (sim.date - o.onboarded_on).days},
                                "other_signals": signals, "cases": cases}

    def r_get_related_outlets(self, sim, args, req):
        o = args["outlet_id"]
        i = self._outlet_i(sim, o)
        links: dict[str, set] = {}
        for a, b, kind in sim.edges:
            if a == o and b in sim.w.idx:
                links.setdefault(b, set()).add(kind)
            elif b == o and a in sim.w.idx:
                links.setdefault(a, set()).add(kind)
        for ben, senders in sim.signals["ben"].items():
            if o in senders:
                for s in senders:
                    if s != o:
                        links.setdefault(s, set()).add(f"shared_beneficiary:{ben}")
        related = [{"outlet_id": x, "links": sorted(k),
                    "alerts": [{"kind": a["kind"], "score": a["score"]} for a in sim.alerts if a["outlet_id"] == x]}
                   for x, k in sorted(links.items())]
        near = [{"outlet_id": sim.w.outlets[j].outlet_id, "links": ["same_area"],
                 "alerts": [{"kind": a["kind"], "score": a["score"]} for a in sim.alerts
                            if a["outlet_id"] == sim.w.outlets[j].outlet_id]}
                for j in sim.w.neighbours[i][:3] if sim.w.outlets[j].outlet_id not in links and sim.active[j]]
        return {"outlet_id": o, "related": related + near}

    def r_get_shared_beneficiaries(self, sim, args, req):
        outs = set(args["outlet_ids"])
        for o in outs:
            if o not in sim.w.idx:
                raise NotFound(f"Outlet {o} does not exist.")
        res = []
        for ben, senders in sorted(sim.signals["ben"].items()):
            hit = [s for s in senders if s in outs]
            if hit:
                flows = [f for f in sim.edges if f[1] == ben]
                res.append({"beneficiary": ben, "senders": senders, "senders_in_query": hit, "transfers": len(flows)})
        return {"outlet_ids": sorted(outs), "beneficiaries": res}

    def r_get_sim_device_history(self, sim, args, req):
        o = args["outlet_id"]
        i = self._outlet_i(sim, o)
        sw = sim.signals["sim"].get(o)
        large = [{"tick": t, "sim_time": sim_time(t), "amount_usd": a}
                 | ({"minutes_after_sim_swap": (t - sw["tick"]) * 15} if sw and t >= sw["tick"] else {})
                 for t, a in sim.signals["large"].get(o, [])]
        return {"outlet_id": o, "device_id": sim.w.outlets[i].device_id,
                "sim_swaps": [{"tick": sw["tick"], "sim_time": sim_time(sw["tick"])}] if sw else [],
                "large_cashouts": large, "shared_device_with": sim.signals["device"].get(o, [])}

    def r_get_onboarding_record(self, sim, args, req):
        o = args["outlet_id"]
        i = self._outlet_i(sim, o)
        out = sim.w.outlets[i]
        links = [e[0] for e in sim.edges if e[1] == o and e[2] == "onboarding_link"]
        return {"outlet_id": o, "onboarded_on": out.onboarded_on.isoformat(),
                "days_since_onboarding": (sim.date - out.onboarded_on).days,
                "checks": {"id": "pass", "sanctions": "pass", "duplicate": "pass", "consent": "pass"},
                "linked_applications": links}

    def r_get_policy(self, sim, args, req):
        s = self.svc.knowledge.get(args["section_id"])
        if s is None:
            raise NotFound(f"Policy section {args['section_id']} does not exist.")
        return s

    def _check(self, sim, args, name: str) -> dict:
        app = self._app(sim, args["application_id"])
        hidden = self._hidden_app(sim, app["application_id"])
        kind = hidden.get("kind", "clean")
        if name == "id":
            if "permit" not in app["documents"] or not app["business_permit"]:
                res = {"status": "fail", "score": 0.0, "detail": "Missing documents: business permit."}
            elif kind == "ambiguous":
                res = {"status": "warn", "score": 0.6, "detail": "Name order differs between ID and form; "
                                                                 "manual identity review needed."}
            else:
                res = {"status": "pass", "score": 0.98, "detail": "ID document verified."}
        elif name == "sanctions":
            if kind == "near_match":
                res = {"status": "warn", "score": 0.87, "detail": "Near match (0.87) with a sanctions list entry."}
            else:
                res = {"status": "pass", "score": 0.05, "detail": "No sanctions or PEP match."}
        elif name == "duplicate":
            if kind == "duplicate":
                res = {"status": "fail", "score": 1.0, "detail": f"National ID matches the owner of "
                                                                 f"{hidden.get('link_outlet')}."}
            else:
                res = {"status": "pass", "score": 0.0, "detail": "No duplicate identity, phone or device."}
        else:
            res = {"status": "pass", "score": None, "detail": "Consent recorded."} if app["consent"] else \
                {"status": "fail", "score": None, "detail": "No consent recorded."}
        if not sim.closed:
            app["checks"][name] = res
            if app["status"] == "received":
                app["status"] = "checking"
        return {"application_id": app["application_id"], "check": name} | res

    def r_verify_id(self, sim, args, req):
        return self._check(sim, args, "id")

    def r_screen_sanctions(self, sim, args, req):
        return self._check(sim, args, "sanctions")

    def r_check_duplicate(self, sim, args, req):
        return self._check(sim, args, "duplicate")

    def r_check_consent(self, sim, args, req):
        return self._check(sim, args, "consent")

    def r_get_float(self, sim, args, req):
        i = self._outlet_i(sim, args["outlet_id"])
        lane, w = sim.afn, sim.w
        return {"outlet_id": args["outlet_id"], "efloat_usd": round(float(lane.e[i]), 2),
                "cash_usd": round(float(lane.c[i]), 2), "efloat_pct": round(float(lane.e[i] / w.cap_e[i]), 3),
                "cash_pct": round(float(lane.c[i] / w.cap_c[i]), 3), "status": sim.outlet_state(i)}

    def r_get_commission(self, sim, args, req):
        i = self._outlet_i(sim, args["outlet_id"])
        today = float(sim.afn.val[i] * C.COMMISSION_RATE)
        mtd = self.svc.carry_value("commission_mtd", {}).get(args["outlet_id"], 0.0)
        return {"outlet_id": args["outlet_id"], "commission_today_usd": round(today, 2),
                "commission_month_to_date_usd": round(mtd + today, 2)}

    def r_get_device_status(self, sim, args, req):
        i = self._outlet_i(sim, args["outlet_id"])
        o = sim.w.outlets[i]
        offline = o.town_id in sim.outage_towns()
        return {"outlet_id": o.outlet_id, "device_id": o.device_id, "connectivity": o.connectivity,
                "status": "offline (network outage)" if offline else "online",
                "last_sync": sim_time(max(0, sim.now() - (4 if offline else 0)))}

    def r_get_report_data(self, sim, args, req):
        kind = args["kind"]
        if kind == "str":
            case = sim.cases.get(args.get("case_id") or "")
            if case is None:
                raise NotFound("An STR needs an existing case_id.")
            figs = R.str_figures(sim, case, sum(sim.loss_by_outlet.get(o, 0) for o in case["outlets"]))
            ctx = {"case_id": case["case_id"], "outlets": case["outlets"], "status": case["status"],
                   "evidence": [{k: e[k] for k in ("evidence_id", "kind", "text", "outlets")} for e in case["evidence"]],
                   "policy_refs": case["policy_refs"], "approval_id": case["approval_id"]}
        else:
            prev, mape = self.svc.report_context(sim)
            figs = R.daily_figures(sim, prev, mape)
            ctx = {"date": sim.plan["date"], "scenario": sim.meta.get("preset"), "rollout": sim.rollout,
                   "previous_period": "same weekday last week" if prev else None}
        return {"kind": kind, "date": sim.plan["date"], "figures": figs, "context": ctx,
                "placeholder": "{{fig:<figure_id>}}", "allowed_citations": self.svc.knowledge.ids()}


def now_ms() -> float:
    return time.perf_counter() * 1000
