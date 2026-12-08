"""Tests for Phase 6: FastAPI REST + WebSocket server.

All tests use MockLlm — no API key or network required.
Uses FastAPI's TestClient (httpx sync) and starlette's TestClient for SSE.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentforge import Agent, MockLlm, Runner
from agentforge.server import ApiKeyAuth, DevAuth, ServerConfig, create_app
from agentforge.sessions import InMemorySessionService

# ---- helpers ------------------------------------------------------------------------------------

GOOD_KEY = "valid-key-16-chars-long"
ALICE_KEY = "alice-key-16chars!!"
BOB_KEY = "bob-approver-key!"


def _simple_agent(replies: list[str] | None = None) -> Agent:
    return Agent(
        model=MockLlm(replies or ["Hello!"]),
        name="test_agent",
        description="A test agent.",
        instruction="Be helpful.",
    )


def _make_app(
    agent: Agent | None = None,
    *,
    keys: dict[str, str] | None = None,
    config: ServerConfig | None = None,
) -> TestClient:
    ag = agent or _simple_agent()
    svc = InMemorySessionService()
    runner = Runner(ag, session_service=svc, validate_config=False)
    all_keys: dict[str, str] = {GOOD_KEY: "alice:user,approver", **(keys or {})}
    auth = ApiKeyAuth(all_keys)
    app = create_app(runner, auth=auth, config=config or ServerConfig())
    return TestClient(app, raise_server_exceptions=False)


def _headers(key: str = GOOD_KEY) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


# ---- auth tests ---------------------------------------------------------------------------------


def test_health_no_auth() -> None:
    client = _make_app()
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_ready_no_auth() -> None:
    client = _make_app()
    r = client.get("/ready")
    assert r.status_code == 200


def test_401_without_key() -> None:
    client = _make_app()
    r = client.get("/v1/sessions")
    assert r.status_code == 401


def test_401_bad_key() -> None:
    client = _make_app()
    r = client.get("/v1/sessions", headers={"Authorization": "Bearer wrongkey12345678"})
    assert r.status_code == 401


def test_api_key_auth_creates_principal() -> None:
    client = _make_app()
    r = client.get("/v1/sessions", headers=_headers())
    assert r.status_code == 200


def test_x_api_key_header() -> None:
    client = _make_app()
    r = client.get("/v1/sessions", headers={"X-Api-Key": GOOD_KEY})
    assert r.status_code == 200


# ---- ApiKeyAuth validation ----------------------------------------------------------------------


def test_short_key_rejected() -> None:
    with pytest.raises(ValueError, match="too short"):
        ApiKeyAuth({"short": "alice"})


def test_dev_auth_accepts_any_token() -> None:
    ag = _simple_agent()
    svc = InMemorySessionService()
    runner = Runner(ag, session_service=svc, validate_config=False)
    app = create_app(runner, auth=DevAuth())
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/v1/sessions", headers={"Authorization": "Bearer anything_goes_here"})
    assert r.status_code == 200


# ---- session CRUD -------------------------------------------------------------------------------


def test_create_and_list_sessions() -> None:
    client = _make_app()
    h = _headers()
    r = client.post("/v1/sessions", json={}, headers=h)
    assert r.status_code == 201
    sess = r.json()
    assert "session_id" in sess

    r2 = client.get("/v1/sessions", headers=h)
    assert r2.status_code == 200
    ids = [s["session_id"] for s in r2.json()["sessions"]]
    assert sess["session_id"] in ids


def test_get_session() -> None:
    client = _make_app()
    h = _headers()
    r = client.post("/v1/sessions", json={}, headers=h)
    sid = r.json()["session_id"]
    r2 = client.get(f"/v1/sessions/{sid}", headers=h)
    assert r2.status_code == 200
    assert r2.json()["session_id"] == sid


def test_get_session_404_for_unknown() -> None:
    client = _make_app()
    r = client.get("/v1/sessions/does_not_exist", headers=_headers())
    assert r.status_code == 404


def test_delete_session() -> None:
    client = _make_app()
    h = _headers()
    r = client.post("/v1/sessions", json={}, headers=h)
    sid = r.json()["session_id"]
    r2 = client.delete(f"/v1/sessions/{sid}", headers=h)
    assert r2.status_code == 204
    r3 = client.get(f"/v1/sessions/{sid}", headers=h)
    assert r3.status_code == 404


# ---- messages (JSON) ----------------------------------------------------------------------------


def test_post_message_json_creates_session_and_returns_text() -> None:
    client = _make_app(_simple_agent(["Pong!"]))
    h = _headers()
    sess = client.post("/v1/sessions", json={}, headers=h).json()
    sid = sess["session_id"]
    r = client.post(f"/v1/sessions/{sid}/messages", json={"message": "ping"}, headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["text"] == "Pong!"
    assert data["session_id"] == sid


def test_post_message_too_long() -> None:
    config = ServerConfig(max_message_chars=10)
    client = _make_app(config=config)
    h = _headers()
    sess = client.post("/v1/sessions", json={}, headers=h).json()
    sid = sess["session_id"]
    r = client.post(
        f"/v1/sessions/{sid}/messages",
        json={"message": "x" * 11},
        headers=h,
    )
    assert r.status_code == 413


# ---- events -------------------------------------------------------------------------------------


def test_get_events_after_run() -> None:
    client = _make_app(_simple_agent(["Hello!"]))
    h = _headers()
    sess = client.post("/v1/sessions", json={}, headers=h).json()
    sid = sess["session_id"]
    client.post(f"/v1/sessions/{sid}/messages", json={"message": "hi"}, headers=h)
    r = client.get(f"/v1/sessions/{sid}/events", headers=h)
    assert r.status_code == 200
    events = r.json()["events"]
    assert len(events) > 0


def test_events_pagination() -> None:
    client = _make_app(_simple_agent(["Hello!"]))
    h = _headers()
    sess = client.post("/v1/sessions", json={}, headers=h).json()
    sid = sess["session_id"]
    client.post(f"/v1/sessions/{sid}/messages", json={"message": "hi"}, headers=h)
    # offset beyond events
    r = client.get(f"/v1/sessions/{sid}/events?offset=1000&limit=10", headers=h)
    assert r.status_code == 200
    assert r.json()["events"] == []


# ---- SSE messages -------------------------------------------------------------------------------


def test_post_message_sse() -> None:
    client = _make_app(_simple_agent(["Stream reply!"]))
    h = _headers()
    h["Accept"] = "text/event-stream"
    sess = client.post("/v1/sessions", json={}, headers={"Authorization": f"Bearer {GOOD_KEY}"}).json()
    sid = sess["session_id"]
    with client.stream("POST", f"/v1/sessions/{sid}/messages", json={"message": "stream"}, headers=h) as r:
        assert r.status_code == 200
        chunks = list(r.iter_lines())
    # Should have at least one event line
    event_lines = [c for c in chunks if c.startswith("event:")]
    assert len(event_lines) > 0


# ---- X-Request-ID -------------------------------------------------------------------------------


def test_x_request_id_echoed() -> None:
    client = _make_app()
    r = client.get("/health", headers={"X-Request-ID": "my-request-id-abc"})
    assert r.headers.get("X-Request-ID") == "my-request-id-abc"


def test_x_request_id_generated_if_missing() -> None:
    client = _make_app()
    r = client.get("/health")
    assert "X-Request-ID" in r.headers


def test_hostile_x_request_id_replaced() -> None:
    client = _make_app()
    r = client.get("/health", headers={"X-Request-ID": "<script>alert(1)</script>"})
    rid = r.headers.get("X-Request-ID", "")
    assert "<script>" not in rid


# ---- security headers ---------------------------------------------------------------------------


def test_security_headers_present() -> None:
    client = _make_app()
    r = client.get("/health")
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("Cache-Control") == "no-store"


# ---- agent card ---------------------------------------------------------------------------------


def test_agent_card_requires_auth_by_default() -> None:
    client = _make_app()
    r = client.get("/agent-card")
    # No spec on simple agent, so either 401 or 500
    assert r.status_code in (401, 500)


def test_agent_card_public_when_configured() -> None:
    config = ServerConfig(public_agent_card=True)
    ag = _simple_agent()
    svc = InMemorySessionService()
    runner = Runner(ag, session_service=svc, validate_config=False)
    from agentforge.server.auth import ApiKeyAuth as AKA

    app = create_app(runner, auth=AKA({GOOD_KEY: "alice:user"}), config=config)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/agent-card")
    # Agent has no spec so it 500s, but it didn't 401 (auth was skipped)
    assert r.status_code != 401


# ---- tasks --------------------------------------------------------------------------------------


def test_list_tasks_empty_for_plain_agent() -> None:
    client = _make_app()
    r = client.get("/v1/tasks", headers=_headers())
    assert r.status_code == 200
    assert r.json()["tasks"] == []


# ---- jobs ---------------------------------------------------------------------------------------


def test_list_jobs_empty() -> None:
    client = _make_app()
    r = client.get("/v1/jobs", headers=_headers())
    assert r.status_code == 200
    assert r.json()["jobs"] == []


def test_get_unknown_job_404() -> None:
    client = _make_app()
    r = client.get("/v1/jobs/no_such_job", headers=_headers())
    assert r.status_code == 404


# ---- multi-user isolation -----------------------------------------------------------------------


def test_alice_cannot_see_bob_session() -> None:
    alice_key = "alice-key-thats-long-enough"
    bob_key = "bob-s-key-thats-long-enough-"
    client = _make_app(keys={alice_key: "alice:user", bob_key: "bob:user"})

    # Alice creates a session
    alice_h = {"Authorization": f"Bearer {alice_key}"}
    r = client.post("/v1/sessions", json={}, headers=alice_h)
    alice_sid = r.json()["session_id"]

    # Bob cannot see it (404, not 403)
    bob_h = {"Authorization": f"Bearer {bob_key}"}
    r2 = client.get(f"/v1/sessions/{alice_sid}", headers=bob_h)
    assert r2.status_code == 404


# ---- CORS ---------------------------------------------------------------------------------------


def test_cors_headers_present_when_configured() -> None:
    config = ServerConfig(cors_origins=["https://example.com"])
    client = _make_app(config=config)
    r = client.options(
        "/health", headers={"Origin": "https://example.com", "Access-Control-Request-Method": "GET"}
    )
    # CORS preflight or at least the header should appear
    assert "access-control-allow-origin" in {k.lower() for k in r.headers}


def test_no_cors_by_default() -> None:
    client = _make_app()
    r = client.get("/health", headers={"Origin": "https://attacker.com"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


# ---- pending & resume -------------------------------------------------------------------


def test_get_pending_empty() -> None:
    client = _make_app()
    h = _headers()
    sess = client.post("/v1/sessions", json={}, headers=h).json()
    sid = sess["session_id"]
    r = client.get(f"/v1/sessions/{sid}/pending", headers=h)
    assert r.status_code == 200
    assert r.json()["pending"] == []


# ---- approvals inbox ----------------------------------------------------------------------------


def test_approvals_requires_approver_role() -> None:
    user_only_key = "user-only-key-16chars!!"
    client = _make_app(keys={user_only_key: "charlie:user"})
    r = client.get("/v1/approvals", headers={"Authorization": f"Bearer {user_only_key}"})
    assert r.status_code == 404  # 404, not 403 — roles must not be probeable


def test_approvals_accessible_for_approver() -> None:
    client = _make_app()  # GOOD_KEY has user+approver roles
    r = client.get("/v1/approvals", headers=_headers())
    assert r.status_code == 200
    assert "approvals" in r.json()


# ---- SSE resume, SERVER span lifecycle & keepalive ----------------------------------------------


def test_resume_sse_streaming() -> None:
    from agentforge import pause_for_human, tool, tool_call

    @tool(requires_human_approval=True)
    def delete_item(item_id: str) -> str:
        """Delete an item."""
        return f"deleted:{item_id}"

    ag = Agent(
        model=MockLlm([tool_call("delete_item", item_id="X-9"), "Item X-9 deleted."]),
        name="hitl_agent",
        tools=[delete_item],
        approval_handler=pause_for_human,
    )
    client = _make_app(ag)
    h = _headers()
    sid = client.post("/v1/sessions", json={}, headers=h).json()["session_id"]

    turn1 = client.post(f"/v1/sessions/{sid}/messages", json={"message": "delete X-9"}, headers=h).json()
    assert turn1["interrupted"] is True
    req_id = turn1["pending"][0]["id"]

    with client.stream(
        "POST",
        f"/v1/sessions/{sid}/resume",
        json={"responses": {req_id: True}},
        headers={**h, "Accept": "text/event-stream"},
    ) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())

    assert "event: tool_result" in body
    assert "event: message" in body
    assert "event: done" in body
    assert "Item X-9 deleted." in body


def test_sse_server_span_wraps_agent_run() -> None:
    from agentforge.tracing import InMemorySpanExporter, SpanKind, get_tracer

    exp = InMemorySpanExporter()
    tr = get_tracer()
    tr.add_exporter(exp)
    try:
        client = _make_app(_simple_agent(["Streamed!"]))
        h = _headers()
        sid = client.post("/v1/sessions", json={}, headers=h).json()["session_id"]
        exp.clear()

        with client.stream(
            "POST",
            f"/v1/sessions/{sid}/messages",
            json={"message": "hi"},
            headers={**h, "Accept": "text/event-stream"},
        ) as resp:
            assert resp.status_code == 200
            _ = "".join(resp.iter_text())

        server_spans = [s for s in exp.spans if s.kind is SpanKind.SERVER]
        agent_spans = [s for s in exp.spans if s.kind is SpanKind.AGENT]
        assert len(server_spans) == 1
        assert len(agent_spans) == 1
        srv = server_spans[0]
        ag = agent_spans[0]
        assert ag.trace_id == srv.trace_id
        assert ag.parent_span_id == srv.span_id
        assert srv.duration_ms is not None and ag.duration_ms is not None
        assert srv.duration_ms >= ag.duration_ms
    finally:
        tr.remove_exporter(exp)


def test_sse_emits_keepalive_comments() -> None:
    import asyncio

    from agentforge.models.base import LlmRequest, LlmResponse, Message
    from agentforge.models.mock import BaseLlm

    class SlowLlm(BaseLlm):
        async def generate(self, request: LlmRequest) -> LlmResponse:
            await asyncio.sleep(0.08)
            return LlmResponse(message=Message.assistant("Slow reply"))

    ag = Agent(model=SlowLlm(), name="slow_agent")
    cfg = ServerConfig(keepalive_interval_sec=0.02)
    client = _make_app(ag, config=cfg)
    h = _headers()
    sid = client.post("/v1/sessions", json={}, headers=h).json()["session_id"]

    with client.stream(
        "POST",
        f"/v1/sessions/{sid}/messages",
        json={"message": "hello"},
        headers={**h, "Accept": "text/event-stream"},
    ) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())

    assert ": keepalive" in body
    assert "Slow reply" in body
