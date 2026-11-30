"""Async client for the core service (the only state owner and the Policy Gateway)."""

import logging
from datetime import date as Date
from typing import Any

import httpx
from afn_shared.auth import agent_key, web_key
from afn_shared.models import (
    Contact,
    Control,
    DecisionRecord,
    LiveStatus,
    OpenDayRequest,
    TickResult,
    ToolRequest,
    ToolResponse,
)

from afn_agents import config

log = logging.getLogger("afn.agents.core")

# Key used for the day lifecycle (core treats any agent key as actor "system" for POST /days, tick and close).
LIFECYCLE_AGENT = "liquidity"


class CoreError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"core {status}: {detail}")
        self.status = status
        self.detail = detail


class CoreClient:
    def __init__(self, base_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None,
                 timeout: float = 60):
        self._http = httpx.AsyncClient(base_url=base_url or config.core_url(), transport=transport, timeout=timeout)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, key: str, json: Any = None, params: dict | None = None) -> Any:
        resp = await self._http.request(method, path, headers={"X-AFN-Key": key}, json=json, params=params)
        if resp.status_code >= 400:
            raise CoreError(resp.status_code, resp.text[:500])
        return resp.json() if resp.content else None

    # ------------------------------------------------------------ day lifecycle
    async def open_day(self, req: OpenDayRequest) -> dict[str, Any]:
        return await self._request("POST", "/days", agent_key(LIFECYCLE_AGENT), json=req.model_dump(mode="json")) or {}

    async def tick(self, day: Date) -> TickResult:
        data = await self._request("POST", f"/days/{day.isoformat()}/tick", agent_key(LIFECYCLE_AGENT))
        return TickResult.model_validate(data)

    async def close_day(self, day: Date) -> Any:
        return await self._request("POST", f"/days/{day.isoformat()}/close", agent_key(LIFECYCLE_AGENT))

    async def live(self) -> LiveStatus:
        return LiveStatus.model_validate(await self._request("GET", "/live", web_key()) or {})

    async def control(self) -> Control:
        return Control.model_validate(await self._request("GET", "/control", web_key()) or {})

    async def world(self) -> dict[str, Any]:
        return await self._request("GET", "/world", agent_key(LIFECYCLE_AGENT)) or {}

    # ------------------------------------------------------------ agent paths
    async def observe(self, day: Date, agent: str, view: str) -> Any:
        return await self._request("GET", f"/days/{day.isoformat()}/observe/{agent}/{view}", agent_key(agent))

    async def tool(self, day: Date, agent: str, tool: str, req: ToolRequest) -> ToolResponse:
        resp = await self._http.post(
            f"/days/{day.isoformat()}/tools/{tool}",
            headers={"X-AFN-Key": agent_key(agent)},
            json=req.model_dump(mode="json"),
        )
        try:
            body = resp.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and "verdict" in body:
            return ToolResponse.model_validate(body)
        # Non-gateway failure (auth, validation, outage): surface as a denial so the agent never assumes success.
        detail = body.get("detail") if isinstance(body, dict) else resp.text[:300]
        rule = body.get("rule_id") if isinstance(body, dict) else None
        return ToolResponse(verdict="denied", rule_id=rule or f"HTTP_{resp.status_code}", message=str(detail)[:300])

    async def post_decision(self, record: DecisionRecord) -> None:
        await self._request("POST", f"/days/{record.date.isoformat()}/decisions", agent_key(record.agent),
                            json=record.model_dump(mode="json"))

    async def create_contact(self, outlet_id: str, message: str) -> Contact:
        data = await self._request("POST", "/contacts", agent_key("support"),
                                   json={"outlet_id": outlet_id, "message": message})
        return Contact.model_validate(data)
