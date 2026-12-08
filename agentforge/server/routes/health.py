"""GET /health and GET /ready — no authentication required."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness check")
async def health() -> dict[str, str]:
    """Always returns 200 OK. Use for liveness probes."""
    return {"status": "ok"}


@router.get("/ready", summary="Readiness check")
async def ready() -> dict[str, Any]:
    """Reports readiness. Never reveals *why* a dependency failed — only ok/failed."""
    # In the future this could check DB connections etc.
    # For now the server is always ready if it started.
    return {"status": "ok", "dependencies": {}}
