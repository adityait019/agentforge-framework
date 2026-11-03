"""Comprehensive tests for the agentforge distributed tracing subsystem."""
from __future__ import annotations

import asyncio
import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from agentforge import (
    Agent,
    ApprovalBroker,
    ApprovalDecision,
    Event,
    EventKind,
    Message,
    MockLlm,
    Runner,
    SequentialAgent,
    tool,
    tool_call,
)
from agentforge.server.app import create_app
from agentforge.server.auth import DevAuth
from agentforge.tracing import (
    Span,
    SpanEvent,
    SpanKind,
    SpanStatus,
    Tracer,
    InMemorySpanExporter,
    ConsoleSpanExporter,
    JsonSpanExporter,
    current_span,
    current_trace_id,
    current_span_id,
    tracer,
)
from agentforge.tracing.semantic import (
    GEN_AI_SYSTEM,
    GEN_AI_REQUEST_MODEL,
    GEN_AI_USAGE_PROMPT_TOKENS,
    GEN_AI_USAGE_COMPLETION_TOKENS,
    agentforge_AGENT_NAME,
    agentforge_TOOL_NAME,
    agentforge_WORKFLOW_STEP,
    agentforge_HITL_DECISION,
)


def test_span_lifecycle_and_properties():
    span = Span(
        name="test_span",
        kind=SpanKind.INTERNAL,
        attributes={"user_id": "usr_123", "api_key": "sk-secret-1234567890"},
    )
    assert span.trace_id is not None
    assert span.span_id is not None
    assert span.parent_span_id is None
    assert span.status == SpanStatus.UNSET
    assert span.end_time is None
    assert span.duration_ms is None

    # Secret redaction check
    assert span.attributes["api_key"] == "[REDACTED]"
    assert span.attributes["user_id"] == "usr_123"

    span.add_event("checkpoint_reached", {"step": 1})
    assert len(span.events) == 1
    assert span.events[0].name == "checkpoint_reached"
    assert span.events[0].attributes == {"step": 1}

    try:
        raise ValueError("Something went wrong")
    except ValueError as e:
        span.record_exception(e)

    assert span.status == SpanStatus.ERROR
    assert span.status_message == "Something went wrong"
    assert len(span.events) == 2
    assert span.events[1].name == "exception"
    assert span.events[1].attributes["exception.type"] == "ValueError"

    span.end()
    assert span.end_time is not None
    assert span.duration_ms is not None
    assert span.duration_ms >= 0.0


def test_w3c_traceparent():
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    span_id = "00f067aa0ba902b7"
    span = Span(name="w3c_test", trace_id=trace_id, span_id=span_id)

    tp = span.to_traceparent()
    assert tp == f"00-{trace_id}-{span_id}-01"

    parsed_tid, parsed_sid, _ = Span.from_traceparent(tp)
    assert parsed_tid == trace_id
    assert parsed_sid == span_id

    # Invalid header handling
    invalid_tid, invalid_sid, _ = Span.from_traceparent("invalid-header")
    assert invalid_tid is None
    assert invalid_sid is None


def test_tracer_context_and_nesting():
    exporter = InMemorySpanExporter()
    test_tracer = Tracer(service_name="test-service", exporters=[exporter])

    with test_tracer.span("root", kind=SpanKind.SERVER) as root:
        assert current_span() is root
        assert current_trace_id() == root.trace_id
        assert current_span_id() == root.span_id

        with test_tracer.span("child_1", kind=SpanKind.INTERNAL) as child1:
            assert current_span() is child1
            assert child1.trace_id == root.trace_id
            assert child1.parent_span_id == root.span_id

        assert current_span() is root

        with test_tracer.span("child_2", kind=SpanKind.CLIENT) as child2:
            assert child2.trace_id == root.trace_id
            assert child2.parent_span_id == root.span_id

    assert current_span() is None
    assert current_trace_id() is None
    assert current_span_id() is None

    spans = exporter.get_finished_spans()
    assert len(spans) == 3
    # Order of completion: child1, child2, root
    assert spans[0].name == "child_1"
    assert spans[1].name == "child_2"
    assert spans[2].name == "root"


def test_exporters():
    exporter = InMemorySpanExporter()
    json_exporter = JsonSpanExporter()
    console_exporter = ConsoleSpanExporter()

    test_tracer = Tracer(service_name="exporter-test", exporters=[exporter, json_exporter, console_exporter])

    with test_tracer.span("sample", attributes={"metric": 42}) as sp:
        pass

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    raw_json = json_exporter.get_json_lines()
    assert len(raw_json) == 1
    data = json.loads(raw_json[0])
    assert data["name"] == "sample"
    assert data["attributes"]["metric"] == 42


def test_event_automatic_trace_correlation():
    exporter = InMemorySpanExporter()
    test_tracer = Tracer(service_name="event-corr", exporters=[exporter])

    # Outside span: trace_id and span_id should be None
    evt_outside = Event(author="user", kind=EventKind.MESSAGE, message=Message.user("Outside"))
    assert evt_outside.trace_id is None
    assert evt_outside.span_id is None

    # Inside span: trace_id and span_id should auto-populate
    with test_tracer.span("operation") as sp:
        evt_inside = Event(author="user", kind=EventKind.MESSAGE, message=Message.user("Inside"))
        assert evt_inside.trace_id == sp.trace_id
        assert evt_inside.span_id == sp.span_id


