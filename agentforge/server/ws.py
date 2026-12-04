"""WebSocket handler for /v1/ws.

Protocol (all messages are JSON objects with a ``type`` field):

Client -> Server
    auth:   {"type": "auth", "token": "..."} — must be first if not in Authorization header
    run:    {"type": "run", "message": "...", "session_id": "...", "user_id": "..."}
    resume: {"type": "resume", "session_id": "...", "responses": {"req_id": true/false/"answer"}}
    ping:   {"type": "ping"}

Server -> Client
    authed: {"type": "authed", "user_id": "..."}
    event:  {"type": "event", "session_id": "...", "event": {...}}
    done:   {"type": "done", "session_id": "..."}
    pong:   {"type": "pong"}
    error:  {"type": "error", "message": "...", "error_id": "..."}
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket, WebSocketDisconnect

from agentforge._ids import new_id
from agentforge.hitl.requests import ApprovalDecision, InputResponse
from agentforge.runner import Runner
from agentforge.server.auth import Authenticator, Principal
from agentforge.server.config import ServerConfig

log = logging.getLogger("agentforge.server")


async def ws_handler(
    websocket: WebSocket,
    runner: Runner,
    auth: Authenticator,
    config: ServerConfig,
) -> None:
    """Main WebSocket handler. Attach to ``/v1/ws``."""
    await websocket.accept()
    principal: Principal | None = None
    active_runs: int = 0

    # --- helper send functions -------------------------------------------------------------------

    async def send(data: dict) -> None:  # type: ignore[type-arg]
        try:
            await websocket.send_text(json.dumps(data, default=str))
        except Exception:
            pass

    async def send_error(msg: str, error_id: str | None = None) -> None:
        eid = error_id or new_id("err_")
        await send({"type": "error", "message": msg, "error_id": eid})

    # --- check Authorization header on connect ---------------------------------------------------

    auth_header = websocket.headers.get("Authorization") or websocket.headers.get("X-Api-Key")
    if auth_header:
        if auth_header.lower().startswith("bearer "):
            auth_header = auth_header[7:]
        principal = await auth.authenticate_token(auth_header)
        if principal:
            await send({"type": "authed", "user_id": principal.user_id})

    # --- message loop ---------------------------------------------------------------------------

    try:
        while True:
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=60.0)
            except asyncio.TimeoutError:
                await send({"type": "ping"})
                continue
            except WebSocketDisconnect:
                break

            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await send_error("Invalid JSON.")
                continue

            msg_type = msg.get("type")

            # -- auth --
            if msg_type == "auth":
                token = msg.get("token", "")
                principal = await auth.authenticate_token(token)
                if principal is None:
                    await send_error("Invalid token.")
                else:
                    await send({"type": "authed", "user_id": principal.user_id})
                continue

            # -- ping --
            if msg_type == "ping":
                await send({"type": "pong"})
                continue

            # -- require auth for everything else --
            if principal is None:
                await send_error("Not authenticated. Send {\"type\": \"auth\", \"token\": \"...\"} first.")
                continue

            # -- run --
            if msg_type == "run":
                if active_runs >= config.ws_max_runs_per_connection:
                    await send_error("Too many concurrent runs on this connection.")
                    continue
                message = msg.get("message", "")
                if not message:
                    await send_error("run: 'message' is required.")
                    continue
                if len(message) > config.max_message_chars:
                    await send_error(f"Message too long (max {config.max_message_chars} chars).")
                    continue
                session_id = msg.get("session_id")
                active_runs += 1
                asyncio.create_task(
                    _do_run(
                        websocket=websocket,
                        send=send,
                        send_error=send_error,
                        runner=runner,
                        principal=principal,
                        message=message,
                        session_id=session_id,
                        on_done=lambda: None,
                    )
                )
                continue

            # -- resume --
            if msg_type == "resume":
                session_id = msg.get("session_id")
                if not session_id:
                    await send_error("resume: 'session_id' is required.")
                    continue
                raw_responses = msg.get("responses", {})
                asyncio.create_task(
                    _do_resume(
                        send=send,
                        send_error=send_error,
                        runner=runner,
                        principal=principal,
                        session_id=session_id,
                        raw_responses=raw_responses,
                    )
                )
                continue

            await send_error(f"Unknown message type: {msg_type!r}.")

    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("Unexpected error in WebSocket handler")


async def _do_run(
    *,
    websocket: WebSocket,
    send: object,
    send_error: object,
    runner: Runner,
    principal: Principal,
    message: str,
    session_id: str | None,
    on_done: object,
) -> None:
    """Stream a run over the WebSocket, then send done."""
    _send = send  # type: ignore[assignment]
    _send_error = send_error  # type: ignore[assignment]
    _on_done = on_done  # type: ignore[assignment]
    effective_session_id: str | None = session_id
    try:
        from agentforge._ids import new_id as _new_id
        effective_session_id = effective_session_id or _new_id("ses_")
        async for event in runner.run_stream(
            message, user_id=principal.user_id, session_id=effective_session_id
        ):
            await _send({  # type: ignore[misc]
                "type": "event",
                "session_id": effective_session_id,
                "event": _event_out(event),
            })
        await _send({"type": "done", "session_id": effective_session_id})  # type: ignore[misc]
    except Exception as exc:
        error_id = new_id("err_")
        log.exception("ws run error (%s)", error_id)
        await _send_error(str(exc), error_id)  # type: ignore[misc]
    finally:
        _on_done()  # type: ignore[misc]


async def _do_resume(
    *,
    send: object,
    send_error: object,
    runner: Runner,
    principal: Principal,
    session_id: str,
    raw_responses: dict,  # type: ignore[type-arg]
) -> None:
    _send = send  # type: ignore[assignment]
    _send_error = send_error  # type: ignore[assignment]
    try:
        normalized = _normalize_responses(raw_responses)
        async for event in runner.resume_stream(
            normalized, session_id=session_id, user_id=principal.user_id
        ):
            await _send({  # type: ignore[misc]
                "type": "event",
                "session_id": session_id,
                "event": _event_out(event),
            })
        await _send({"type": "done", "session_id": session_id})  # type: ignore[misc]
    except Exception as exc:
        error_id = new_id("err_")
        log.exception("ws resume error (%s)", error_id)
        await _send_error(str(exc), error_id)  # type: ignore[misc]


def _normalize_responses(raw: dict) -> dict:  # type: ignore[type-arg]
    out = {}
    for k, v in raw.items():
        if isinstance(v, bool):
            out[k] = ApprovalDecision(approved=v)
        elif isinstance(v, str):
            out[k] = InputResponse(answer=v)
        elif isinstance(v, dict):
            if "approved" in v:
                out[k] = ApprovalDecision(**v)
            else:
                out[k] = InputResponse(**v)
        else:
            out[k] = v
    return out


def _event_out(event: object) -> dict:  # type: ignore[type-arg]
    from agentforge.events import Event
    from agentforge.server.models import event_to_out

    e: Event = event  # type: ignore[assignment]
    out = event_to_out(e).model_dump(mode="json")
    out["kind"] = e.kind  # unchanged wire shape: the enum itself, as before
    out["timestamp"] = e.timestamp.isoformat()  # unchanged: "+00:00", not "Z"
    return out
