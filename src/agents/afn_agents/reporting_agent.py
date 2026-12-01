"""Reporting agent (L4, drafts only): generate, then verify.

observe the figures code computed → draft the narrative with {placeholders} → verify (code) → retry once with the
problem → save the draft. A person submits it to the regulator, outside AFN.
"""

import json
import re

from afn_agents.foundry import ContentBlocked, ModelUnavailable
from afn_agents.runtime import Ctx, Flow

TEMPLATES = {
    "cbk": ("Daily agent-network return for {date} (REG-1.1). The network processed {transactions} transactions "
            "worth {value_usd}. Float-outs: {float_outs} ({float_out_rate}), with lost fees of {lost_fees_usd}. "
            "Fraud losses were {fraud_loss_usd}; {cases_opened} cases were opened and {suspensions} outlets "
            "suspended. Onboarding: {applications} applications received and {outlets_approved} outlets approved. "
            "Outlet contacts reaching staff: {contacts}. Every figure is computed by code (REG-1.2)."),
    "str": ("Suspicious transaction report draft, case {case_id}, {date} (AML-4.1). Outlets {outlets} "
            "({outlet_count} in total) were suspended by a compliance officer after an investigation supported by "
            "{evidence_count} evidence items, with {value_at_stake_usd} at stake. Submission to the Financial "
            "Reporting Centre is done by an authorised person (REG-2.1)."),
}


def verify(text: str, figures: dict) -> str | None:
    used = set(re.findall(r"\{(\w+)\}", text))
    if used - set(figures):
        return f"unknown placeholder {sorted(used - set(figures))[0]}"
    bare = re.sub(r"\{\w+\}", "", text)
    bare = re.sub(r"\b[A-Z]{2,4}-[\d.]+\b|\b(?:OUT|CASE|ALR|RPT|SIG|EV)-[\w-]+", "", bare)
    if re.search(r"\d", bare):
        return "a number was typed instead of a placeholder"
    return None


async def handle(ctx: Ctx, llm) -> None:
    d = ctx.dec
    v = await ctx.core.observe(ctx.work.id)
    ctx.view = v
    figs = v["figures"]
    d.rec.saw = {"report": v["report_id"], "kind": v["kind"], "figures": figs}
    d.step("observe", f"{len(figs)} figures computed by code for {v['report_id']}")

    async def draft(s: dict) -> None:
        text = None
        if ctx.foundry and s.get("tries", 0) < 2:
            try:
                out = await llm.run(ctx, "reporting", json.dumps(
                    {"kind": v["kind"], "figures": {k: f["value"] for k, f in figs.items()},
                     "policy": v["policy"], "problem_with_last_draft": s.get("problem")}))
                text = out["narrative"]
            except (ModelUnavailable, ContentBlocked) as exc:
                d.fallback(str(exc))
        if text is None:
            text = TEMPLATES[v["kind"]]
            s["template"] = True
        s["text"] = text
        s["tries"] = s.get("tries", 0) + 1
        d.step("draft", ("Template" if s.get("template") else "Model") + f" draft, attempt {s['tries']}")
        s["next"] = "verify"

    async def check(s: dict) -> None:
        problem = verify(s["text"], figs)
        d.step("verify", "Every number is a verified figure" if not problem else f"Blocked: {problem}",
               ok=problem is None)
        if problem and not s.get("template"):
            s["problem"] = problem
            s["next"] = "draft"
        else:
            s["next"] = "save"

    async def save(s: dict) -> None:
        res = await ctx.act("save_draft", {"report_id": v["report_id"], "narrative": s["text"][:4000]})
        s["verdict"] = res.verdict
        d.step("save", f"{res.verdict}: {res.message}", ok=res.verdict != "refused", checks=res.checks)

    flow = (Flow("reporting").step("draft", draft).step("verify", check).step("save", save, True)
            .edge("draft", "verify").edge("verify", "draft").edge("verify", "save"))
    s = await flow.run({})
    d.rec.choice = {"narrative": s["text"]}
    name = "CBK daily return" if v["kind"] == "cbk" else "suspicious transaction report"
    prefix = "Shadow: " if s.get("verdict") == "shadow" else ""
    d.finish(f"{prefix}Reporting agent drafted the {name}; every figure verified. A person submits it"
             if s.get("verdict") in ("executed", "shadow") else f"Reporting agent's draft was blocked: "
             f"{s.get('problem', 'unverified')}")
