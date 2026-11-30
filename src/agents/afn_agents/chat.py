"""Live chat with the Support agent: session_id -> contact (bound outlet) + previous_response_id (in memory)."""

import uuid
from collections import OrderedDict
from dataclasses import dataclass

from afn_shared.models import ChatRequest, ChatResponse, Contact

from afn_agents import config
from afn_agents.coreclient import CoreClient
from afn_agents.decision import CoreExecutor
from afn_agents.llm import Invoker
from afn_agents.runtime import Ctx
from afn_agents.support import handle_turn

MAX_SESSIONS = 500


class SessionMismatch(Exception):
    pass


@dataclass
class Session:
    contact: Contact
    previous_response_id: str | None = None
    turns: int = 0


class ChatService:
    def __init__(self, core: CoreClient, invoker: Invoker, max_sessions: int = MAX_SESSIONS):
        self.core = core
        self.invoker = invoker
        self.sessions: OrderedDict[str, Session] = OrderedDict()
        self.max_sessions = max_sessions

    async def turn(self, req: ChatRequest, models: dict[str, str] | None = None) -> ChatResponse:
        session = self.sessions.get(req.session_id) if req.session_id else None
        if session is not None and session.contact.outlet_id != req.outlet_id:
            raise SessionMismatch("session is bound to another outlet")
        if session is None:
            contact = await self.core.create_contact(req.outlet_id, req.message)
            session_id = uuid.uuid4().hex
            session = Session(contact=contact)
            self.sessions[session_id] = session
            while len(self.sessions) > self.max_sessions:
                self.sessions.popitem(last=False)
        else:
            session_id = req.session_id
            self.sessions.move_to_end(session_id)
        live = await self.core.live()
        control = await self.core.control()
        brain = "rules" if config.brain_env() == "rules" else "foundry"
        ctx = Ctx(day=session.contact.date, tick=live.tick if live.date == session.contact.date else
                  session.contact.tick, brain=brain, invoker=self.invoker,
                  executor=CoreExecutor(self.core, session.contact.date), sink=self.core.post_decision,
                  models=models or {}, outage=control.model_outage and brain == "foundry")
        result = await handle_turn(ctx, session.contact, req.message, session.previous_response_id,
                                   extra={"session_turn": session.turns + 1, "channel": "chat"})
        session.previous_response_id = result.response_id
        session.turns += 1
        return ChatResponse(session_id=session_id, reply=result.reply, tool_calls=result.decision.tool_calls,
                            decision_id=result.decision.decision_id)
