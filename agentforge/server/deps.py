"""FastAPI dependency-injection helpers for the Phase 6 server."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from agentforge.server.auth import Authenticator, Principal

log = logging.getLogger("agentforge.server")

_bearer = HTTPBearer(auto_error=False)

# ---------- per-process rate-limit store -------------------------------------------------------
# Counts (user_id, window_minute) -> hit_count.  No locking: Python GIL is enough for counters.

_rate_counts: dict[tuple[str, int], int] = defaultdict(int)


def _rate_key(user_id: str) -> tuple[str, int]:
    return (user_id, int(time.time()) // 60)


# ---- auth dependency -------------------------------------------------------------------------


def make_get_principal(auth: Authenticator) -> Callable[..., Awaitable[Principal]]:
    """Return a FastAPI dependency that authenticates the request."""

    async def get_principal(
        request: Request,
        creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
    ) -> Principal:
        token: str | None = None
        if creds is not None:
            token = creds.credentials
        elif "Authorization" in request.headers:
            parts = request.headers["Authorization"].split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "bearer":
                token = parts[1]
        # also check X-Api-Key header as a convenience
        if token is None:
            token = request.headers.get("X-Api-Key")

        if token is None:
            raise HTTPException(status_code=401, detail="Authentication required.")

        principal = await auth.authenticate_token(token)
        if principal is None:
            raise HTTPException(status_code=401, detail="Invalid or expired credentials.")

        return principal

    return get_principal


def make_optional_principal(auth: Authenticator) -> Callable[..., Awaitable[Principal | None]]:
    """Like make_get_principal but returns None instead of 401 when no token is present.
    Used for endpoints that can be public (e.g. agent-card with public_agent_card=True).
    """

    async def get_optional_principal(
        request: Request,
        creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
    ) -> Principal | None:
        token: str | None = None
        if creds is not None:
            token = creds.credentials
        elif "Authorization" in request.headers:
            parts = request.headers["Authorization"].split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "bearer":
                token = parts[1]
        if token is None:
            token = request.headers.get("X-Api-Key")
        if token is None:
            return None
        return await auth.authenticate_token(token)

    return get_optional_principal


# ---- rate limit dependency -------------------------------------------------------------------


def make_rate_limit(limit: int) -> Callable[..., Awaitable[None]]:
    """Return a FastAPI dependency that enforces per-user rate limiting."""

    async def check_rate(request: Request) -> None:
        principal: Principal | None = request.state.__dict__.get("principal")
        if principal is None:
            return  # auth hasn't run yet; the auth dep will 401 first
        key = _rate_key(principal.user_id)
        _rate_counts[key] += 1
        if _rate_counts[key] > limit:
            retry = 60 - (int(time.time()) % 60)
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded. Retry after {retry}s.",
                headers={"Retry-After": str(retry)},
            )

    return check_rate


# ---- body-size check middleware --------------------------------------------------------------


async def body_size_middleware(request: Request, call_next: Any, max_bytes: int) -> Any:
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > max_bytes:
        from fastapi.responses import JSONResponse

        return JSONResponse(
            status_code=413,
            content={
                "error": {"type": "payload_too_large", "message": "Request body too large.", "request_id": ""}
            },
        )
    return await call_next(request)
