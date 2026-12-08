"""App wiring for mounting the developer API onto a FastAPI server."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from fastapi import FastAPI

from agentforge.devui.api import make_dev_router
from agentforge.runner import Runner
from agentforge.server.app import create_app
from agentforge.server.auth import Authenticator, DevAuth
from agentforge.server.config import ServerConfig
from agentforge.server.deps import make_get_principal
from agentforge.tracing.store import SpanStore


def mount_devui(
    app: FastAPI,
    runner: Runner,
    *,
    auth: Authenticator,
    span_store: SpanStore | None = None,
) -> FastAPI:
    """Mount the ``/dev/api`` router onto an existing FastAPI ``app``."""
    get_principal = make_get_principal(auth)
    app.include_router(make_dev_router(runner, get_principal, span_store=span_store))
    return app


def create_dev_app(
    runner: Runner,
    *,
    auth: Authenticator | None = None,
    config: ServerConfig | None = None,
    span_store: SpanStore | None = None,
    closers: Sequence[Callable[[], Any]] = (),
) -> FastAPI:
    """Create a FastAPI app with both ``/v1`` routes and ``/dev/api`` dev console routes."""
    effective_auth = auth or DevAuth()
    app = create_app(runner, auth=effective_auth, config=config, closers=closers)
    return mount_devui(app, runner, auth=effective_auth, span_store=span_store)
