"""Regulatory Reporting agent (L4, drafts): code computes figures, the model writes the narrative with {{fig:<id>}}
placeholders and a period-over-period explanation, the core validator checks every number and citation."""

import re
from typing import Any

from afn_shared.models import Figure

from afn_agents.decision import Decision
from afn_agents.runtime import Ctx, data_block, decision_scope
from afn_agents.schemas import DraftSectionOut, ReportDraft

PLACEHOLDER = re.compile(r"\{\{fig:([A-Za-z0-9_.:-]+)\}\}")
POLICY_REF = re.compile(r"\b[A-Z]{2,4}-\d+(?:\.\d+)?\b")
NUMBER = re.compile(r"\d")


def parse_due(item: str) -> tuple[str, str | None]:
    if item.startswith("str:"):
        return "str", item.split(":", 1)[1] or None
    return "daily_return", None


def figures_from(result: dict[str, Any]) -> list[Figure]:
    out = []
    for f in result.get("figures", []) or []:
        try:
            out.append(Figure.model_validate(f))
        except ValueError:
            continue
    return out


def verify_draft(draft: ReportDraft, figures: list[Figure]) -> list[str]:
    """Local pre-check mirroring the core validator: placeholders must exist, no free-typed numbers."""
    known = {f.figure_id for f in figures}
    problems = []
    used = 0
    for text in [draft.title] + [s.heading for s in draft.sections] + [s.text for s in draft.sections]:
        for fid in PLACEHOLDER.findall(text):
            used += 1
            if fid not in known:
                problems.append(f"unknown figure {fid}")
        if NUMBER.search(POLICY_REF.sub("", PLACEHOLDER.sub("", text))):
            problems.append(f"free-typed number in: {text[:60]}")
    if figures and used == 0:
        problems.append("no figure placeholders")
    return problems


def _label(f: Figure) -> str:
    label = re.sub(r"\s*\([^)]*\d[^)]*\)", "", f.label)
    return label if not NUMBER.search(label) else f.figure_id.replace("_", " ")


def rules_draft(kind: str, figures: list[Figure], case_id: str | None) -> ReportDraft:
    lines = [f"- {_label(f)}: {{{{fig:{f.figure_id}}}}}" for f in figures if not f.figure_id.endswith("_prev")]
    ids = {f.figure_id for f in figures}
    changes = [f"- {_label(f)} moved from {{{{fig:{f.figure_id}_prev}}}} to {{{{fig:{f.figure_id}}}}}."
               for f in figures if f"{f.figure_id}_prev" in ids]
    sections = [DraftSectionOut(heading="Key figures", text="\n".join(lines) or "No figures available.")]
    sections.append(DraftSectionOut(heading="Period-over-period change",
                                    text="\n".join(changes) or "No comparable prior-period figures were provided."))
    if kind == "str":
        title = "Suspicious transaction report (draft)"
        sections.insert(0, DraftSectionOut(heading="Summary", text="Draft prepared from the investigation case "
                                           "for compliance review; not submitted (AML-4.1)."))
        cites = ["AML-4.1", "REG-1.2"]
    else:
        title = "Daily regulatory return (draft)"
        cites = ["REG-1.2"]
    return ReportDraft(title=title, sections=sections, citations=cites)


async def draft_report(ctx: Ctx, item: str) -> Decision:
    kind, case_id = parse_due(item)
    dec = ctx.new_decision("reporting", "reporter", ref=case_id or kind, spec="reporting")
    async with decision_scope(dec):
        args: dict[str, Any] = {"kind": kind}
        if case_id:
            args["case_id"] = case_id
        data = await dec.tool(ctx.executor, "get_report_data", args, rationale="figures computed by code")
        figures = figures_from(data.result)
        with dec.span("context"):
            dec.see(kind=kind, case_id=case_id, figures=figures, context=data.result.get("context", {}))
        prompt = "\n".join([
            f"Write the {kind.replace('_', ' ')} draft. Use only {{{{fig:<figure_id>}}}} placeholders for numbers.",
            data_block("report_data", data.result),
        ])
        result = await ctx.think("reporting", dec, prompt)
        draft = ReportDraft.model_validate(result.data) if result is not None else None
        if draft is not None and (problems := verify_draft(draft, figures)):
            dec.mark_degraded("draft failed local verification: " + "; ".join(problems[:3]))
            dec.output["rejected_model_draft"] = draft.model_dump(mode="json")
            draft = None
        if draft is None:
            draft = rules_draft(kind, figures, case_id)
        save: dict[str, Any] = {"kind": kind, "title": draft.title,
                                "sections": [s.model_dump() for s in draft.sections], "citations": draft.citations}
        if case_id:
            save["case_id"] = case_id
        resp = await dec.tool(ctx.executor, "save_draft", save, rationale="draft for human review; never submitted")
        dec.rationale = "Narrative with figure placeholders; numbers come from code and are verified by core."
        dec.citations = list(draft.citations)
        dec.output.update({"kind": kind, "title": draft.title, "verdict": resp.verdict, "rule_id": resp.rule_id,
                           "report_id": resp.result.get("report_id"),
                           "all_figures_verified": resp.verdict in ("executed", "shadow") and not verify_draft(
                               draft, figures)})
    await ctx.emit(dec)
    return dec
