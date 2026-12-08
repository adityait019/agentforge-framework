"""App wiring for mounting the developer API and static SPA onto a FastAPI server."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from agentforge.devui.api import make_dev_router
from agentforge.devui.evalstore import EvalStore
from agentforge.runner import Runner
from agentforge.server.app import create_app
from agentforge.server.auth import Authenticator, DevAuth
from agentforge.server.config import ServerConfig
from agentforge.server.deps import make_get_principal
from agentforge.tracing.store import SpanStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def mount_devui(
    app: FastAPI,
    runner: Runner,
    *,
    auth: Authenticator,
    span_store: SpanStore | None = None,
    eval_store: EvalStore | None = None,
    datasets_dir: Path | str = "evals/datasets",
    runtime_meta: dict[str, Any] | None = None,
) -> FastAPI:
    """Mount the ``/dev/api`` router and static SPA (``/dev``) onto an existing FastAPI ``app``."""
    get_principal = make_get_principal(auth)
    app.include_router(
        make_dev_router(
            runner,
            get_principal,
            span_store=span_store,
            eval_store=eval_store,
            datasets_dir=datasets_dir,
            runtime_meta=runtime_meta,
        )
    )

    if STATIC_DIR.is_dir():
        app.mount("/dev/static", StaticFiles(directory=str(STATIC_DIR)), name="devui-static")

        index_file = STATIC_DIR / "index.html"

        @app.get("/dev", include_in_schema=False)
        @app.get("/dev/", include_in_schema=False)
        async def devui_index() -> FileResponse:
            return FileResponse(index_file)

        if not any(getattr(r, "path", None) == "/" for r in app.routes):

            @app.get("/", include_in_schema=False)
            async def root_redirect() -> RedirectResponse:
                return RedirectResponse(url="/dev/")

    return app


def create_dev_app(
    runner: Runner,
    *,
    auth: Authenticator | None = None,
    config: ServerConfig | None = None,
    span_store: SpanStore | None = None,
    eval_store: EvalStore | None = None,
    datasets_dir: Path | str = "evals/datasets",
    runtime_meta: dict[str, Any] | None = None,
    closers: Sequence[Callable[[], Any]] = (),
) -> FastAPI:
    """Create a FastAPI app with both ``/v1`` routes and ``/dev`` dev console routes."""
    effective_auth = auth or DevAuth()
    app = create_app(runner, auth=effective_auth, config=config, closers=closers)
    return mount_devui(
        app,
        runner,
        auth=effective_auth,
        span_store=span_store,
        eval_store=eval_store,
        datasets_dir=datasets_dir,
        runtime_meta=runtime_meta,
    )
