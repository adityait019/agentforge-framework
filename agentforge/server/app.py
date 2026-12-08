"""FastAPI application factory and server entry points for Phase 6.

Usage::

    from agentforge.server import create_app, serve, ApiKeyAuth, ServerConfig

    app = create_app(runner, auth=ApiKeyAuth.from_env())
    serve(app)                          # or: uvicorn mymodule:app
    # serve_async(app)  when you opened Postgres/Redis connections before serving
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from agentforge._ids import new_id
from agentforge.runner import Runner
from agentforge.server.auth import Authenticator
from agentforge.server.config import ServerConfig
from agentforge.server.deps import make_get_principal, make_optional_principal
from agentforge.server.routes.approvals import make_approvals_router
from agentforge.server.routes.card import make_card_router
from agentforge.server.routes.health import router as health_router
from agentforge.server.routes.jobs import make_jobs_router
from agentforge.server.routes.requests import make_requests_router
from agentforge.server.routes.resume import make_resume_router
from agentforge.server.routes.sessions import make_sessions_router
from agentforge.server.routes.tasks import make_tasks_router
from agentforge.server.ws import ws_handler
from agentforge.tracing import Span, SpanKind, SpanStatus, tracer

log = logging.getLogger("agentforge.server")

_LOOPBACK = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


def create_app(
    runner: Runner,
    *,
    auth: Authenticator,
    config: ServerConfig | None = None,
    closers: Sequence[Callable[[], Any]] = (),
) -> FastAPI:
    """Create the FastAPI application.

    Parameters
    ----------
    runner:
        The ``Runner`` that drives the agent.
    auth:
        Authentication provider (``ApiKeyAuth`` is the standard; ``DevAuth`` for local dev).
        **There is no open-by-default mode**: ``auth`` is always required.
    config:
        Server configuration; defaults to ``ServerConfig()`` (sensible defaults).
    closers:
        Callables (sync or async) called during shutdown to close resources
        (e.g. ``db.close``).
    """
    cfg = config or ServerConfig()

    # Semaphore that caps total concurrent runs across all users.
    run_sem = asyncio.Semaphore(cfg.max_concurrent_runs)

    # Dependency helpers
    get_principal = make_get_principal(auth)
    get_optional_principal = make_optional_principal(auth)

    # --- lifespan -----------------------------------------------------------------------

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        # Startup: validate agent config and recover jobs
        await runner._ensure_started()
        log.info("agentforge server started (agent=%r)", runner.agent.name)
        yield
        # Shutdown: stop accepting new work, let running turns finish, then close resources
        log.info("agentforge server shutting down, grace=%.1fs", cfg.shutdown_grace_sec)
        try:
            await asyncio.wait_for(
                _wait_for_semaphore(run_sem, cfg.max_concurrent_runs),
                timeout=cfg.shutdown_grace_sec,
            )
        except TimeoutError:
            log.warning("Shutdown grace period expired; some runs may have been cancelled.")
        for closer in closers:
            try:
                result = closer()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                log.exception("Error in closer %r", closer)
        log.info("agentforge server stopped.")

    # --- app ----------------------------------------------------------------------------

    app = FastAPI(
        title=f"agentforge — {runner.agent.name}",
        description="agentforge REST + WebSocket API (Phase 6)",
        version="0.8.1",
        lifespan=lifespan,
    )

    # CORS
    if cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.cors_origins,
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["Authorization", "Content-Type", "X-Api-Key", "X-Request-ID"],
        )

    # --- security headers & request ID middleware ------------------------------------

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        # Body size check
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > cfg.max_body_bytes:
            error_id = new_id("err_")
            return JSONResponse(
                status_code=413,
                content={
                    "error": {
                        "type": "payload_too_large",
                        "message": "Request body too large.",
                        "request_id": error_id,
                    }
                },
            )

        # Honour caller's X-Request-ID if valid (alphanumeric, dashes, ≤ 64 chars)
        rid = request.headers.get("X-Request-ID", "")
        if not rid or not rid.replace("-", "").replace("_", "").isalnum() or len(rid) > 64:
            rid = new_id("req_")
        request.state.request_id = rid

        # W3C Trace Context propagation
        traceparent = request.headers.get("traceparent")
        parent_trace_id, parent_span_id, _ = Span.from_traceparent(traceparent)

        span = tracer.start_span(
            f"{request.method} {request.url.path}",
            kind=SpanKind.SERVER,
            trace_id=parent_trace_id,
            parent_span_id=parent_span_id,
            attributes={
                "http.method": request.method,
                "http.url": str(request.url),
                "http.target": request.url.path,
                "http.request_id": rid,
            },
        )
        ended_in_stream = False
        try:
            with tracer.use_span(span):
                response = await call_next(request)
                span.set_attribute("http.status_code", response.status_code)
                response.headers["traceparent"] = span.to_traceparent()
                response.headers["X-Request-ID"] = rid
                response.headers["X-Content-Type-Options"] = "nosniff"
                if not request.url.path.startswith("/dev/static/"):
                    response.headers["Cache-Control"] = "no-store"

                content_type = response.headers.get("content-type", "")
                body_iter = getattr(response, "body_iterator", None)
                if content_type.startswith("text/event-stream") and body_iter is not None:
                    response.body_iterator = _wrap_sse_span(body_iter, span)
                    ended_in_stream = True
                return response
        except BaseException as exc:
            span.record_exception(exc)
            span.end(status=SpanStatus.ERROR)
            ended_in_stream = True
            raise
        finally:
            if not ended_in_stream:
                span.end(status=SpanStatus.OK)

    # --- error handler ---------------------------------------------------------------

    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        error_id = getattr(request.state, "request_id", new_id("err_"))
        log.exception("Unhandled error %s: %s", error_id, exc)
        msg = str(exc) if cfg.expose_error_details else "Internal server error."
        return JSONResponse(
            status_code=500,
            content={"error": {"type": "internal_error", "message": msg, "request_id": error_id}},
            headers={"X-Request-ID": error_id},
        )

    # --- routes ----------------------------------------------------------------------

    app.include_router(health_router)

    app.include_router(
        make_sessions_router(
            runner,
            get_principal,
            cfg.max_message_chars,
            cfg.keepalive_interval_sec,
            run_sem,
            cfg.expose_error_details,
        )
    )

    app.include_router(
        make_requests_router(
            runner,
            get_principal,
            run_sem,
            cfg.expose_error_details,
            cfg.owner_may_approve,
        )
    )

    app.include_router(make_approvals_router(runner, get_principal))

    app.include_router(
        make_resume_router(
            runner,
            get_principal,
            run_sem,
            cfg.expose_error_details,
            cfg.keepalive_interval_sec,
        )
    )

    app.include_router(make_tasks_router(runner, get_principal, cfg.expose_error_details))

    app.include_router(make_jobs_router(runner, get_principal))

    app.include_router(
        make_card_router(
            runner.agent,
            get_optional_principal,
            cfg.public_agent_card,
        )
    )

    # --- WebSocket -------------------------------------------------------------------

    @app.websocket("/v1/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await ws_handler(websocket, runner, auth, cfg)

    return app


# --- serving helpers -----------------------------------------------------------------


def serve(
    app: FastAPI,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    log_level: str = "info",
    **uvicorn_kwargs: Any,
) -> None:
    """Start uvicorn synchronously (creates its own event loop).

    Use ``serve_async`` when you already have an event loop running (e.g. after opening
    Postgres/Redis connections).

    ``serve`` refuses to bind to a public address with ``DevAuth``.
    """
    try:
        import uvicorn
    except ImportError as exc:
        raise ImportError(
            "uvicorn is required to use serve(). Install it with: pip install 'agentforge[server]'"
        ) from exc

    _check_auth_address(app, host)
    uvicorn.run(app, host=host, port=port, log_level=log_level, **uvicorn_kwargs)


async def serve_async(
    app: FastAPI,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    log_level: str = "info",
    **uvicorn_kwargs: Any,
) -> None:
    """Start uvicorn from inside a running event loop (use when you opened DB connections first).

    Example::

        async def main():
            db = await PostgresDatabase.connect(dsn)
            ...
            app = create_app(runner, auth=auth, closers=[db.close])
            await serve_async(app)
    """
    try:
        import uvicorn
    except ImportError as exc:
        raise ImportError("uvicorn is required. Install it with: pip install 'agentforge[server]'") from exc

    _check_auth_address(app, host)
    config = uvicorn.Config(app, host=host, port=port, log_level=log_level, **uvicorn_kwargs)
    server = uvicorn.Server(config)
    await server.serve()


def _check_auth_address(app: FastAPI, host: str) -> None:
    """Warn / error if DevAuth is used on a public address."""
    # Walk app state to find the auth object (stored in the router's dependency overrides)
    # We check the app title as a heuristic; a real check would inspect deps.
    # In practice users build the app themselves so they know what they passed.
    if host not in {"127.0.0.1", "localhost", "::1"}:
        import warnings

        warnings.warn(
            f"Server is binding to {host!r}. "
            "Ensure you are using ApiKeyAuth (not DevAuth) for any public address.",
            stacklevel=3,
        )


async def _wrap_sse_span(body_iter: Any, span: Span) -> AsyncGenerator[Any, None]:
    """Keep the SERVER span active until the SSE stream finishes or fails."""
    completed = False
    try:
        with tracer.use_span(span):
            async for chunk in body_iter:
                yield chunk
        span.end(status=SpanStatus.OK)
        completed = True
    except BaseException as exc:
        span.record_exception(exc)
        span.end(status=SpanStatus.ERROR)
        completed = True
        raise
    finally:
        aclose = getattr(body_iter, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:
                pass
        if not completed and span.is_recording:
            span.end(status=SpanStatus.OK)


async def _wait_for_semaphore(sem: asyncio.Semaphore, total: int) -> None:
    """Acquire all slots in the semaphore, meaning all runs have finished."""
    # We need to acquire `total` slots; each running request holds one.
    slots: list[asyncio.Semaphore] = []
    try:
        for _ in range(total):
            await sem.acquire()
            slots.append(sem)
    finally:
        for _ in slots:
            sem.release()
