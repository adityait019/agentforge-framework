"""Tests for Phase 8.2 Dev API (/dev/api) endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    MockLlm,
    Runner,
    SequentialAgent,
    Specialization,
    as_tool,
    pause_for_human,
    tool,
    tool_call,
)
from agentforge.devui import create_dev_app
from agentforge.server import ApiKeyAuth, DevAuth
from agentforge.sessions import InMemorySessionService
from agentforge.tracing import SpanStore, StoreSpanExporter, get_tracer

KEY_ALICE = "alice-devui-key-16ch"
KEY_BOB = "bob-devui-key-16char"


@tool
def lookup_order(order_id: str) -> dict[str, str]:
    """Look up an order by id."""
    return {"order_id": order_id, "status": "shipped"}


def _make_dev_client(
    tmp_path: Path,
    *,
    agent: Agent | SequentialAgent | None = None,
    with_store: bool = True,
    keys: dict[str, str] | None = None,
) -> tuple[TestClient, StoreSpanExporter | None]:
    ag = agent or Agent(
        model=MockLlm([tool_call("lookup_order", order_id="A-1"), "Order A-1 shipped."]),
        name="support_agent",
        description="Support helper",
        instruction="Be concise.",
        tools=[lookup_order],
        approval_handler=pause_for_human,
    )
    runner = Runner(ag, session_service=InMemorySessionService(), validate_config=False)
    exporter: StoreSpanExporter | None = None
    store: SpanStore | None = None
    if with_store:
        exporter = StoreSpanExporter(tmp_path / "traces.db")
        get_tracer().add_exporter(exporter)
        store = exporter.store
    auth = ApiKeyAuth(keys) if keys else DevAuth()
    app = create_dev_app(runner, auth=auth, span_store=store)
    return TestClient(app, raise_server_exceptions=False), exporter


def test_dev_api_requires_auth_when_api_key_configured(tmp_path: Path) -> None:
    client, exp = _make_dev_client(tmp_path, keys={KEY_ALICE: "alice:user"})
    try:
        assert client.get("/dev/api/agent").status_code == 401
        assert client.get("/dev/api/traces").status_code == 401
        r = client.get("/dev/api/agent", headers={"Authorization": f"Bearer {KEY_ALICE}"})
        assert r.status_code == 200
    finally:
        if exp is not None:
            get_tracer().remove_exporter(exp)
            exp.shutdown()


def test_agent_introspection_includes_tools_subagents_and_card(tmp_path: Path) -> None:
    worker = Agent(model=MockLlm(["ok"]), name="worker", description="Sub worker", instruction="Work.")
    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="org.acme.support.v1",
            name="Support Orchestrator",
            description="Support orchestrator agent for devui testing",
            agent_type="Testing",
        ),
        specialization=Specialization(primary="code_review"),
    )
    parent = Agent(
        model=MockLlm(["done"]),
        name="orchestrator",
        description="Parent agent",
        instruction="Delegate.",
        tools=[lookup_order, as_tool(worker, description="Run worker")],
        spec=spec,
    )
    client, exp = _make_dev_client(tmp_path, agent=parent)
    try:
        r = client.get("/dev/api/agent", headers={"Authorization": "Bearer dev"})
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "orchestrator"
        assert body["agent_type"] == "Agent"
        assert body["span_store_enabled"] is True
        tool_names = [t["name"] for t in body["tools"]]
        assert tool_names == ["lookup_order", "worker"]
        assert body["tools"][1]["is_sub_agent"] is True
        assert len(body["sub_agents"]) == 1
        assert body["sub_agents"][0]["agent"]["name"] == "worker"
        assert body["agent_card"]["identity"]["agent_id"] == "org.acme.support.v1"
    finally:
        if exp is not None:
            get_tracer().remove_exporter(exp)
            exp.shutdown()


def test_workflow_agent_introspection(tmp_path: Path) -> None:
    a1 = Agent(model=MockLlm(["1"]), name="step_one", description="Step 1")
    a2 = Agent(model=MockLlm(["2"]), name="step_two", description="Step 2")
    wf = SequentialAgent(name="pipeline", description="Two-step pipeline", agents=[a1, a2])
    client, exp = _make_dev_client(tmp_path, agent=wf)
    try:
        r = client.get("/dev/api/agent", headers={"Authorization": "Bearer dev"})
        assert r.status_code == 200
        body = r.json()
        assert body["agent_type"] == "SequentialAgent"
        assert body["workflow"]["shape"] == "sequential"
        assert [a["name"] for a in body["workflow"]["agents"]] == ["step_one", "step_two"]
    finally:
        if exp is not None:
            get_tracer().remove_exporter(exp)
            exp.shutdown()


def test_traces_list_detail_session_and_compare(tmp_path: Path) -> None:
    ag = Agent(
        model=MockLlm(
            [
                tool_call("lookup_order", order_id="A-1"),
                "Order A-1 shipped.",
                "Second answer without tools.",
            ]
        ),
        name="support_agent",
        tools=[lookup_order],
    )
    client, exp = _make_dev_client(tmp_path, agent=ag)
    h = {"Authorization": "Bearer dev"}
    try:
        sid = client.post("/v1/sessions", json={}, headers=h).json()["session_id"]
        r1 = client.post(f"/v1/sessions/{sid}/messages", json={"message": "Where is A-1?"}, headers=h)
        assert r1.status_code == 200
        r2 = client.post(f"/v1/sessions/{sid}/messages", json={"message": "Thanks!"}, headers=h)
        assert r2.status_code == 200
        assert exp is not None
        exp.flush()

        # List traces
        listed = client.get(f"/dev/api/traces?session_id={sid}", headers=h)
        assert listed.status_code == 200
        traces = listed.json()["traces"]
        assert len(traces) == 2

        # Session traces endpoint
        sess_traces = client.get(f"/dev/api/sessions/{sid}/traces", headers=h)
        assert sess_traces.status_code == 200
        tids = sess_traces.json()["trace_ids"]
        assert len(tids) == 2

        # Trace detail
        detail = client.get(f"/dev/api/traces/{tids[0]}", headers=h)
        assert detail.status_code == 200
        detail_body = detail.json()
        assert detail_body["trace_id"] == tids[0]
        assert detail_body["span_count"] >= 3
        assert len(detail_body["tool_calls"]) == 1
        assert detail_body["tool_calls"][0]["name"] == "lookup_order"

        # Side-by-side compare
        diff = client.get(f"/dev/api/traces/compare?a={tids[0]}&b={tids[1]}", headers=h)
        assert diff.status_code == 200
        diff_body = diff.json()
        assert diff_body["deltas"]["tool_sequence_identical"] is False
        assert len(diff_body["tool_sequence_diff"]) == 1
        assert diff_body["tool_sequence_diff"][0]["a"]["name"] == "lookup_order"
        assert diff_body["tool_sequence_diff"][0]["b"] is None
    finally:
        if exp is not None:
            get_tracer().remove_exporter(exp)
            exp.shutdown()


def test_trace_endpoints_enforce_session_ownership_and_503_without_store(tmp_path: Path) -> None:
    client_no_store, _ = _make_dev_client(tmp_path, with_store=False)
    h_dev = {"Authorization": "Bearer dev"}
    assert client_no_store.get("/dev/api/traces", headers=h_dev).status_code == 503
    assert client_no_store.get("/dev/api/agent", headers=h_dev).json()["span_store_enabled"] is False

    client, exp = _make_dev_client(
        tmp_path,
        keys={KEY_ALICE: "alice:user", KEY_BOB: "bob:user"},
    )
    try:
        alice_h = {"Authorization": f"Bearer {KEY_ALICE}"}
        bob_h = {"Authorization": f"Bearer {KEY_BOB}"}
        sid = client.post("/v1/sessions", json={}, headers=alice_h).json()["session_id"]
        assert client.get(f"/dev/api/sessions/{sid}/traces", headers=bob_h).status_code == 404
        assert client.get("/dev/api/traces/nonexistent", headers=alice_h).status_code == 404
    finally:
        if exp is not None:
            get_tracer().remove_exporter(exp)
            exp.shutdown()


def test_child_session_events_drilldown_and_ownership(tmp_path: Path) -> None:
    worker = Agent(model=MockLlm(["Worker finished"]), name="worker", description="Does work")
    parent = Agent(
        model=MockLlm([tool_call("worker", input="run job"), "All done"]),
        name="lead",
        tools=[as_tool(worker, description="Invoke worker")],
    )
    client, exp = _make_dev_client(
        tmp_path,
        agent=parent,
        keys={KEY_ALICE: "alice:user", KEY_BOB: "bob:user"},
    )
    alice_h = {"Authorization": f"Bearer {KEY_ALICE}"}
    bob_h = {"Authorization": f"Bearer {KEY_BOB}"}
    try:
        sid = client.post("/v1/sessions", json={}, headers=alice_h).json()["session_id"]
        turn = client.post(f"/v1/sessions/{sid}/messages", json={"message": "start"}, headers=alice_h)
        assert turn.status_code == 200
        events = turn.json()["events"]
        sub_call = next(e for e in events if e["kind"] == "sub_agent_call")
        child_sid = sub_call["data"]["child_session_id"]

        child_resp = client.get(f"/dev/api/sessions/{child_sid}/child-events", headers=alice_h)
        assert child_resp.status_code == 200
        child_events = child_resp.json()["events"]
        assert any(e["text"] == "Worker finished" for e in child_events)

        # Bob cannot read Alice's child session
        assert client.get(f"/dev/api/sessions/{child_sid}/child-events", headers=bob_h).status_code == 404
    finally:
        if exp is not None:
            get_tracer().remove_exporter(exp)
            exp.shutdown()
