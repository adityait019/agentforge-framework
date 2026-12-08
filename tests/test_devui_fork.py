"""Tests for Phase 8.2 turn-boundary session forking."""

from __future__ import annotations

from fastapi.testclient import TestClient

from agentforge import Agent, MockLlm, Runner, pause_for_human, tool, tool_call
from agentforge.devui import create_dev_app, valid_fork_points
from agentforge.server import ApiKeyAuth
from agentforge.sessions import InMemorySessionService

KEY_ALICE = "alice-fork-key-16ch!"
KEY_BOB = "bob-fork-key-16char!"


@tool(requires_human_approval=True)
def risky_op(target: str) -> str:
    """Perform a gated action."""
    return f"done:{target}"


def _make_fork_client(agent: Agent | None = None) -> tuple[TestClient, InMemorySessionService]:
    ag = agent or Agent(
        model=MockLlm(["First reply", "Second reply", "Edited reply"]),
        name="fork_agent",
        instruction="Helpful.",
    )
    svc = InMemorySessionService()
    runner = Runner(ag, session_service=svc, validate_config=False)
    auth = ApiKeyAuth({KEY_ALICE: "alice:user,approver", KEY_BOB: "bob:user"})
    app = create_dev_app(runner, auth=auth)
    return TestClient(app, raise_server_exceptions=False), svc


def test_fork_at_settled_boundaries_and_edit_resend() -> None:
    client, svc = _make_fork_client()
    h = {"Authorization": f"Bearer {KEY_ALICE}"}
    sid = client.post("/v1/sessions", json={"state": {"tier": "gold"}}, headers=h).json()["session_id"]

    client.post(f"/v1/sessions/{sid}/messages", json={"message": "Turn one"}, headers=h)
    client.post(f"/v1/sessions/{sid}/messages", json={"message": "Turn two"}, headers=h)

    fp = client.get(f"/dev/api/sessions/{sid}/fork-points", headers=h).json()
    assert fp["event_count"] == 4
    assert fp["has_state"] is True
    assert fp["valid_fork_points"] == [0, 2, 4]

    # Fork before Turn two (index 2) — mid-history defaults to empty state + warning
    fork_resp = client.post(
        f"/dev/api/sessions/{sid}/fork",
        json={"before_index": 2},
        headers=h,
    )
    assert fork_resp.status_code == 201
    fdata = fork_resp.json()
    assert fdata["copied_events"] == 2
    assert fdata["state_mode"] == "empty"
    assert fdata["state_warning"] is not None
    forked_sid = fdata["session_id"]

    # Continue on the forked session ("edit and resend")
    r_cont = client.post(
        f"/v1/sessions/{forked_sid}/messages", json={"message": "Edited turn two"}, headers=h
    )
    assert r_cont.status_code == 200
    assert r_cont.json()["text"] == "Edited reply"

    # Original session is untouched (still 4 events, state preserved)
    orig_events = client.get(f"/v1/sessions/{sid}/events", headers=h).json()["events"]
    assert len(orig_events) == 4
    assert orig_events[2]["text"] == "Turn two"

    # Forked events received fresh IDs
    forked_events = client.get(f"/v1/sessions/{forked_sid}/events", headers=h).json()["events"]
    assert len(forked_events) == 4
    assert forked_events[0]["id"] != orig_events[0]["id"]
    assert forked_events[2]["text"] == "Edited turn two"


def test_fork_rejects_unsettled_boundary_during_pending_hitl() -> None:
    ag = Agent(
        model=MockLlm([tool_call("risky_op", target="db"), "Completed"]),
        name="hitl_fork_agent",
        tools=[risky_op],
        approval_handler=pause_for_human,
    )
    client, _ = _make_fork_client(ag)
    h = {"Authorization": f"Bearer {KEY_ALICE}"}
    sid = client.post("/v1/sessions", json={}, headers=h).json()["session_id"]

    res = client.post(f"/v1/sessions/{sid}/messages", json={"message": "Run risky op"}, headers=h).json()
    assert res["interrupted"] is True

    fp = client.get(f"/dev/api/sessions/{sid}/fork-points", headers=h).json()
    # Only 0 is settled; mid-turn tool_call/approval_request/interrupt indices are excluded
    assert fp["valid_fork_points"] == [0]

    bad_fork = client.post(
        f"/dev/api/sessions/{sid}/fork",
        json={"before_index": len(client.get(f"/v1/sessions/{sid}/events", headers=h).json()["events"])},
        headers=h,
    )
    assert bad_fork.status_code == 422


def test_fork_state_modes_and_ownership() -> None:
    client, _ = _make_fork_client()
    alice_h = {"Authorization": f"Bearer {KEY_ALICE}"}
    bob_h = {"Authorization": f"Bearer {KEY_BOB}"}

    sid = client.post("/v1/sessions", json={"state": {"k": "v"}}, headers=alice_h).json()["session_id"]
    client.post(f"/v1/sessions/{sid}/messages", json={"message": "Hello"}, headers=alice_h)

    # Full-history fork defaults to copying current state
    full_fork = client.post(f"/dev/api/sessions/{sid}/fork", json={}, headers=alice_h)
    assert full_fork.status_code == 201
    assert full_fork.json()["state_mode"] == "copy_current"
    assert full_fork.json()["state_warning"] is None

    # State override works
    override_fork = client.post(
        f"/dev/api/sessions/{sid}/fork",
        json={"before_index": 0, "state": {"custom": 1}},
        headers=alice_h,
    )
    assert override_fork.status_code == 201
    assert override_fork.json()["state_mode"] == "override"

    # Non-owner gets 404
    assert client.post(f"/dev/api/sessions/{sid}/fork", json={}, headers=bob_h).status_code == 404
    assert client.get(f"/dev/api/sessions/{sid}/fork-points", headers=bob_h).status_code == 404


def test_valid_fork_points_empty_session() -> None:
    import asyncio

    svc = InMemorySessionService()
    sess = asyncio.run(svc.create_session(app_name="app", user_id="u"))
    assert valid_fork_points(sess) == [0]
