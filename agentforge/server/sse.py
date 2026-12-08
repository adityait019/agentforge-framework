"""Shared SSE streaming helper for turn and resume endpoints."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from typing import Any

from agentforge._ids import new_id
from agentforge.errors import PendingRequestsError, SessionError
from agentforge.events import Event
from agentforge.server.models import event_to_out

log = logging.getLogger("agentforge.server")

_STREAM_DONE = object()


async def sse_event_stream(
    stream_factory: Callable[[], AsyncIterator[Event]],
    *,
    run_sem: asyncio.Semaphore,
    expose_error_details: bool,
    keepalive_interval_sec: float,
) -> AsyncGenerator[str, None]:
    """Stream agent events as Server-Sent Events with optional periodic keepalive comments."""
    error_id = new_id("err_")

    async def _produce(queue: asyncio.Queue[Any]) -> None:
        try:
            async with run_sem:
                async for event in stream_factory():
                    data = json.dumps(event_to_out(event).model_dump(mode="json"), default=str)
                    await queue.put(f"event: {event.kind}\ndata: {data}\n\n")
            await queue.put("event: done\ndata: {}\n\n")
        except (PendingRequestsError, SessionError) as exc:
            err_data = json.dumps({"type": "pending_requests", "message": str(exc), "request_id": error_id})
            await queue.put(f"event: stream_error\ndata: {err_data}\n\n")
        except Exception as exc:
            log.exception("SSE run error (%s)", error_id)
            msg = str(exc) if expose_error_details else "Internal server error."
            err_data = json.dumps({"type": "internal_error", "message": msg, "error_id": error_id})
            await queue.put(f"event: stream_error\ndata: {err_data}\n\n")
        finally:
            await queue.put(_STREAM_DONE)

    queue: asyncio.Queue[Any] = asyncio.Queue()
    producer = asyncio.create_task(_produce(queue))
    try:
        while True:
            if keepalive_interval_sec > 0:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=keepalive_interval_sec)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
            else:
                item = await queue.get()
            if item is _STREAM_DONE:
                break
            yield item
    finally:
        if not producer.done():
            producer.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await producer
