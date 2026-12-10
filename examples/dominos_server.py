"""Domino's assistant REST + WebSocket server (Phase 6 example).

Usage::

    # 1. Set environment variables (copy .env.example → .env):
    #    DEPLOYMENT_NAME=...  AZURE_API_KEY=...  AZURE_API_BASE=...  AZURE_API_VERSION=...
    #
    # 2. Add an API key:
    #    agentforge_API_KEYS=mysecretkey16chars=alice:user,approver
    #
    # 3. Run:
    python examples/dominos_server.py
    #
    # 4. The script prints the curl commands to try every endpoint.

import asyncio
import os
import sys
"""

from __future__ import annotations

import asyncio
import os
import sys

# Allow running from repo root or examples dir
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

try:
    from examples.dominos_assistant import build_agent  # type: ignore[import]
except ImportError:
    from dominos_assistant import build_agent  # type: ignore[import]
from agentforge import Runner
from agentforge.devui import mount_devui
from agentforge.server import ApiKeyAuth, ServerConfig, create_app, serve_async
from agentforge.sessions import InMemorySessionService
from agentforge.tracing import configure_content_capture, install_span_store

exporter = install_span_store(".agentforge/traces.db")
configure_content_capture(enabled=True)


def _print_curl(host: str, port: int, key: str) -> None:
    base = f"http://{host}:{port}"
    auth = f'-H "Authorization: Bearer {key}"'
    print("\n" + "=" * 65)
    print("  agentforge server is running — try these curl commands:")
    print("=" * 65)
    print("\n  Health (no auth):")
    print(f"    curl {base}/health")
    print("\n  Create a session:")
    print(
        f"    curl -s -X POST {base}/v1/sessions {auth} -H 'Content-Type: application/json' -d '{{}}' | python -m json.tool"
    )
    print("\n  Send a message (JSON):")
    print(f"    curl -s -X POST {base}/v1/sessions/<session_id>/messages {auth}")
    print("         -H 'Content-Type: application/json'")
    print('         -d \'{"message": "where is order A-100?"}\'| python -m json.tool')
    print("\n  Send a message (SSE stream):")
    print(f"    curl -N -X POST {base}/v1/sessions/<session_id>/messages {auth}")
    print("         -H 'Content-Type: application/json'")
    print("         -H 'Accept: text/event-stream'")
    print('         -d \'{"message": "show me the pizza menu"}\'')
    print("\n  List sessions:")
    print(f"    curl -s {base}/v1/sessions {auth} | python -m json.tool")
    print("\n  List pending requests:")
    print(f"    curl -s {base}/v1/sessions/<session_id>/pending {auth} | python -m json.tool")
    print("\n  Answer a pending approval:")
    print(f"    curl -s -X POST {base}/v1/sessions/<session_id>/requests/<request_id>")
    print(f"         {auth} -H 'Content-Type: application/json'")
    print("         -d '{\"approved\": true}'| python -m json.tool")
    print("\n  Approver inbox:")
    print(f"    curl -s {base}/v1/approvals {auth} | python -m json.tool")
    print("\n  Agent card:")
    print(f"    curl -s {base}/agent-card {auth} | python -m json.tool")
    print("\n  List tasks:")
    print(f"    curl -s {base}/v1/tasks {auth} | python -m json.tool")
    print("\n  List jobs:")
    print(f"    curl -s {base}/v1/jobs {auth} | python -m json.tool")
    print("\n  OpenAPI docs:")
    print(f"    Open {base}/docs in your browser")
    print("=" * 65 + "\n")


async def main() -> None:
    host = "127.0.0.1"
    port = 8080

    # Build the agent (same as the interactive example)
    try:
        agent = build_agent()
    except Exception as exc:
        print(f"[error] Could not build agent: {exc}")
        print("  Set DEPLOYMENT_NAME, AZURE_API_KEY, AZURE_API_BASE, AZURE_API_VERSION in .env")
        sys.exit(1)

    svc = InMemorySessionService()
    runner = Runner(agent, session_service=svc, validate_config=False)

    # Auth: read from env var, or use a demo key
    demo_key = "demo-key-for-local-dev-only"
    keys_env = os.environ.get("agentforge_API_KEYS", "")
    active_key = demo_key
    if keys_env:
        auth = ApiKeyAuth.from_env()
        first_entry = keys_env.split(";")[0].split(",")[0]
        if "=" in first_entry:
            active_key = first_entry.split("=")[0].strip()
    else:
        print("[warn] agentforge_API_KEYS not set; using demo key for local testing.")
        auth = ApiKeyAuth({demo_key: "alice:user,approver"})

    config = ServerConfig(
        rate_limit_per_minute=120,
        max_message_chars=2000,
        owner_may_approve=True,  # demo convenience
        public_agent_card=True,  # card visible without auth
        expose_error_details=False,
    )

    app = create_app(runner, auth=auth, config=config)

    mount_devui(app, runner, auth=auth, span_store=exporter.store)
    # Print usage
    _print_curl(host, port, active_key)

    print(f"  Starting server on http://{host}:{port} ...")
    print("  Press Ctrl+C to stop.\n")

    await serve_async(app, host=host, port=port)


if __name__ == "__main__":
    try:
        from dotenv import load_dotenv  # type: ignore[import]

        load_dotenv()
    except ImportError:
        pass
    asyncio.run(main())
