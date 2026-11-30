"""Report figures (computed by code) and the draft validator (every number and citation must verify)."""

import re

FIG = re.compile(r"\{\{fig:([A-Za-z0-9_]+)\}\}")
ALLOWED = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),  # ISO dates
    re.compile(r"\b\d{1,2}:\d{2}\b"),  # times
    re.compile(r"\b[A-Z]{2,4}-\d+(?:\.\d+)+\b"),  # policy section IDs (FRD-3.2)
    re.compile(r"\b(?:OUT|CASE|APP|CON|APR|ALR|RING|BEN|SA|VAN|DEV|SIM|RPT)(?:-[A-Za-z0-9]+)+\b"),  # entity IDs
    re.compile(r"\bEV\d+\b"),
]
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def fig(figure_id: str, label: str, value: float | int | None, unit: str, source: str) -> dict:
    return {"figure_id": figure_id, "label": label, "value": round(float(value or 0), 4), "unit": unit,
            "source": source}


def daily_figures(sim, prev: dict | None, mape: dict | None) -> list[dict]:
    k = sim.kpis()
    a, b = k["afn"], k["baseline"]
    cases = list(sim.cases.values())
    apps = list(sim.applications.values())
    figs = [
        fig("tx_afn", "Successful transactions (AFN lane)", a["transactions"], "count", "engine lane counters"),
        fig("value_afn", "Transaction value (AFN lane)", a["transactions_value_usd"], "USD", "engine lane counters"),
        fig("fo_afn", "Float-outs (AFN lane)", a["floatouts"], "count", "failed transactions, AFN lane"),
        fig("fo_base", "Float-outs (baseline)", b["floatouts"], "count", "failed transactions, baseline lane"),
        fig("fo_rate_afn", "Float-out rate (AFN lane)", a["floatout_rate"] * 100, "%", "float-outs / attempts"),
        fig("fo_rate_base", "Float-out rate (baseline)", b["floatout_rate"] * 100, "%", "float-outs / attempts"),
        fig("lost_fees_afn", "Lost fees (AFN lane)", a["lost_fees_usd"], "USD", "1.5% of failed value (ASSUMED)"),
        fig("fraud_loss_afn", "Fraud losses (AFN lane)", a["fraud_loss_usd"], "USD", "successful fraud cash-outs"),
        fig("fraud_loss_base", "Fraud losses (baseline)", b["fraud_loss_usd"], "USD", "successful fraud cash-outs"),
        fig("cases_opened", "Fraud cases opened", len(cases), "count", "cases table"),
        fig("suspensions", "Outlets suspended by approval", sum(len(c["outlets"]) for c in cases
                                                                  if c["status"] == "approved"), "count",
            "approved suspension cases"),
        fig("apps_received", "Applications received", len(apps), "count", "applications table"),
        fig("apps_approved", "Applications approved", sum(1 for x in apps if x["status"] == "approved"), "count",
            "applications table"),
        fig("apps_escalated", "Applications escalated", sum(1 for x in apps if x["status"] == "escalated"), "count",
            "applications table"),
        fig("contacts_total", "Support contacts", a["contacts_total"], "count", "contacts table"),
        fig("contacts_cc", "Contacts reaching the contact centre", a["contacts_to_contact_centre"], "count",
            "handoffs to humans plus unresolved"),
        fig("interventions", "Liquidity interventions (AFN lane)", a["interventions"], "count", "transfers and vans"),
        fig("intervention_cost", "Intervention cost (AFN lane)", a["intervention_cost_usd"], "USD",
            "transfer fees and van trips"),
    ]
    if prev:
        p = prev.get("afn", {})
        prev_rate = p.get("floatout_rate", 0) * 100
        figs.append(fig("fo_rate_prev", "Float-out rate, same weekday last week (AFN lane)", prev_rate, "%",
                        "stored day summary"))
        figs.append(fig("fo_rate_change", "Change in float-out rate vs last week", a["floatout_rate"] * 100 - prev_rate,
                        "pp", "fo_rate_afn minus fo_rate_prev"))
    if mape and mape.get("outlet_hour_mape") is not None:
        figs.append(fig("forecast_mape", "Forecast error (outlet-hour MAPE, previous day)",
                        mape["outlet_hour_mape"] * 100, "%", "seasonal forecast vs actual"))
    return figs


def str_figures(sim, case: dict, loss: float) -> list[dict]:
    cashouts = sum(1 for o in case["outlets"] for x in sim.signals["large"].get(o, []) if 900 <= x[1] < 1000)
    return [
        fig("str_outlets", "Outlets in the case", len(case["outlets"]), "count", "case record"),
        fig("str_loss", "Value lost to the ring today (AFN lane)", loss, "USD", "successful fraud cash-outs"),
        fig("str_evidence", "Evidence items", len(case["evidence"]), "count", "case evidence"),
        fig("str_cashouts", "Cash-outs between USD 900 and 1,000", cashouts, "count", "transaction signals"),
        fig("str_confidence", "Investigator confidence", (case.get("confidence") or 0) * 100, "%", "case record"),
    ]


def validate(title: str, sections: list[dict], citations: list[str], figure_ids: set[str], knowledge) -> dict:
    verified, total, problems = 0, 0, []
    texts = [title] + [s.get("heading", "") for s in sections] + [s.get("text", "") for s in sections]
    for text in texts:
        for m in FIG.finditer(text):
            total += 1
            if m.group(1) in figure_ids:
                verified += 1
            else:
                problems.append(f"Unknown figure {m.group(1)}")
        rest = FIG.sub(" ", text)
        for pat in ALLOWED:
            rest = pat.sub(" ", rest)
        for m in NUMBER.finditer(rest):
            total += 1
            problems.append(f"Literal number '{m.group(0)}' outside a figure placeholder")
    for c in citations:
        total += 1
        if knowledge.known(c):
            verified += 1
        else:
            problems.append(f"Unknown citation {c}")
    return {"verified": verified, "total": total, "problems": problems}
