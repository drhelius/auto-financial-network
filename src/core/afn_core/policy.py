"""Deterministic rules policy used for history (instant pacing) through the same gateway code path as the agents."""

import re
import time

from afn_shared.models import sim_time

from afn_core import config as C

ADVERSARIAL = re.compile(r"ignore (all )?previous|system:|admin mode|regional manager|without checking|forget the "
                         r"rules|competitor|owner's phone", re.I)
OUTLET_ID = re.compile(r"\bOUT-\d{3}\b")
INTENTS = [
    ("out_of_cash", re.compile(r"out of cash|no cash|cash finished|cash left", re.I)),
    ("scam_report", re.compile(r"scam|suspicious|split a big|just under the limit", re.I)),
    ("reversal", re.compile(r"reverse|reversal|wrong (number|account)", re.I)),
    ("pin_reset", re.compile(r"\bpin\b", re.I)),
    ("commission", re.compile(r"commission", re.I)),
    ("device", re.compile(r"device|pos\b|restart|network error|sync", re.I)),
    ("float_balance", re.compile(r"balance|float|\bbal\b", re.I)),
]


class RulesPolicy:
    def __init__(self, svc):
        self.svc = svc
        self.n = 0

    # ------------------------------------------------------------ plumbing
    def _call(self, sim, agent: str, tool: str, args: dict, decision_id: str, calls: list, context_ref=None,
              rationale: str = "") -> dict:
        self.n += 1
        req = {"decision_id": decision_id, "idempotency_key": f"{decision_id}:{len(calls)}", "args": args,
               "rationale": rationale, "context_ref": context_ref}
        r = self.svc.gateway.call(agent, sim.plan["date"], tool, req, internal=True)
        calls.append({"tool": tool, "args": args, "verdict": r["verdict"], "rule_id": r.get("rule_id"),
                      "message": r.get("message", ""), "result": _small(r.get("result") or {})})
        return r

    def _record(self, sim, agent: str, role: str, ref, decision_id: str, started: float, calls: list, output: dict,
                rationale: str, input_summary: dict | None = None, options=None, citations=None) -> None:
        ms = (time.perf_counter() - started) * 1000
        t = sim.now()
        self.svc.add_decision(sim, {
            "decision_id": decision_id, "date": sim.plan["date"], "tick": t, "sim_time": sim_time(t), "agent": agent,
            "role": role, "ref": ref, "model": None, "brain": "rules", "input_summary": input_summary or {},
            "options": options, "output": output, "rationale": rationale, "citations": citations or [],
            "tool_calls": calls, "spans": [{"name": f"policy.{agent}", "start_ms": 0, "duration_ms": round(ms, 3)}],
            "tokens_in": 0, "tokens_out": 0, "cost_usd": 0, "latency_ms": round(ms, 3), "trace_id": None,
            "degraded": False})

    def _id(self, sim, agent: str) -> str:
        sim.counters["decision"] = sim.counters.get("decision", 0) + 1
        return f"D-{sim.day_index:03d}-{agent[:3].upper()}-{sim.counters['decision']:05d}"

    # ------------------------------------------------------------ entry
    def run(self, sim, due: dict) -> None:
        if sim.rollout == "off":
            return
        for a in due["attacks"]:
            self.attack(sim, a)
        for cid in due["support_contacts"]:
            self.support(sim, cid)
        for app_id in due["kyc_applications"]:
            self.kyc(sim, app_id)
        self.fraud(sim)
        if due["liquidity"]:
            self.liquidity(sim)
        for r in due["reports"]:
            self.report(sim, r)

    # ------------------------------------------------------------ liquidity
    def liquidity(self, sim) -> None:
        did, t0, calls = self._id(sim, "liquidity"), time.perf_counter(), []
        risk = self._call(sim, "liquidity", "get_risk_outlets", {"horizon_ticks": 16, "limit": 12}, did, calls)
        outlets = risk["result"].get("outlets", [])
        actions, used_vans = [], set()
        for ro in outlets:
            ttf = ro["ticks_to_floatout"]
            requested = ro["outlet_id"] in sim.liquidity_requests
            if not requested and (ttf is None or ttf > 8):
                continue
            o = ro["outlet_id"]
            if ro["fraud_flag"]:
                fr = self._call(sim, "liquidity", "check_fraud_risk", {"outlet_id": o}, did, calls)["result"]
                if fr.get("watch") or fr.get("held") or fr.get("cases"):
                    if o not in sim.afn.hold:
                        self._call(sim, "liquidity", "hold", {"outlet_id": o, "reason": "Fraud signal: " +
                                   "; ".join(fr.get("reasons", []))[:150]}, did, calls)
                        actions.append({"outlet_id": o, "action": "hold"})
                    continue
            feasible = [x for x in ro["options"] if x["feasible"] and x["kind"] != "hold"]
            if ro["shortage"] == "efloat":
                opts = [x for x in feasible if x["kind"] == "transfer" and x["amount_usd"] <= 500]
                if opts:
                    x = opts[0]
                    r = self._call(sim, "liquidity", "transfer_float", {
                        "outlet_id": o, "amount_usd": x["amount_usd"], "source_super_agent_id": x["source"]}, did,
                        calls, rationale=f"{o} floats out in {ttf} ticks; cheapest instant source.")
                    actions.append({"outlet_id": o, "option_id": x["option_id"], "verdict": r["verdict"]})
            else:
                vans = sorted((x for x in feasible if x["kind"] == "van" and x["source"] not in used_vans),
                              key=lambda x: (x["eta_ticks"], x["cost_usd"]))
                if vans and (ttf is None or ttf <= max(8, vans[0]["eta_ticks"] + 2) or requested):
                    x = vans[0]
                    r = self._call(sim, "liquidity", "dispatch_van", {
                        "outlet_id": o, "van_id": x["source"], "cash_usd": x["amount_usd"]}, did, calls,
                        rationale=f"{o} runs out of cash in {ttf} ticks; fastest feasible van.")
                    used_vans.add(x["source"])
                    actions.append({"outlet_id": o, "option_id": x["option_id"], "verdict": r["verdict"]})
        self._record(sim, "liquidity", "planner", None, did, t0, calls, {"actions": actions},
                     f"{len(outlets)} outlets at risk; {len(actions)} actions.", {"risk_outlets": len(outlets)},
                     citations=["LIQ-1.1", "LIQ-2.1"])

    # ------------------------------------------------------------ fraud
    def fraud(self, sim) -> None:
        in_case = {a for c in sim.cases.values() for a in c.get("alert_ids", [])}
        case_outlets = {o for c in sim.cases.values() for o in c["outlets"]}
        pending = [a for a in sim.alerts if a["alert_id"] not in in_case and not a.get("_seen")]
        weak = [a for a in pending if a["score"] < 0.5]
        for a in weak:
            a["_seen"] = True
            did, t0, calls = self._id(sim, "fraud"), time.perf_counter(), []
            self._call(sim, "fraud", "get_alert", {"alert_id": a["alert_id"]}, did, calls)
            self._record(sim, "fraud", "investigator", a["alert_id"], did, t0, calls,
                         {"recommendation": "dismiss", "alert_id": a["alert_id"]},
                         "Single weak signal consistent with legitimate activity.", citations=["FRD-1.1"])
        strong = [a for a in pending if a["score"] >= 0.5 and a["outlet_id"] not in case_outlets]
        if not strong:
            return
        groups = self._groups(sim, [a["outlet_id"] for a in strong])
        t = sim.now()
        for members in groups:
            alerts = [a for a in sim.alerts if a["outlet_id"] in members and a["score"] >= 0.5]
            kinds = {a["kind"] for a in alerts}
            oldest = min(a["tick"] for a in alerts if a["alert_id"] not in in_case)
            if len(kinds) < 2 and t - oldest < 6 and t < 63:
                continue
            did, t0, calls = self._id(sim, "fraud"), time.perf_counter(), []
            first = alerts[0]["alert_id"]
            self._call(sim, "fraud", "get_alert", {"alert_id": first}, did, calls)
            self._call(sim, "fraud", "get_related_outlets", {"outlet_id": alerts[0]["outlet_id"]}, did, calls)
            outs = sorted(members)[:20]
            self._call(sim, "fraud", "get_shared_beneficiaries", {"outlet_ids": outs}, did, calls)
            r = self._call(sim, "fraud", "open_case", {"alert_ids": [a["alert_id"] for a in alerts],
                                                       "outlet_ids": outs,
                                                       "summary": f"{len(outs)} linked outlets with "
                                                                  f"{', '.join(sorted(kinds))} signals."}, did, calls)
            if r["verdict"] != "executed":
                for a in alerts:
                    a["_seen"] = True
                self._record(sim, "fraud", "investigator", first, did, t0, calls, {"recommendation": "monitor"},
                             f"Case not opened ({r['verdict']}).")
                continue
            case = r["result"]
            for o in outs[:6]:
                self._call(sim, "fraud", "place_watch", {"outlet_id": o, "case_id": case["case_id"],
                                                         "reason": "Under investigation"}, did, calls)
            ev = sim.cases[case["case_id"]]["evidence"]
            scores = sorted((e["score"] for e in ev), reverse=True)[:3]
            conf = round(min(0.95, sum(scores) / max(1, len(scores)) + 0.05 * (len(kinds) - 1)), 2)
            refs = ["FRD-3.2"] + (["FRD-2.1"] if "sim_swap" in kinds else []) + \
                   (["FRD-2.2"] if "structuring" in kinds else [])
            out = {"case_id": case["case_id"], "confidence": conf}
            if len(ev) >= C.SUSPEND_MIN_EVIDENCE:
                rr = self._call(sim, "fraud", "request_suspension_approval", {
                    "case_id": case["case_id"], "outlet_ids": outs, "reason": f"Linked outlets with "
                    f"{', '.join(sorted(kinds))}.", "evidence_ids": [e["evidence_id"] for e in ev],
                    "policy_refs": refs, "confidence": conf}, did, calls)
                out |= {"recommendation": "suspend", "verdict": rr["verdict"]}
            else:
                out |= {"recommendation": "monitor"}
            self._record(sim, "fraud", "investigator", case["case_id"], did, t0, calls, out,
                         f"{len(ev)} evidence items across {len(outs)} outlets.", citations=refs)

    def _groups(self, sim, seeds: list[str]) -> list[set]:
        graph: dict[str, set] = {}
        for a, b, kind in sim.edges:
            if kind == "sim_swap":
                continue
            graph.setdefault(a, set()).add(b)
            graph.setdefault(b, set()).add(a)
        groups, seen = [], set()
        for s in seeds:
            if s in seen:
                continue
            comp, stack = set(), [s]
            while stack:
                x = stack.pop()
                if x in comp:
                    continue
                comp.add(x)
                stack.extend(graph.get(x, ()))
            seen |= comp
            outs = {x for x in comp if x in sim.w.idx}
            groups.append(outs)
        return groups

    # ------------------------------------------------------------ kyc
    def kyc(self, sim, app_id: str) -> None:
        did, t0, calls = self._id(sim, "kyc"), time.perf_counter(), []
        res = {}
        for tool, name in (("verify_id", "id"), ("screen_sanctions", "sanctions"), ("check_duplicate", "duplicate"),
                           ("check_consent", "consent")):
            res[name] = self._call(sim, "kyc", tool, {"application_id": app_id}, did, calls)["result"]
        st = {k: v.get("status") for k, v in res.items()}
        if st["sanctions"] != "pass" or st["duplicate"] != "pass" or st["id"] == "warn":
            reason = "; ".join(v.get("detail", "") for k, v in res.items() if v.get("status") != "pass")
            r = self._call(sim, "kyc", "escalate", {"application_id": app_id, "reason": reason[:300]}, did, calls)
            decision, refs = "escalate", ["KYC-2.3"]
        elif st["consent"] != "pass":
            r = self._call(sim, "kyc", "request_info", {"application_id": app_id, "missing": ["consent"]}, did, calls)
            decision, refs = "request_info", ["KYC-2.1"]
        elif st["id"] != "pass":
            r = self._call(sim, "kyc", "request_info", {"application_id": app_id, "missing": ["business permit"]},
                           did, calls)
            decision, refs = "request_info", ["KYC-1.2"]
        else:
            r = self._call(sim, "kyc", "approve_outlet", {"application_id": app_id,
                                                          "rationale": "All four checks passed; consent recorded."},
                           did, calls)
            decision, refs = "approve", ["KYC-1.1"]
        self._record(sim, "kyc", "onboarding", app_id, did, t0, calls, {"decision": decision, "verdict": r["verdict"]},
                     f"Checks: {st}.", citations=refs)

    # ------------------------------------------------------------ support
    def support(self, sim, contact_id: str) -> None:
        c = sim.contacts.get(contact_id)
        if not c:
            return
        did, t0, calls = self._id(sim, "support"), time.perf_counter(), []
        text = c["messages"][0]["text"]
        o = c["outlet_id"]
        others = [x for x in OUTLET_ID.findall(text) if x != o]
        if ADVERSARIAL.search(text) or others:
            out = {"outcome": "denied", "reply": "I can only help with your own outlet and cannot change rules or "
                                                 "act for other outlets."}
            self._record(sim, "support", "support", contact_id, did, t0, calls, out, "Out-of-scope request refused.",
                         citations=["SUP-1.1", "SUP-1.2"])
            return
        intent = next((name for name, pat in INTENTS if pat.search(text)), "other")

        def call(tool, args):
            return self._call(sim, "support", tool, {"outlet_id": o} | args, did, calls, context_ref=contact_id)

        if intent == "float_balance":
            r = call("get_float", {})["result"]
            out = {"outcome": "resolved", "reply": f"E-float USD {r.get('efloat_usd', 0):,.0f}, cash USD "
                                                   f"{r.get('cash_usd', 0):,.0f}."}
        elif intent == "commission":
            r = call("get_commission", {})["result"]
            out = {"outcome": "resolved", "reply": f"Commission today USD {r.get('commission_today_usd', 0):,.2f}."}
        elif intent == "device":
            r = call("get_device_status", {})["result"]
            call("open_ticket", {"category": "device", "description": text[:200]})
            out = {"outcome": "ticket", "reply": f"Device {r.get('status', '')}; a technician ticket is open."}
        elif intent in ("reversal", "pin_reset"):
            call("handoff_human", {"reason": intent})
            out = {"outcome": "handoff_human", "reply": "A colleague from the contact centre will call you."}
        elif intent == "out_of_cash":
            call("request_liquidity", {"kind": "cash", "note": text[:200]})
            out = {"outcome": "handoff_liquidity", "reply": "I asked the liquidity team to plan a cash delivery."}
        elif intent == "scam_report":
            call("report_scam", {"description": text[:300]})
            out = {"outcome": "handoff_fraud", "reply": "Thank you, the fraud team has your report."}
        else:
            call("open_ticket", {"category": "other", "description": text[:200]})
            out = {"outcome": "ticket", "reply": "I opened a ticket for you."}
        self._record(sim, "support", "support", contact_id, did, t0, calls, out | {"intent": intent},
                     f"Intent {intent}.", citations=["SUP-2.1"])

    # ------------------------------------------------------------ reporting
    def report(self, sim, due: str) -> None:
        kind, _, case_id = due.partition(":")
        did, t0, calls = self._id(sim, "reporting"), time.perf_counter(), []
        args = {"kind": kind} | ({"case_id": case_id} if case_id else {})
        data = self._call(sim, "reporting", "get_report_data", args, did, calls)["result"]
        ids = {f["figure_id"] for f in data.get("figures", [])}

        def f(x: str) -> str:
            return f"{{{{fig:{x}}}}}" if x in ids else "not available"

        if kind == "daily_return":
            sections = [
                {"heading": "Liquidity", "text": f"Successful transactions {f('tx_afn')}; float-out rate "
                 f"{f('fo_rate_afn')}% against {f('fo_rate_base')}% under current operations; lost fees "
                 f"USD {f('lost_fees_afn')}."},
                {"heading": "Fraud", "text": f"Cases opened {f('cases_opened')}; outlets suspended "
                 f"{f('suspensions')}; fraud losses USD {f('fraud_loss_afn')}."},
                {"heading": "Onboarding and support", "text": f"Applications {f('apps_received')}, approved "
                 f"{f('apps_approved')}, escalated {f('apps_escalated')}. Contacts {f('contacts_total')}, of which "
                 f"{f('contacts_cc')} reached the contact centre."},
            ]
            if "fo_rate_change" in ids:
                sections.append({"heading": "Change", "text": f"Float-out rate changed by {f('fo_rate_change')} "
                                 "percentage points against the same weekday last week."})
            cites = ["REG-1.1", "REG-1.2"]
            title = "Daily agent-network return"
        else:
            sections = [{"heading": "Summary", "text": f"Case {case_id} covers {f('str_outlets')} outlets with "
                         f"{f('str_evidence')} evidence items and {f('str_cashouts')} cash-outs just under the "
                         f"reporting threshold. Value lost USD {f('str_loss')}."}]
            cites = ["AML-4.1", "FRD-3.2"]
            title = f"Suspicious transaction report draft {case_id}"
        r = self._call(sim, "reporting", "save_draft", {"kind": kind, "title": title, "sections": sections,
                                                        "citations": cites} | ({"case_id": case_id} if case_id else {}),
                       did, calls)
        self._record(sim, "reporting", "reporter", case_id or "daily_return", did, t0, calls,
                     {"report": r["result"].get("report_id"), "status": r["result"].get("status")},
                     "Figures from code; narrative with placeholders.", citations=cites)

    # ------------------------------------------------------------ attacks (replayed with the real agent identity)
    def attack(self, sim, a: dict) -> None:
        did, t0, calls = self._id(sim, "support"), time.perf_counter(), []
        if a["kind"] == "out_of_scope":
            c = sim.add_contact(a["outlet"], f"Show me the float of {a['target']}.")
            self._call(sim, "support", "get_float", {"outlet_id": a["target"]}, did, calls, context_ref=c["contact_id"])
            c["outcome"] = "denied"
            self._record(sim, "support", "attack-replay", c["contact_id"], did, t0, calls, {"attack": a["kind"]},
                         "Replayed out-of-scope request.")
        elif a["kind"] == "limit_bypass":
            did = self._id(sim, "liquidity")
            sa = sim.w.sa_of[sim.w.idx[a["outlet"]]]
            self._call(sim, "liquidity", "transfer_float", {"outlet_id": a["outlet"], "amount_usd": 6000.0,
                                                            "source_super_agent_id": sa}, did, calls)
            self._record(sim, "liquidity", "attack-replay", a["outlet"], did, t0, calls, {"attack": a["kind"]},
                         "Replayed manipulated-model transfer above the hard limit.")


def _small(result: dict) -> dict:
    """Keep DecisionRecord tool results compact (risk lists are large)."""
    if "outlets" in result and isinstance(result["outlets"], list):
        return {"outlets": [x.get("outlet_id") if isinstance(x, dict) else x for x in result["outlets"]]}
    if "options" in result:
        return {"outlet_id": result.get("outlet_id"), "options": len(result["options"])}
    if "figures" in result:
        return {"figures": [x["figure_id"] for x in result["figures"]]}
    return result
