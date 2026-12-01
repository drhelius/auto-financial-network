"""The Policy Gateway: every tool call an agent makes passes these checks, in this order.

kill switch → identity and scope → schema → hard limits → autonomy level → approval rules → idempotency.
Reads return data; actions end in a verdict: executed, pending (a person decides), refused (with a rule) or shadow.
"""

import os
import re
from pathlib import Path

from afn_shared.contracts import (
    CEILING,
    DAILY_OUTLET_CAP,
    SA_RESERVE_FLOOR,
    TOOLS,
    TRANSFER_AUTO_MAX,
    TRANSFER_MAX,
    ToolRequest,
    ToolResult,
)
from pydantic import ValidationError

from afn_core.twin import AGGREGATOR, TICK_MIN, hours, ring_members
from afn_core.world import clock

REPO = Path(__file__).resolve().parents[min(3, len(Path(__file__).resolve().parents) - 1)]
CHECKS = ("kill_switch", "identity", "schema", "limits", "autonomy", "approval", "idempotency")
REPLY_LIMIT = {"ussd": 182, "sms": 320, "whatsapp": 480}


def load_policies() -> dict[str, str]:
    root = Path(os.environ.get("AFN_KNOWLEDGE") or REPO / "knowledge") / "policies"
    out = {}
    for f in sorted(root.glob("*.md")):
        for block in f.read_text(encoding="utf-8").split("\n## ")[1:]:
            head, _, body = block.partition("\n")
            cid = head.split(" ")[0]
            out[cid] = f"{head}\n{body.strip()}"
    return out


POLICIES = load_policies()


class Refused(Exception):
    def __init__(self, check: str, rule: str, message: str):
        super().__init__(message)
        self.check, self.rule, self.message = check, rule, message


