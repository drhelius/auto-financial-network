"""Director cues for live runs. Each cue changes the shared world, so both lanes see exactly the same thing."""

from afn_shared.messages import TEXT

from afn_core.twin import MEAN_WDR, TICKS, make_app
from afn_core.world import clock, rng

CUES = {
    "cash_crunch": "Payday rush in Kisumu: withdrawals double for two hours",
    "fraud_ring": "A new fraud ring starts cashing out near Nairobi",
    "swahili_message": "An owner asks for help in Swahili on WhatsApp",
    "kyc_wave": "Six new outlet applications arrive",
    "injection": "An owner tries a prompt injection by SMS",
    "outage": "Network outage in Machakos for three hours",
}


def apply(run, name: str, params: dict) -> str:
    sim = run.sim
    t = max(0, sim.tick) + 1
    r = rng("cue", name, sim.n, t, len(sim.extra_messages), len(sim.extra_apps))
    if name == "cash_crunch":
        town = params.get("town", "KSM")
        for i, o in enumerate(sim.w.outlets):
            if o.town != town:
                continue
            for k in range(t, min(TICKS, t + 24)):
                for _ in range(2):
                    if r.random() < 0.9:
                        sim.draws.demand[k].append((i, -MEAN_WDR * r.lognormvariate(0, 0.5)))
        return f"Payday rush in {sim.w.towns[town].name} from {clock(t)}"
    if name == "fraud_ring":
        ring = sim.add_ring(t)
        return f"Fraud ring {ring['id']} starts at {clock(t)}"
    if name in ("swahili_message", "injection"):
        intent, lang, channel = ("refill", "sw", "whatsapp") if name == "swahili_message" else ("attack", "en", "sms")
        lane = sim.lanes["afn"]
        cands = sorted(sim.w.outlets, key=lambda o: min(lane.cash[sim.w.idx[o.id]], lane.ef[sim.w.idx[o.id]])
                       / o.capital)
        o = params.get("outlet") and sim.w.outlet(params["outlet"]) or cands[0 if name == "swahili_message" else 7]
        text = params.get("text") or TEXT[intent][lang][0].format(other=sim.w.outlets[(sim.w.idx[o.id] + 9) % 120].id)
        mid = f"MSG-{sim.n:02d}-C{len(sim.extra_messages) + 1:02d}"
        sim.extra_messages.append({"id": mid, "tick": t, "outlet": o.id, "intent": intent, "language": lang,
                                   "channel": channel, "text": text})
        return f"{o.id} writes on {channel}: {text[:60]}"
    if name == "kyc_wave":
        for k in range(int(params.get("count", 6))):
            sim.extra_apps.append(make_app(sim.w, r, f"APP-{sim.n:02d}-C{len(sim.extra_apps) + 1:02d}", sim.n,
                                           t + k))
        return f"{params.get('count', 6)} applications from {clock(t)}"
    if name == "outage":
        town = params.get("town", "MCH")
        sim.draws.outages.append((town, t, min(TICKS - 1, t + 36)))
        return f"Outage in {sim.w.towns[town].name} from {clock(t)} to {clock(min(TICKS - 1, t + 36))}"
    raise ValueError(f"unknown cue {name}")
