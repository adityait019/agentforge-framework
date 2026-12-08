"""The event API shape carries what a trace viewer needs: trace/span ids, usage, tool calls."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from agentforge import Agent, Event, EventKind, Message, MockLlm, Runner, tool, tool_call
from agentforge.models.base import ToolCall, Usage
from agentforge.server import ApiKeyAuth, ServerConfig, create_app
from agentforge.server.models import EventOut, event_to_out
from agentforge.server.ws import _event_out as ws_event_out
from agentforge.sessions import InMemorySessionService
from agentforge.tracing import InMemorySpanExporter, tracer

KEY = "valid-key-16-chars-long"
HEADERS = {"Authorization": f"Bearer {KEY}"}


@tool
def charge(amount: int, password: str = "") -> str:
    """Charge an amount."""
    return f"charged {amount}"


def _client() -> TestClient:
    agent = Agent(
        name="shop",
        model=MockLlm([tool_call("charge", amount=5, password="hunter2"), "Charged 5."]),
        instruction="Sell things.",
        tools=[charge],
    )
    runner = Runner(agent, session_service=InMemorySessionService(), validate_config=False)
    return TestClient(
        create_app(runner, auth=ApiKeyAuth({KEY: "alice:user,approver"}), config=ServerConfig()),
        raise_server_exceptions=False,
    )


def _kinds(events: list[dict]) -> list[str]:
    return [e["kind"] for e in events]


def test_json_turn_exposes_trace_usage_and_tool_calls():
    exporter = InMemorySpanExporter()
    tracer.add_exporter(exporter)
    try:
        r = _client().post("/v1/sessions/ses_ev/messages", json={"message": "buy"}, headers=HEADERS)
        assert r.status_code == 200
        events = r.json()["events"]
    finally:
        tracer.remove_exporter(exporter)

    # a turn returns what the agent emitted; the user's message lives in the session history
    assert _kinds(events) == ["tool_call", "tool_result", "message"]
    call, result, final = events

    # every event points at a real span of one trace
    assert len({e["trace_id"] for e in events}) == 1
    spans = {s.span_id: s for s in exporter.get_finished_spans()}
    for e in events:
        assert e["span_id"] in spans and spans[e["span_id"]].trace_id == e["trace_id"]

    assert call["role"] == "assistant"
    assert call["usage"] == {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
    (tc,) = call["tool_calls"]
    assert tc["name"] == "charge" and tc["arguments"]["amount"] == 5
    assert tc["arguments"]["password"] == "[REDACTED]"  # same treatment as audit log / spans

    assert result["role"] == "tool" and result["tool_name"] == "charge"
    assert result["tool_call_id"] == tc["id"]
    assert final["is_final"] and final["text"] == "Charged 5." and final["tool_calls"] == []


def test_get_events_endpoint_has_the_same_fields():
    client = _client()
    client.post("/v1/sessions/ses_ev2/messages", json={"message": "buy"}, headers=HEADERS)
    page = client.get("/v1/sessions/ses_ev2/events", headers=HEADERS).json()["events"]
    assert _kinds(page) == [
        "message",
        "tool_call",
        "tool_result",
        "message",
    ]  # history includes the user turn
    assert all(e["trace_id"] and e["span_id"] for e in page)
    assert page[0]["role"] == "user" and page[0]["usage"] is None
    assert page[1]["tool_calls"][0]["name"] == "charge"
    assert len({e["trace_id"] for e in page}) == 1


def test_sse_stream_events_carry_the_new_fields():
    client = _client()
    with client.stream(
        "POST",
        "/v1/sessions/ses_sse/messages",
        json={"message": "buy"},
        headers={**HEADERS, "Accept": "text/event-stream"},
    ) as r:
        body = "".join(r.iter_text())
    payloads = [
        json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ") and line != "data: {}"
    ]
    tool_calls = [p for p in payloads if p.get("kind") == "tool_call"]
    assert tool_calls and tool_calls[0]["tool_calls"][0]["name"] == "charge"
    assert all(p["trace_id"] for p in payloads if "kind" in p)


def test_error_events_carry_the_error_text():
    ev = Event(author="bot", kind=EventKind.ERROR, error="ModelError: boom")
    assert event_to_out(ev).error == "ModelError: boom"


def test_old_clients_still_validate_new_fields_are_optional():
    legacy = {
        "id": "e",
        "kind": "message",
        "author": "user",
        "text": "hi",
        "is_final": False,
        "timestamp": "2026-01-01T00:00:00Z",
    }
    out = EventOut.model_validate(legacy)
    assert out.trace_id is None and out.usage is None and out.tool_calls == []


def test_websocket_payload_keeps_its_wire_format_and_gains_the_new_fields():
    ev = Event(
        author="bot",
        kind=EventKind.TOOL_CALL,
        usage=Usage(prompt_tokens=3, completion_tokens=4, total_tokens=7),
        message=Message.assistant(tool_calls=[ToolCall(id="c1", name="charge", arguments={"amount": 1})]),
    )
    out = ws_event_out(ev)
    assert out["kind"] == "tool_call" and out["timestamp"].endswith(
        "+00:00"
    )  # unchanged for existing clients
    assert out["tool_calls"][0]["name"] == "charge" and out["usage"]["total_tokens"] == 7


def test_trace_and_span_ids_survive_the_json_round_trip_the_stores_use():
    """Postgres and Redis session stores persist `event.model_dump_json()` and read it back with
    `Event.model_validate_json`; the ids must make it through so history stays joinable to traces."""
    ev = Event(
        author="bot",
        kind=EventKind.MESSAGE,
        message=Message.assistant("hi"),
        trace_id="a" * 32,
        span_id="b" * 16,
    )
    back = Event.model_validate_json(ev.model_dump_json())
    assert (back.trace_id, back.span_id) == ("a" * 32, "b" * 16)