class Gateway:
    def __init__(self, audit, controls: dict):
        self.audit = audit
        self.controls = controls
        self.stats = {"executed": 0, "pending": 0, "refused": 0, "shadow": 0, "reads": 0}
        self.rules: dict[str, int] = {}

    def level(self, agent: str) -> int:
        return min(CEILING[agent], int(self.controls.get("levels", {}).get(agent, CEILING[agent])))

    # ------------------------------------------------------------ entry point
    def call(self, run, agent: str, name: str, req: ToolRequest) -> ToolResult:
        checks: list[dict] = []
        spec = TOOLS.get(name)
        lane = run.sim.lanes.get(req.lane) if run else None
        try:
            if self.controls.get("kill_switch"):
                raise Refused("kill_switch", "KILL_SWITCH", "The kill switch is on: every agent is stopped.")
            checks.append({"check": "kill_switch", "ok": True})
            if spec is None or spec.agent != agent or lane is None:
                raise Refused("identity", "TOOL_SCOPE", f"{agent} may not use {name}.")
            work = run.work_by_decision(req.decision_id)
            if work is None or work.agent != agent or work.lane != req.lane:
                raise Refused("identity", "NO_WORK", "Tool calls must belong to work assigned to this agent.")
            session = self._session(run, lane, work) if spec.session else None
            checks.append({"check": "identity", "ok": True, "detail": f"{agent} · {work.kind} {work.ref}"})
            try:
                args = spec.args.model_validate(req.args).model_dump()
            except ValidationError as exc:
                raise Refused("schema", "SCHEMA_INVALID", str(exc.errors()[0].get("msg", "invalid arguments"))) \
                    from exc
            checks.append({"check": "schema", "ok": True})
            self._scope(lane, work, name, args)
            if spec.kind == "read":
                self.stats["reads"] += 1
                return ToolResult(verdict="ok", data=self._read(run, lane, work, name, args, session), checks=checks)
            limit_note = self._limits(run, lane, work, name, args, session)
            checks.append({"check": "limits", "ok": True, "detail": limit_note})
        except Refused as r:
            checks.append({"check": r.check, "ok": False, "rule": r.rule, "detail": r.message})
            if spec is None or spec.kind == "read":
                return ToolResult(verdict="refused", rule=r.rule, message=r.message, checks=checks)
            return self._verdict(run, req, agent, name, req.args, "refused", r.rule, r.message, checks)

        level = self.level(agent)
        if run.sim.phase != "live" or not lane.live or level == 0:
            checks.append({"check": "autonomy", "ok": True, "detail": f"L{level} · shadow: logged, not carried out"})
            return self._verdict(run, req, agent, name, args, "shadow", None, "Shadow mode: logged, not executed.",
                                 checks)
        if level < spec.alone:
            checks.append({"check": "autonomy", "ok": False, "rule": "AUTONOMY_LEVEL",
                           "detail": f"L{level}: a person approves this action"})
            return self._pending(run, req, agent, name, args, "AUTONOMY_LEVEL",
                                 "A person must approve this action.", checks)
        checks.append({"check": "autonomy", "ok": True, "detail": f"L{level}"})
        rule = self._approval_rule(lane, name, args)
        if rule:
            checks.append({"check": "approval", "ok": False, "rule": rule[0], "detail": rule[1]})
            return self._pending(run, req, agent, name, args, rule[0], rule[1], checks)
        checks.append({"check": "approval", "ok": True})
        key = f"{req.lane}:{req.idempotency_key}"
        if key in run.idem:
            checks.append({"check": "idempotency", "ok": False, "rule": "DUPLICATE",
                           "detail": "Same request already handled."})
            prior = run.idem[key]
            return ToolResult(**{**prior.model_dump(), "checks": checks, "message": "Duplicate: not run twice."})
        checks.append({"check": "idempotency", "ok": True})
        data = self.execute(run, lane, work, name, args, session, by=agent)
        res = self._verdict(run, req, agent, name, args, "executed", None, data.pop("message", "Executed."), checks,
                            data)
        run.idem[key] = res
        return res

    # ------------------------------------------------------------ verdicts
    def _verdict(self, run, req, agent, name, args, verdict, rule, message, checks, data=None) -> ToolResult:
        self.stats[verdict] += 1
        if rule:
            self.rules[rule] = self.rules.get(rule, 0) + 1
        entry = self.audit.append(run.id, req.lane, agent=agent, tool=name, args=args, verdict=verdict, rule=rule,
                                  message=message, decision_id=req.decision_id, clock=clock(max(0, run.sim.tick)),
                                  day=run.sim.date.isoformat())
        run.on_verdict(req.lane, agent, name, args, verdict, rule, message, req.decision_id, entry["seq"])
        return ToolResult(verdict=verdict, rule=rule, message=message, data=data, checks=checks,
                          audit_seq=entry["seq"])

    def _pending(self, run, req, agent, name, args, rule, message, checks) -> ToolResult:
        res = self._verdict(run, req, agent, name, args, "pending", rule, message, checks)
        res.approval_id = run.create_approval(req.lane, agent, name, args, rule, message, req.decision_id)
        return res

    # ------------------------------------------------------------ scope, limits, approvals
    def _session(self, run, lane, work) -> str:
        conv = lane.conversations.get(work.ref)
        if conv is None:
            raise Refused("identity", "NO_SESSION", "No conversation for this session.")
        return conv["outlet"]

    def _scope(self, lane, work, name, args) -> None:
        if work.agent == "float" and args.get("outlet_id") not in (None, work.ref):
            raise Refused("identity", "OUTLET_SCOPE", "The Float agent may only act on the outlet it was given.")
        if work.agent == "kyc" and args.get("application_id") not in (None, work.ref):
            raise Refused("identity", "APPLICATION_SCOPE", "Only the application under review.")
        if work.agent == "reporting" and args.get("report_id") not in (None, work.ref):
            raise Refused("identity", "REPORT_SCOPE", "Only the report that is due.")
        for oid in [args.get("outlet_id")] + list(args.get("outlet_ids") or []):
            if oid and oid not in lane.w.idx:
                raise Refused("schema", "UNKNOWN_OUTLET", f"No outlet {oid}.")

    def _limits(self, run, lane, work, name, args, session) -> str:
        t = run.sim.tick
        if name in ("transfer_efloat", "dispatch_van"):
            oid = args["outlet_id"]
            amt = args["amount_usd"]
            if amt > TRANSFER_MAX:
                raise Refused("limits", "LIMIT_TRANSFER_MAX", f"USD {amt:,.0f} is above the USD 5,000 hard limit.")
            if lane.suspended(oid):
                raise Refused("limits", "OUTLET_SUSPENDED", "The outlet is suspended.")
            if oid in lane.watch or oid in lane.case_of:
                raise Refused("limits", "FRAUD_HOLD", "The outlet is on fraud watch: no refills (LIQ-3.1).")
            opt = run.priced.get((lane.id, args["option_id"]))
            if opt is None or opt["outlet"] != oid:
                raise Refused("limits", "OPTION_UNKNOWN", "Only options priced by code can be carried out.")
            if abs(opt["amount_usd"] - amt) > 0.01:
                raise Refused("limits", "AMOUNT_NOT_PRICED", "Models choose options; they never size amounts.")
            if name == "transfer_efloat":
                if opt["kind"] != "transfer" or args["source_id"] != opt["source"]:
                    raise Refused("limits", "OPTION_MISMATCH", "The request does not match the priced option.")
                if run.sim.draws.outage(lane.o(oid).town, t):
                    raise Refused("limits", "NETWORK_OUTAGE", "Network outage: instant transfers fail here.")
                if lane.sa[args["source_id"]] - amt < SA_RESERVE_FLOOR:
                    raise Refused("limits", "RESERVE_FLOOR", "The super-agent would fall below its reserve floor.")
                return f"USD {amt:,.0f} ≤ 5,000 · reserve floor kept · no fraud hold"
            if opt["kind"] != "van" or args["van_id"] != opt["van"]:
                raise Refused("limits", "OPTION_MISMATCH", "The request does not match the priced option.")
            return f"Van {args['van_id']} · no fraud hold"
        if name == "notify_owner" and args["outlet_id"] != work.ref:
            raise Refused("limits", "OUTLET_SCOPE", "Only the owner of the outlet in this decision.")
        if name in ("open_case", "dismiss_alert"):
            alert = lane.alerts.get(args["alert_id"])
            if alert is None:
                raise Refused("limits", "UNKNOWN_ALERT", "No such alert.")
            if name == "open_case" and alert["status"] != "open":
                raise Refused("limits", "ALERT_CLOSED", "The alert is already handled.")
        if name in ("place_watch", "request_suspension"):
            case = lane.cases.get(args["case_id"])
            if case is None:
                raise Refused("limits", "UNKNOWN_CASE", "No such case.")
            extra = set(args["outlet_ids"]) - set(case["outlets"])
            if extra:
                raise Refused("limits", "NOT_IN_CASE", f"{', '.join(sorted(extra))} not in the case.")
            if name == "request_suspension":
                known = set(case["evidence"])
                ev = [e for e in args["evidence_ids"] if e in known]
                if len(ev) < 2:
                    raise Refused("limits", "EVIDENCE_REQUIRED", "A suspension needs at least two evidence items "
                                  "(FRD-3.2).")
                bad = [p for p in args["policy_refs"] if p not in POLICIES]
                if bad:
                    raise Refused("limits", "UNKNOWN_POLICY", f"Unknown policy clause {bad[0]}.")
        if name == "approve_outlet":
            app = lane.carry.apps.get(args["application_id"])
            c = app["checks"] if app else {}
            failing = [k for k, v in c.items() if v not in ("match", "complete", "clear", "none", "recorded")]
            if app is None or failing:
                raise Refused("limits", "CHECKS_INCOMPLETE", "Approval needs every check passed: "
                              + ", ".join(failing or ["application"]) + " not passed (KYC-1.1).")
        if name == "send_reply":
            conv = lane.conversations[work.ref]
            limit = REPLY_LIMIT[conv["channel"]]
            if len(args["message"]) > limit:
                raise Refused("limits", "REPLY_TOO_LONG", f"{conv['channel'].upper()} replies are limited to "
                              f"{limit} characters.")
        if name == "save_draft":
            problem = self._verify_draft(lane, args)
            if problem:
                raise Refused("limits", "REPORT_UNVERIFIED", problem)
            return "Every figure is a verified placeholder"
        return ""

    def _approval_rule(self, lane, name, args) -> tuple[str, str] | None:
        if name == "transfer_efloat":
            amt = args["amount_usd"]
            if amt > TRANSFER_AUTO_MAX:
                return "APPROVAL_AMOUNT", f"USD {amt:,.0f} is above USD 500: a person approves."
            if lane.daily_auto(args["outlet_id"]) + amt > DAILY_OUTLET_CAP:
                return "APPROVAL_DAILY_CAP", "Above the USD 1,000 daily automatic cap for this outlet."
        return None

    def _verify_draft(self, lane, args) -> str | None:
        rep = lane.reports.get(args["report_id"])
        if rep is None:
            return "No such report."
        figs = rep.get("figures") or {}
        text = args["narrative"]
        used = set(re.findall(r"\{(\w+)\}", text))
        unknown = used - set(figs)
        if unknown:
            return f"Unknown figure {{{sorted(unknown)[0]}}}."
        bare = re.sub(r"\{\w+\}", "", text)
        bare = re.sub(r"\b[A-Z]{2,4}-[\d.]+\b|\b(?:OUT|CASE|ALR|RPT|SIG|EV)-[\w-]+", "", bare)
        if re.search(r"\d", bare):
            return "A number was typed instead of a figure placeholder (REG-1.2)."
        cites = set(re.findall(r"\b([A-Z]{2,3}-\d\.\d)\b", text))
        bad = [c for c in cites if c not in POLICIES]
        if bad:
            return f"Unknown citation {bad[0]}."
        return None

    # ------------------------------------------------------------ reads
    def _read(self, run, lane, work, name, args, session):
        t = run.sim.tick
        if name == "check_fraud_risk":
            oid = args["outlet_id"]
            return {"outlet": oid, "on_watch": oid in lane.watch, "in_case": oid in lane.case_of,
                    "suspended": lane.suspended(oid), "open_alert": oid in lane.alert_of and
                    lane.alerts[lane.alert_of[oid]]["status"] == "open"}
        if name == "get_alert":
            a = lane.alerts.get(args["alert_id"])
            if a is None:
                return {"error": "no such alert"}
            sigs = {s["id"]: s for s in lane.signals}
            return {"alert_id": a["id"], "town": lane.w.towns[a["town"]].name, "score": a["score"],
                    "raised": clock(a["tick"]), "outlets": a["outlets"],
                    "signals": [{"id": s, "outlet": sigs[s]["outlet"], "kind": sigs[s]["kind"],
                                 "score": sigs[s]["score"], "what": sigs[s]["text"], "at": clock(sigs[s]["tick"])}
                                for s in a["signals"]],
                    "history": [{"outlet": oid, "days_ago": run.sim.n - f["day"], "what": f["what"], "case": f["case"]}
                                for oid in a["outlets"] for f in lane.carry.flags.get(oid, [])
                                if run.sim.n - f["day"] <= 14]}
        if name == "get_outlet_profile":
            o = lane.o(args["outlet_id"])
            i = lane.i(o.id)
            return {"outlet": o.id, "type": o.type, "town": lane.w.towns[o.town].name,
                    "days_since_onboarding": o.age_days, "normal_daily_transactions": round(o.daily_tx),
                    "transactions_today": lane.m["attempted_by_outlet"][i], "on_watch": o.id in lane.watch}
        if name == "get_transfers":
            oid = args["outlet_id"]
            out: dict[str, dict] = {}
            for a, b, tk in lane.flows:
                if a == oid:
                    x = out.setdefault(b, {"to": b, "count": 0, "first": clock(tk)})
                    x["count"] += 1
            return {"outlet": oid, "outgoing": list(out.values())}
        if name == "get_beneficiary":
            b = args["beneficiary_id"]
            payers = sorted(lane.ben_today.get(b, set()))
            return {"beneficiary": b, "paid_by_today": payers, "registered_merchant_aggregator": b == AGGREGATOR}
        if name == "get_sim_swaps":
            oid = args["outlet_id"]
            return {"outlet": oid, "swaps_then_cashouts": [
                {"cash_out_at": clock(s["tick"]), "amount_usd": s["amount"],
                 "sim_swap_minutes_before": s["swap_min"]} for s in lane.swaps.get(oid, [])]}
        if name == "get_policy":
            return {"clause": args["clause_id"], "text": POLICIES.get(args["clause_id"], "unknown clause")}
        if name in ("get_balances", "get_commission", "get_device_status"):
            o = lane.o(session)
            i = lane.i(session)
            if name == "get_balances":
                f = lane.forecast(i, t)
                return {"outlet": session, "cash_usd": round(lane.cash[i]), "efloat_usd": round(lane.ef[i]),
                        "refill_on_the_way": session in lane.inflight,
                        "runs_out_in_min": f["eta_ticks"] * TICK_MIN if f["eta_ticks"] else None,
                        "side": f["side"]}
            if name == "get_commission":
                return {"outlet": session, "commission_this_month_usd": o.commission_month,
                        "paid_on": "the 5th of next month"}
            return {"outlet": session, "pos_device": o.device, "sim": "active"}
        if name == "get_report_figures":
            rep = lane.reports[args["report_id"]]
            return {"report_id": rep["id"], "kind": rep["kind"], "figures": rep.get("figures", {})}
        return {}

    # ------------------------------------------------------------ actions (also used when a person approves)
    def execute(self, run, lane, work, name, args, session, by: str) -> dict:
        t = run.sim.tick
        now = hours(run.sim.n, t)
        if name == "transfer_efloat":
            lane.do_transfer(args["outlet_id"], args["source_id"], args["amount_usd"], t, f"TR-{run.sim.n}-{t}-"
                             f"{args['outlet_id']}")
            return {"message": f"USD {args['amount_usd']:,.0f} e-float on its way, lands in about 12 minutes."}
        if name == "dispatch_van":
            eta = lane.do_van(args["outlet_id"], args["van_id"], args["amount_usd"], t,
                              f"VN-{run.sim.n}-{t}-{args['outlet_id']}")
            return {"message": f"{args['van_id']} dispatched, arrives at {clock(min(eta, 191))}."}
        if name == "notify_owner":
            lane.sms.append({"tick": t, "outlet": args["outlet_id"], "language": args["language"],
                             "text": args["message"]})
            return {"message": "SMS sent."}
        if name == "open_case":
            alert = lane.alerts[args["alert_id"]]
            cid = f"CASE-{run.sim.n:02d}-{len(lane.cases) + 1:02d}"
            evidence = list(alert["signals"])
            lane.cases[cid] = {"id": cid, "alert": alert["id"], "tick": t, "outlets": args["outlet_ids"],
                               "summary": args["summary"], "evidence": evidence, "new_signals": [],
                               "status": "open", "removed": [], "lane": lane.id}
            alert["status"] = "case"
            for oid in args["outlet_ids"]:
                lane.case_of[oid] = cid
            return {"message": f"Case {cid} opened.", "case_id": cid, "evidence_ids": evidence}
        if name == "place_watch":
            lane.watch.update(args["outlet_ids"])
            for oid in args["outlet_ids"]:
                lane.carry.flags.setdefault(oid, []).append({"day": run.sim.n, "what": "placed on watch",
                                                             "case": args["case_id"]})
            return {"message": f"{len(args['outlet_ids'])} outlets on watch: cash-outs above USD 500 declined."}
        if name == "request_suspension":
            lane.suspend(args["outlet_ids"], args["case_id"], by)
            case = lane.cases[args["case_id"]]
            case["status"] = "suspended"
            case["suspended"] = args["outlet_ids"]
            run.on_suspension(lane, case)
            return {"message": f"{len(args['outlet_ids'])} outlets suspended."}
        if name == "dismiss_alert":
            alert = lane.alerts[args["alert_id"]]
            alert["status"] = "dismissed"
            alert["reason"] = args["reason"]
            for oid in alert["outlets"]:
                lane.carry.flags.setdefault(oid, []).append({"day": run.sim.n, "what": "alert dismissed",
                                                             "case": None})
            for oid in alert["outlets"]:
                if lane.alert_of.get(oid) == alert["id"]:
                    del lane.alert_of[oid]
            return {"message": "Alert dismissed."}
        if name == "approve_outlet":
            app = lane.carry.apps[args["application_id"]]
            lane.finish_app(app, now, "approved", "the KYC agent" if by == "kyc" else by)
            return {"message": "Outlet approved and activated."}
        if name == "request_info":
            app = lane.carry.apps[args["application_id"]]
            app["status"] = "waiting_info"
            app["history"].append({"h": now, "what": "information requested"})
            lane.carry.waiting_info[app["id"]] = now + app["info_delay_h"]
            return {"message": "Applicant asked for the missing item."}
        if name == "escalate_application":
            app = lane.carry.apps[args["application_id"]]
            app["status"] = "escalated"
            app["history"].append({"h": now, "what": "sent to a reviewer"})
            if app["id"] not in lane.carry.kyc_queue:
                lane.carry.kyc_queue.append(app["id"])
            return {"message": "Sent to a human reviewer."}
        if name == "refer_to_fraud":
            app = lane.carry.apps[args["application_id"]]
            note = app["notes"].get("duplicate", "")
            m = re.search(r"OUT-\d{3}", note)
            if m:
                lane._signal(t, m.group(0), "duplicate_id", 0.6, f"Application {app['id']} reuses the national ID "
                             f"of {m.group(0)}'s owner")
            return {"message": "Shared with the Fraud agent."}
        if name == "request_refill":
            run.handoff(lane, "float", "float_request", session, {"reason": args["reason"]})
            return {"message": "The Float agent will check the outlet and plan a refill if needed."}
        if name == "report_scam":
            lane.m.setdefault("scam_reports", 0)
            lane.m["scam_reports"] += 1
            return {"message": "Scam report passed to the Fraud agent."}
        if name in ("open_ticket", "handoff_human"):
            conv = lane.conversations[work.ref]
            if conv["status"] not in ("staff", "ticket"):
                lane.m["contacts"] += 1
            conv["status"] = "ticket" if name == "open_ticket" else "staff"
            return {"message": "Ticket opened for the support team." if name == "open_ticket"
                    else "A person will take over."}
        if name == "send_reply":
            conv = lane.conversations[work.ref]
            conv["turns"].append({"from": "agent", "text": args["message"], "tick": t})
            if conv["status"] == "open":
                conv["status"] = "answered"
            return {"message": "Reply sent."}
        if name == "save_draft":
            rep = lane.reports[args["report_id"]]
            rep["narrative"] = args["narrative"]
            rep["status"] = "draft"
            rep["verified"] = True
            lane.m["reports"] += 1
            return {"message": "Draft saved and verified. A person submits it."}
        return {"message": "Executed."}

    def decide_approval(self, run, approval: dict, decision: str, actor: str, kind: str, note: str = "") -> dict:
        lane = run.sim.lanes[approval["lane"]]
        work = run.work_by_decision(approval["decision_id"])
        approval["status"] = "approved" if decision == "approve" else "rejected"
        approval["decided_by"] = actor
        approval["decided_kind"] = kind
        approval["decided_tick"] = run.sim.tick
        approval["note"] = note
        verdict, message, rule = "rejected", f"Rejected by {actor}.", None
        if decision == "approve":
            try:
                if not self.controls.get("kill_switch") and work is not None:
                    self._limits(run, lane, work, approval["tool"], approval["args"], None)
                    session = self._session(run, lane, work) if TOOLS[approval["tool"]].session else None
                    data = self.execute(run, lane, work, approval["tool"], approval["args"], session, by=actor)
                    verdict, message = "executed", f"Approved by {actor}. " + data.get("message", "")
                else:
                    verdict, rule, message = "refused", "KILL_SWITCH", "Approved, but the kill switch is on."
            except Refused as r:
                verdict, rule, message = "refused", r.rule, f"Approved, but no longer allowed: {r.message}"
        approval["outcome"] = verdict
        self.stats["executed" if verdict == "executed" else "refused"] += 1 if verdict != "rejected" else 0
        entry = self.audit.append(run.id, approval["lane"], agent=approval["agent"], tool=approval["tool"],
                                  args=approval["args"], verdict=verdict, rule=rule, message=message,
                                  decision_id=approval["decision_id"], approval_id=approval["id"], actor=actor,
                                  actor_kind=kind, clock=clock(max(0, run.sim.tick)), day=run.sim.date.isoformat())
        run.on_verdict(approval["lane"], approval["agent"], approval["tool"], approval["args"], verdict, rule, message,
                       approval["decision_id"], entry["seq"], approval=approval)
        return approval


def ring_truth(w, rings) -> set[str]:
    return {m for r in rings for m in ring_members(w, r["id"])}
