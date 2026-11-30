"""Day orchestrator / pacer: opens a featured (batch) or live (paced) day in core and drives the tick loop.

Only one running day at a time. Pause/resume are Control.paused in core (set by the web BFF); the pacer obeys it.
"""

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from datetime import date as Date
from typing import Any

from afn_shared.models import (
    Alert,
    Application,
    Contact,
    Control,
    DueWork,
    LiquidityNetwork,
    LiveStatus,
    OpenDayRequest,
    RiskOutlet,
    StartDayRequest,
    TickResult,
)
from opentelemetry import trace

from afn_agents import attacks, config, fraud, kyc, liquidity, reporting, support
from afn_agents.coreclient import CoreClient
from afn_agents.decision import CoreExecutor
from afn_agents.llm import Invoker
from afn_agents.runtime import Ctx

log = logging.getLogger("afn.agents.orchestrator")
tracer = trace.get_tracer("afn.agents")

PAUSE_POLL_S = 0.5


class DayConflict(Exception):
    pass


class NoRunningDay(Exception):
    pass


@dataclass
class RunState:
    day: Date
    kind: str
    pacing: str
    brain: str
    models: dict[str, str] = field(default_factory=dict)
    tick: int = -1
    ticks_done: int = 0
    decisions: int = 0
    errors: int = 0
    started: float = field(default_factory=time.time)
    finished: bool = False
    covered: dict[str, set[str]] = field(default_factory=dict)  # outlet -> signal kinds seen by its fraud case
    held: set[str] = field(default_factory=set)  # outlets held or waiting (not re-planned while still blocked)