@pytest.mark.asyncio
async def test_runner_and_agent_tracing():
    exporter = InMemorySpanExporter()
    tracer.add_exporter(exporter)
    try:
        llm = MockLlm(["Hello world!"])
        agent = Agent(name="test_llm_agent", model=llm, instruction="You are a helpful assistant.")
        runner = Runner(agent=agent)
        session_id = "sess_trace_test"

        events = []
        async for evt in runner.run_stream("Hi", session_id=session_id):
            events.append(evt)

        # Verify event correlation
        assert len(events) > 0
        for evt in events:
            assert evt.trace_id is not None
            assert evt.span_id is not None

        # Check emitted spans
        spans = exporter.get_finished_spans()
        span_names = [s.name for s in spans]

        # Should contain LLM call span and agent turn span
        assert any("llm.generate" in name for name in span_names)
        assert any("agent.run" in name for name in span_names)

        llm_span = next(s for s in spans if "llm.generate" in s.name)
        assert llm_span.kind == SpanKind.LLM
        assert llm_span.attributes[GEN_AI_SYSTEM] == "agentforge"
        assert llm_span.attributes[GEN_AI_REQUEST_MODEL] == "mock"
        assert GEN_AI_USAGE_PROMPT_TOKENS in llm_span.attributes

        agent_span = next(s for s in spans if "agent.run" in s.name)
        assert agent_span.kind == SpanKind.AGENT
        assert agent_span.attributes[agentforge_AGENT_NAME] == "test_llm_agent"
        assert agent_span.trace_id == llm_span.trace_id
        assert llm_span.parent_span_id == agent_span.span_id

    finally:
        tracer.remove_exporter(exporter)


@pytest.mark.asyncio
async def test_llm_agent_tool_tracing():
    exporter = InMemorySpanExporter()
    tracer.add_exporter(exporter)
    try:
        @tool
        def add(a: int, b: int) -> int:
            """Add two numbers."""
            return a + b

        llm = MockLlm([tool_call("add", a=2, b=3), "The sum is 5."])
        agent = Agent(
            name="math_agent",
            model=llm,
            instruction="Math helper",
            tools=[add],
        )

        runner = Runner(agent=agent)
        async for _ in runner.run_stream("2 + 3", session_id="sess_math"):
            pass

        spans = exporter.get_finished_spans()
        tool_spans = [s for s in spans if s.kind == SpanKind.TOOL]
        assert len(tool_spans) == 1
        tool_span = tool_spans[0]
        assert tool_span.name == "tool.add"
        assert tool_span.attributes[agentforge_TOOL_NAME] == "add"
        assert tool_span.status == SpanStatus.OK

    finally:
        tracer.remove_exporter(exporter)


@pytest.mark.asyncio
async def test_workflow_agent_tracing():
    exporter = InMemorySpanExporter()
    tracer.add_exporter(exporter)
    try:
        sub_agent1 = Agent(name="sub1", model=MockLlm(["Step 1 complete"]), instruction="step 1")
        sub_agent2 = Agent(name="sub2", model=MockLlm(["Step 2 complete"]), instruction="step 2")

        workflow = SequentialAgent(name="seq_workflow", agents=[sub_agent1, sub_agent2])
        runner = Runner(agent=workflow)

        async for _ in runner.run_stream("run pipeline", session_id="sess_wf"):
            pass

        spans = exporter.get_finished_spans()
        wf_spans = [s for s in spans if s.kind == SpanKind.WORKFLOW]
        assert len(wf_spans) == 2
        assert str(wf_spans[0].attributes[agentforge_WORKFLOW_STEP]) == "0"
        assert str(wf_spans[1].attributes[agentforge_WORKFLOW_STEP]) == "1"

    finally:
        tracer.remove_exporter(exporter)


@pytest.mark.asyncio
async def test_hitl_approval_tracing():
    exporter = InMemorySpanExporter()
    tracer.add_exporter(exporter)
    try:
        @tool(requires_human_approval=True)
        def delete_account(user_id: str) -> str:
            """Delete user account."""
            return f"deleted {user_id}"

        async def auto_approve(req):
            return True

        agent = Agent(
            name="admin_agent",
            model=MockLlm([tool_call("delete_account", user_id="u123"), "Account was deleted."]),
            tools=[delete_account],
            approval_handler=auto_approve,
        )

        runner = Runner(agent=agent)
        async for _ in runner.run_stream("delete u123", session_id="sess_hitl"):
            pass

        spans = exporter.get_finished_spans()
        hitl_spans = [s for s in spans if s.kind == SpanKind.HITL]
        assert len(hitl_spans) == 1
        assert hitl_spans[0].attributes[agentforge_HITL_DECISION] == "approved"

    finally:
        tracer.remove_exporter(exporter)


@pytest.mark.asyncio
async def test_server_w3c_traceparent_propagation():
    mock_agent = MagicMock()
    mock_agent.name = "server_agent"
    mock_runner = MagicMock(spec=Runner)
    mock_runner.agent = mock_agent
    mock_runner._ensure_started = AsyncMock()

    app = create_app(mock_runner, auth=DevAuth())

    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app)
    incoming_tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    incoming_sid = "00f067aa0ba902b7"
    incoming_tp = f"00-{incoming_tid}-{incoming_sid}-01"

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health", headers={"traceparent": incoming_tp})
        assert resp.status_code == 200
        # Should return traceparent in response headers with matching trace_id
        resp_tp = resp.headers.get("traceparent")
        assert resp_tp is not None
        res_tid, res_sid, _ = Span.from_traceparent(resp_tp)
        assert res_tid == incoming_tid
        assert res_sid != incoming_sid  # Child span ID
