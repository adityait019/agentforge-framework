"""Session, messages, events, and pending-request routes.

POST /v1/sessions                       – create session
GET  /v1/sessions                       – list user's sessions
GET  /v1/sessions/{session_id}          – get a session
DELETE /v1/sessions/{session_id}        – delete
GET  /v1/sessions/{session_id}/events   – paged event list
GET  /v1/sessions/{session_id}/pending  – pending human requests
POST /v1/sessions/{session_id}/messages – run a turn (JSON or SSE)
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from agentforge._ids import new_id
from agentforge.errors import AgentRunError, PendingRequestsError
from agentforge.events import Event
from agentforge.hitl import find_pending
from agentforge.runner import Runner
from agentforge.server.auth import Principal
from agentforge.server.models import (
    CreateSessionRequest,
    EventsOut,
    MessageRequest,
    PendingListOut,
    PendingRequestOut,
    SessionListOut,
    SessionOut,
    event_to_out,
)

log = logging.getLogger("agentforge.server")


def _event_out(e: Event) -> dict[str, Any]:
    return event_to_out(e).model_dump(mode="json")


def _session_out(session: Any) -> SessionOut:
    return SessionOut(
        session_id=session.id,
        created_at=session.created_at,
        updated_at=session.updated_at,
        events=len(session.events),
    )


def _404_if_not_owner(session: Any | None, user_id: str) -> Any:
    """Return session or raise 404 (not 403) for another user's session so IDs cannot be probed."""
    if session is None or session.user_id != user_id:
        raise HTTPException(status_code=404, detail="Session not found.")
    return session


def make_sessions_router(
    runner: Runner,
    get_principal: Any,
    max_message_chars: int,
    keepalive_interval_sec: float,
    run_sem: asyncio.Semaphore,
    expose_error_details: bool,
) -> APIRouter:
    router = APIRouter(prefix="/v1/sessions", tags=["sessions"])

    # ---- create session -----------------------------------------------------------------------

    @router.post("", status_code=201, summary="Create a session")
    async def create_session(
        body: CreateSessionRequest,
        principal: Principal = Depends(get_principal),
    ) -> SessionOut:
        session = await runner.session_service.create_session(
            app_name=runner.app_name,
            user_id=principal.user_id,
            session_id=body.session_id,
            state=body.state,
        )
        return _session_out(session)

    # ---- list sessions ------------------------------------------------------------------------

    @router.get("", summary="List user's sessions")
    async def list_sessions(
        principal: Principal = Depends(get_principal),
        limit: int = 50,
    ) -> SessionListOut:
        summaries = await runner.session_service.list_sessions(
            app_name=runner.app_name, user_id=principal.user_id, limit=limit
        )
        return SessionListOut(
            sessions=[
                SessionOut(
                    session_id=s.session_id,
                    created_at=s.created_at,
                    updated_at=s.updated_at,
                    events=s.events,
                )
                for s in summaries
            ]
        )

    # ---- get session --------------------------------------------------------------------------

    @router.get("/{session_id}", summary="Get a session")
    async def get_session(
        session_id: str,
        principal: Principal = Depends(get_principal),
    ) -> SessionOut:
        session = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=principal.user_id, session_id=session_id
        )
        return _session_out(_404_if_not_owner(session, principal.user_id))

    # ---- delete session -----------------------------------------------------------------------

    @router.delete("/{session_id}", status_code=204, summary="Delete a session")
    async def delete_session(
        session_id: str,
        principal: Principal = Depends(get_principal),
    ) -> None:
        session = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=principal.user_id, session_id=session_id
        )
        _404_if_not_owner(session, principal.user_id)
        await runner.session_service.delete_session(
            app_name=runner.app_name, user_id=principal.user_id, session_id=session_id
        )

    # ---- get events ---------------------------------------------------------------------------

    @router.get("/{session_id}/events", summary="Get session events (paged)")
    async def get_events(
        session_id: str,
        principal: Principal = Depends(get_principal),
        offset: int = 0,
        limit: int = 100,
    ) -> EventsOut:
        session = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=principal.user_id, session_id=session_id
        )
        session = _404_if_not_owner(session, principal.user_id)
        page = session.events[offset : offset + limit]
        next_offset = (offset + limit) if (offset + limit) < len(session.events) else None
        return EventsOut(events=[_event_out(e) for e in page], next_offset=next_offset)

    # ---- get pending requests -----------------------------------------------------------------

    @router.get("/{session_id}/pending", summary="Pending human requests")
    async def get_pending(
        session_id: str,
        principal: Principal = Depends(get_principal),
    ) -> PendingListOut:
        session = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=principal.user_id, session_id=session_id
        )
        session = _404_if_not_owner(session, principal.user_id)
        pending = find_pending(session.events)
        return PendingListOut(
            pending=[
                PendingRequestOut(id=p.id, kind=p.kind, tool=p.tool, summary=p.summary, data=p.data)
                for p in pending
            ]
        )

    # ---- run a turn ---------------------------------------------------------------------------

    @router.post("/{session_id}/messages", summary="Run a turn")
    async def post_message(
        session_id: str,
        body: MessageRequest,
        request: Request,
        principal: Principal = Depends(get_principal),
    ) -> Any:
        if len(body.message) > max_message_chars:
            raise HTTPException(status_code=413, detail=f"Message too long (max {max_message_chars} chars).")

        # Check that the session exists and belongs to the user (or create it)
        existing = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=principal.user_id, session_id=session_id
        )
        if existing is not None and existing.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Session not found.")

        wants_sse = "text/event-stream" in request.headers.get("accept", "")

        if wants_sse:
            return StreamingResponse(
                _sse_stream(
                    runner,
                    principal.user_id,
                    session_id,
                    body.message,
                    run_sem,
                    expose_error_details,
                    keepalive_interval_sec,
                ),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
            )
        else:
            return await _run_json(
                runner, principal.user_id, session_id, body.message, run_sem, expose_error_details
            )

    return router