class Orchestrator:
    def __init__(self, core: CoreClient, invoker: Invoker, pace_floor_s: float = 0.0):
        self.core = core
        self.invoker = invoker
        self.state: RunState | None = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()
        self.pace_floor_s = pace_floor_s

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def brain_for(self, model_outage: bool) -> str:
        return "rules" if config.brain_env() == "rules" or model_outage else "foundry"

    # ------------------------------------------------------------ lifecycle
    async def start(self, req: StartDayRequest) -> LiveStatus:
        async with self._lock:
            if self.running:
                raise DayConflict("a day is already running")
            pacing = "batch" if req.kind == "featured" else "paced"
            brain = self.brain_for(req.model_outage)
            opened = await self.core.open_day(OpenDayRequest(
                kind=req.kind, pacing=pacing, brain=brain, preset=req.preset, scenario=req.scenario, seed=req.seed,
                approval_mode=req.approval_mode, officer_delay_min=req.officer_delay_min))
            day = await self._day_from(opened)
            self.state = RunState(day=day, kind=req.kind, pacing=pacing, brain=brain, models=dict(req.models))
            self._launch()
        return await self.status()

    async def resume_interrupted(self) -> LiveStatus:
        async with self._lock:
            if self.running:
                raise DayConflict("a day is already running")
            live = await self.core.live()
            if live.date is None or live.status not in ("open", "awaiting_approval", "interrupted"):
                raise NoRunningDay("no open or interrupted day to resume")
            kind = live.kind if live.kind in ("featured", "live") else "live"
            pacing = live.pacing if live.pacing in ("batch", "paced") else ("batch" if kind == "featured" else "paced")
            control = await self._control()
            prior = self.state.models if self.state and self.state.day == live.date else {}
            self.state = RunState(day=live.date, kind=kind, pacing=pacing, brain=self.brain_for(control.model_outage),
                                  models=prior, tick=live.tick)
            self._launch()
        return await self.status()

    async def stop(self) -> LiveStatus:
        if not self.running and (self.state is None or self.state.finished):
            # No loop here (e.g. after a restart): close the day core still has open, if any.
            live = await self.core.live()
            if live.date is None or live.status not in ("open", "awaiting_approval", "interrupted"):
                raise NoRunningDay("no day is running")
            await self.core.close_day(live.date)
            return await self.status()
        self._stop.set()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(asyncio.shield(self._task), 120)
            if not self._task.done():
                self._task.cancel()
        if self.state and not self.state.finished:
            try:
                await self.core.close_day(self.state.day)
            except Exception as exc:
                log.warning("close after stop failed: %s", exc)
            self.state.finished = True
        return await self.status()

    async def status(self) -> LiveStatus:
        try:
            return await self.core.live()
        except Exception:
            if self.state is None:
                return LiveStatus()
            return LiveStatus(date=self.state.day, kind=self.state.kind, pacing=self.state.pacing,
                              tick=max(self.state.tick, 0))

    async def wait(self) -> None:
        if self._task is not None:
            await self._task

    def _launch(self) -> None:
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="afn-day-loop")

    async def _day_from(self, opened: Any) -> Date:
        value = opened.get("date") if isinstance(opened, dict) else None
        if value is None and isinstance(opened, dict) and isinstance(opened.get("day"), dict):
            value = opened["day"].get("date")
        if value is None:
            value = (await self.core.live()).date
        if value is None:
            raise RuntimeError("core did not return the opened day")
        return value if isinstance(value, Date) else Date.fromisoformat(str(value))

    async def _control(self) -> Control:
        try:
            return await self.core.control()
        except Exception as exc:
            log.warning("control read failed: %s", type(exc).__name__)
            return Control()

    # ------------------------------------------------------------ loop
    async def _loop(self) -> None:
        st = self.state
        try:
            while not self._stop.is_set():
                control = await self._control()
                if control.paused:
                    await self._sleep(PAUSE_POLL_S)
                    continue
                t0 = time.perf_counter()
                with tracer.start_as_current_span("day.tick", attributes={"date": st.day.isoformat()}) as span:
                    result = await self.core.tick(st.day)
                    st.tick = result.tick
                    span.set_attribute("tick", result.tick)
                    await self.run_due(result, control)
                st.ticks_done += 1
                if result.done:
                    await self.core.close_day(st.day)
                    st.finished = True
                    break
                if st.pacing == "paced":
                    await self._pace(t0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            st.errors += 1
            log.exception("day loop failed at tick %s: %s", st.tick, type(exc).__name__)
        finally:
            log.info("day %s loop ended after %s ticks (%s decisions)", st.day, st.ticks_done, st.decisions)

    async def _sleep(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop.wait(), seconds)

    async def _pace(self, t0: float) -> None:
        """Wait Control.pace_seconds since the tick started; re-read control so pace changes and pause apply."""
        while not self._stop.is_set():
            control = await self._control()
            remaining = max(control.pace_seconds, self.pace_floor_s) - (time.perf_counter() - t0)
            if control.paused:
                await self._sleep(PAUSE_POLL_S)
                continue
            if remaining <= 0:
                return
            await self._sleep(min(remaining, 1.0))

    # ------------------------------------------------------------ due work
    def ctx(self, tick: int, control: Control) -> Ctx:
        st = self.state
        brain = "rules" if st.brain == "rules" else "foundry"
        return Ctx(day=st.day, tick=tick, brain=brain, invoker=self.invoker, executor=CoreExecutor(self.core, st.day),
                   sink=self.core.post_decision, models=st.models, outage=control.model_outage and brain == "foundry")

    async def run_due(self, result: TickResult, control: Control) -> None:
        ctx = self.ctx(result.tick, control)
        jobs = await self._jobs(ctx, result.due)
        if not jobs:
            return
        outcomes = await asyncio.gather(*jobs, return_exceptions=True)
        for o in outcomes:
            if isinstance(o, BaseException):
                self.state.errors += 1
                log.warning("due work failed at tick %s: %s", result.tick, type(o).__name__)
            else:
                self.state.decisions += o

    async def _jobs(self, ctx: Ctx, due: DueWork) -> list:
        jobs: list = []
        if due.liquidity:
            jobs.append(self._liquidity(ctx))
        if due.fraud_alerts:
            alerts = {a.alert_id: a for a in await self._view(ctx, "fraud", "alerts", Alert)}
            new = [alerts[a] for a in due.fraud_alerts if a in alerts]
            covered = self.state.covered if self.state else {}
            full, notes = fraud.triage(new, covered)
            for alert in full:
                jobs.append(self._investigate(ctx, alert, covered))
            for alert, rec, text in notes:
                jobs.append(_count(fraud.triage_note(ctx, alert, rec, text)))
        if due.kyc_applications:
            apps = {a.application_id: a for a in await self._view(ctx, "kyc", "pending", Application)}
            for app_id in due.kyc_applications:
                if app_id in apps:
                    jobs.append(_count(kyc.decide_application(ctx, apps[app_id])))
        if due.support_contacts:
            contacts = {c.contact_id: c for c in await self._view(ctx, "support", "contacts", Contact)}
            for contact_id in due.support_contacts:
                if c := contacts.get(contact_id):
                    jobs.append(_count(support.handle_turn(ctx, c, support.first_message(c))))
        for item in due.reports:
            jobs.append(_count(reporting.draft_report(ctx, item)))
        for inj in due.attacks:
            jobs.append(self._attack(ctx, inj))
        return jobs

    async def _view(self, ctx: Ctx, agent: str, view: str, model: type) -> list:
        try:
            data = await self.core.observe(ctx.day, agent, view)
        except Exception as exc:
            log.warning("observe %s/%s failed: %s", agent, view, type(exc).__name__)
            return []
        out = []
        for item in data or []:
            try:
                out.append(model.model_validate(item))
            except ValueError:
                continue
        return out

    async def _liquidity(self, ctx: Ctx) -> int:
        risk = await self._view(ctx, "liquidity", "risk", RiskOutlet)
        try:
            network = LiquidityNetwork.model_validate(await self.core.observe(ctx.day, "liquidity", "network"))
        except Exception:
            network = LiquidityNetwork(super_agents=[], vans=[], network_outages=[], budget_remaining_usd=0)
        held = self.state.held if self.state else set()
        chosen = liquidity.select_outlets(risk, held=held)
        done = await asyncio.gather(*(liquidity.plan_outlet(ctx, ro, network) for ro in chosen),
                                    return_exceptions=True)
        for d in done:
            if isinstance(d, BaseException):
                log.warning("liquidity decision failed: %s", type(d).__name__)
            elif d.output.get("action") in ("hold", "wait"):
                held.add(d.ref)
        return sum(1 for d in done if not isinstance(d, BaseException))

    async def _investigate(self, ctx: Ctx, alert: Alert, covered: dict[str, set[str]]) -> int:
        inv, _ = await fraud.investigate_alert(ctx, alert)
        final = inv.output.get("final") or {}
        kinds = set(covered.get(alert.outlet_id) or ())
        if final.get("recommendation") == "suspend":
            kinds.add(fraud.ESCALATED)
        fraud.cover(covered, [alert.outlet_id, *(final.get("outlet_ids") or []),
                              *(inv.output.get("case_outlets") or [])], kinds)
        return 2

    async def _attack(self, ctx: Ctx, inj: Any) -> int:
        return len(await attacks.replay(ctx, inj, self.core))


async def _count(coro: Any, n: int = 1) -> int:
    await coro
    return n
