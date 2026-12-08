"""GET /agent-card — the SEL agent card, generated from the code."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from agentforge.server.auth import Principal


def make_card_router(
    agent: Any,
    get_principal: Any,
    public_agent_card: bool,
) -> APIRouter:
    router = APIRouter(tags=["agent-card"])

    @router.get("/agent-card", summary="SEL agent card")
    async def get_agent_card(
        request: Request,
        principal: Principal | None = Depends(get_principal),
    ) -> Any:
        """Return the SEL agent card generated from the code.
        Requires auth unless ``ServerConfig.public_agent_card`` is True.
        """
        if not public_agent_card and principal is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        try:
            return agent.agent_card()
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Could not generate agent card.") from exc

    return router