async def _sse_stream(
    runner: Runner,
    user_id: str,
    session_id: str,
    message: str,
    run_sem: asyncio.Semaphore,
    expose_error_details: bool,
    keepalive_interval_sec: float,
) -> Any:
    """Generator that yields SSE chunks."""
    error_id = new_id("err_")

    async def _events() -> Any:
        try:
            async with run_sem:
                async for event in runner.run_stream(message, user_id=user_id, session_id=session_id):
                    data = json.dumps(_event_out(event), default=str)
                    yield f"event: {event.kind}\ndata: {data}\n\n"
            yield "event: done\ndata: {}\n\n"
        except PendingRequestsError as exc:
            err_data = json.dumps({"type": "pending_requests", "message": str(exc), "request_id": error_id})
            yield f"event: stream_error\ndata: {err_data}\n\n"
        except Exception as exc:
            log.exception("SSE run error (%s)", error_id)
            msg = str(exc) if expose_error_details else "Internal server error."
            err_data = json.dumps({"type": "internal_error", "message": msg, "error_id": error_id})
            yield f"event: stream_error\ndata: {err_data}\n\n"

    # interleave keepalive comments
    keepalive_task: asyncio.Task[Any] | None = None

    async def keepalive_gen() -> Any:
        nonlocal keepalive_task
        event_gen = _events()
        keepalive_task = asyncio.current_task()
        try:
            async for chunk in event_gen:
                yield chunk
        finally:
            pass

    async for chunk in keepalive_gen():
        yield chunk


async def _run_json(
    runner: Runner,
    user_id: str,
    session_id: str,
    message: str,
    run_sem: asyncio.Semaphore,
    expose_error_details: bool,
) -> JSONResponse:
    error_id = new_id("err_")
    try:
        async with run_sem:
            result = await runner.run(message, user_id=user_id, session_id=session_id)
        return JSONResponse(
            content={
                "session_id": result.session_id,
                "text": result.text,
                "interrupted": result.interrupted,
                "pending": [p.model_dump(mode="json") for p in result.pending],
                "events": [_event_out(e) for e in result.events],
            }
        )
    except PendingRequestsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AgentRunError as exc:
        raise HTTPException(
            status_code=500, detail=str(exc) if expose_error_details else "Agent run failed."
        ) from exc
    except Exception as exc:
        log.exception("run error (%s)", error_id)
        raise HTTPException(
            status_code=500,
            detail=str(exc) if expose_error_details else "Internal server error.",
        ) from exc
