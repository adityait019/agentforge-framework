"""ServerConfig: tunable limits and switches for the Phase 6 REST server."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ServerConfig:
    """Tunable server behaviour.

    Attributes
    ----------
    rate_limit_per_minute:
        Max requests per user per minute (counted per-process). 429 + Retry-After on excess.
    max_message_chars:
        Largest user message accepted (413).
    max_body_bytes:
        Largest request body accepted (413, also for chunked uploads).
    max_concurrent_runs:
        Simultaneous agent runs across all users. Excess gets 503.
    shutdown_grace_sec:
        How long to let running turns finish on shutdown before cancelling them.
    owner_may_approve:
        Allow the session owner (not only approvers) to approve their own requests.
        Off by default (separation of duties).
    public_agent_card:
        Serve /agent-card without auth.
    expose_error_details:
        Include the real exception message in error responses (debugging only — may leak internal details).
    cors_origins:
        Allowed CORS origins. Empty list disables CORS (the default).
    ws_max_frame_bytes:
        Maximum WebSocket frame size.
    ws_max_runs_per_connection:
        Maximum concurrent agent runs per WebSocket connection.
    keepalive_interval_sec:
        How often to send SSE keepalive comments so proxies do not close idle connections.
    """

    rate_limit_per_minute: int = 60
    max_message_chars: int = 10_000
    max_body_bytes: int = 1_048_576  # 1 MB
    max_concurrent_runs: int = 50
    shutdown_grace_sec: float = 10.0
    owner_may_approve: bool = False
    public_agent_card: bool = False
    expose_error_details: bool = False
    cors_origins: list[str] = field(default_factory=list)
    ws_max_frame_bytes: int = 256 * 1024
    ws_max_runs_per_connection: int = 5
    keepalive_interval_sec: float = 15.0
