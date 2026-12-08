"""POST /v1/sessions/{session_id}/resume — answer multiple pending requests at once."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from agentforge.errors import PendingRequestsError, SessionError
from agentforge.hitl.requests import ApprovalDecision, InputResponse
from agentforge.runner import Runner
from agentforge.server.auth import Principal
from agentforge.server.models import ResumeRequest
from agentforge.server.sse import sse_event_stream

log = logging.getLogger("agentforge.server")


def make_resume_router(
    runner: Runner,
    get_principal: Any,
    run_sem: asyncio.Semaphore,
    expose_error_details: bool,
    keepalive_interval_sec: float = 15.0,
) -> APIRouter:
    router = APIRouter(tags=["sessions"])

    @router.post(
        "/v1/sessions/{session_id}/resume",
        summary="Answer pending requests and continue a paused session",
    )
    async def resume_session(
        session_id: str,
        body: ResumeRequest,
        request: Request,
        principal: Principal = Depends(get_principal),
    ) -> Any:
        session = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=principal.user_id, session_id=session_id
        )
        if session is None or session.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Session not found.")

        # normalize raw responses
        normalized: dict[str, Any] = {}
        for k, v in body.responses.items():
            if isinstance(v, bool):
                normalized[k] = ApprovalDecision(approved=v, decided_by=principal.user_id)
            elif isinstance(v, str):
                normalized[k] = InputResponse(answer=v, answered_by=principal.user_id)
            elif isinstance(v, dict):
                if "approved" in v:
                    normalized[k] = ApprovalDecision(**{**v, "decided_by": principal.user_id})
                else:
                    normalized[k] = InputResponse(**{**v, "answered_by": principal.user_id})
            else:
                normalized[k] = v

        wants_sse = "text/event-stream" in request.headers.get("accept", "")
        if wants_sse:
            return StreamingResponse(
                sse_event_stream(
                    lambda: runner.resume_stream(
                        normalized,
                        session_id=session_id,
                        user_id=principal.user_id,
                    ),
                    run_sem=run_sem,
                    expose_error_details=expose_error_details,
                    keepalive_interval_sec=keepalive_interval_sec,
                ),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
            )

        try:
            async with run_sem:
                result = await runner.resume(normalized, session_id=session_id, user_id=principal.user_id)
            return {
                "session_id": result.session_id,
                "text": result.text,
                "interrupted": result.interrupted,
                "pending": [p.model_dump(mode="json") for p in result.pending],
            }
        except (PendingRequestsError, SessionError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            log.exception("resume error")
            raise HTTPException(
                status_code=500,
                detail=str(exc) if expose_error_details else "Internal server error.",
            ) from exc

    return router
