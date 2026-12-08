"""agentforge.server — Phase 6 FastAPI REST + WebSocket server.

Quick start::

    pip install "agentforge[server]"

    from agentforge import Agent, Runner
    from agentforge.server import create_app, serve, ApiKeyAuth, ServerConfig

    runner = Runner(agent, session_service=..., audit_log=...)
    app = create_app(
        runner,
        auth=ApiKeyAuth.from_env(),       # agentforge_API_KEYS env var
        config=ServerConfig(rate_limit_per_minute=60),
        closers=[db.close],               # optional cleanup on shutdown
    )
    serve(app)                            # listens on 127.0.0.1:8000

    # If you opened Postgres/Redis connections before serving (SAME event loop):
    # await serve_async(app)
"""

from agentforge.server.app import create_app, serve, serve_async
from agentforge.server.auth import ApiKeyAuth, Authenticator, DevAuth, Principal
from agentforge.server.config import ServerConfig

__all__ = [
    "ApiKeyAuth",
    "Authenticator",
    "DevAuth",
    "Principal",
    "ServerConfig",
    "create_app",
    "serve",
    "serve_async",
]
