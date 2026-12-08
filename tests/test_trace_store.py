"""Tests for the SQLite span store and its non-blocking exporter."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agentforge import Agent, MockLlm, Runner, tool, tool_call
from agentforge.tracing import (
    GEN_AI_USAGE_COST_USD,
    GEN_AI_USAGE_TOTAL_TOKENS,
    Span,
    SpanKind,
    SpanStore,
    StoreSpanExporter,
    Tracer,
    agentforge_SESSION_ID,
    install_span_store,
    tracer,
)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "traces.db"


@pytest.fixture
def local(db: Path):
    """An isolated tracer that writes only to a temp store (the global tracer is untouched)."""
    exporter = StoreSpanExporter(db)
    t = Tracer(service_name="test", exporters=[exporter])
    yield t, exporter
    exporter.shutdown()


def _make_trace(
    t: Tracer,
    *,
    session: str | None = "ses_1",
    tokens: int = 0,
    cost: float | None = None,
    fail: bool = False,
) -> str:
    attrs = {agentforge_SESSION_ID: session} if session else {}
    with t.span("agent.run bot", kind=SpanKind.AGENT, attributes=attrs) as root:
        with t.span("llm.generate m", kind=SpanKind.LLM) as llm:
            if tokens:
                llm.set_attribute(GEN_AI_USAGE_TOTAL_TOKENS, tokens)
            if cost is not None:
                llm.set_attribute(GEN_AI_USAGE_COST_USD, cost)
        try:
            with t.span("tool.x", kind=SpanKind.TOOL):
                if fail:
                    raise RuntimeError("boom")
        except RuntimeError:
            pass
    return root.trace_id


def test_roundtrip_preserves_span_dict(local):
    t, exporter = local
    with t.span("op", kind=SpanKind.TOOL, attributes={"k": {"nested": [1, 2]}, "password": "hunter2"}) as sp:
        sp.add_event("checkpoint", {"n": 1})
    exporter.flush()

    (stored,) = exporter.store.get_trace(sp.trace_id)
    original = sp.to_dict()
    assert stored == original  # same shape Span.to_dict() produces, incl. events and redaction
    assert stored["attributes"]["password"] == "[REDACTED]"


def test_get_trace_orders_by_start_and_keeps_parent_links(local):
    t, exporter = local
    trace_id = _make_trace(t)
    exporter.flush()

    spans = exporter.store.get_trace(trace_id)
    assert [s["name"] for s in spans] == ["agent.run bot", "llm.generate m", "tool.x"]
    root = spans[0]
    assert root["parent_span_id"] is None
    assert {s["parent_span_id"] for s in spans[1:]} == {root["span_id"]}


def test_list_traces_summary(local):
    t, exporter = local
    tid = _make_trace(t, tokens=120, cost=0.0042)
    exporter.flush()

    (summary,) = exporter.store.list_traces()
    assert summary.trace_id == tid
    assert summary.root_name == "agent.run bot"
    assert summary.session_id == "ses_1"
    assert summary.span_count == 3
    assert summary.error_count == 0 and summary.status == "ok"
    assert summary.total_tokens == 120
    assert summary.cost_usd == pytest.approx(0.0042)
    assert summary.duration_ms >= 0
    assert summary.to_dict()["status"] == "ok"


def test_cost_is_none_when_no_span_has_a_price(local):
    t, exporter = local
    _make_trace(t, tokens=10)
    exporter.flush()
    assert exporter.store.list_traces()[0].cost_usd is None


def test_list_traces_filters_and_paging(local):
    t, exporter = local
    ok_a = _make_trace(t, session="ses_a")
    bad_b = _make_trace(t, session="ses_b", fail=True)
    ok_a2 = _make_trace(t, session="ses_a")
    exporter.flush()
    store = exporter.store

    assert [s.trace_id for s in store.list_traces()] == [ok_a2, bad_b, ok_a]  # newest first
    assert [s.trace_id for s in store.list_traces(status="error")] == [bad_b]
    assert store.list_traces(status="error")[0].error_count == 1
    assert {s.trace_id for s in store.list_traces(status="ok")} == {ok_a, ok_a2}
    assert {s.trace_id for s in store.list_traces(session_id="ses_a")} == {ok_a, ok_a2}
    assert [s.trace_id for s in store.list_traces(limit=1, offset=1)] == [bad_b]
    # the session filter keeps whole traces: the summary still counts all of their spans
    assert store.list_traces(session_id="ses_b")[0].span_count == 3

    future = datetime.now(UTC) + timedelta(hours=1)
    assert store.list_traces(since=future) == []
    with pytest.raises(ValueError):
        store.list_traces(status="weird")


def test_trace_ids_for_session_oldest_first(local):
    t, exporter = local
    first = _make_trace(t, session="ses_a")
    _make_trace(t, session="ses_b")
    second = _make_trace(t, session="ses_a")
    exporter.flush()
    assert exporter.store.trace_ids_for_session("ses_a") == [first, second]
    assert exporter.store.trace_ids_for_session("nope") == []


def test_root_is_found_even_when_parent_span_is_not_stored(local):
    """A trace started by an incoming `traceparent` points at a parent we never stored."""
    t, exporter = local
    with t.span("child-of-remote", parent_span_id="a" * 16, trace_id="b" * 32):
        with t.span("grandchild"):
            pass
    exporter.flush()
    (summary,) = exporter.store.list_traces()
    assert summary.root_name == "child-of-remote"


def test_prune_removes_old_spans(local):
    t, exporter = local
    _make_trace(t)
    exporter.flush()
    store = exporter.store
    assert store.prune(datetime.now(UTC) - timedelta(hours=1)) == 0
    assert store.prune(datetime.now(UTC) + timedelta(hours=1)) == 3
    assert store.count_spans() == 0


def test_data_survives_reopening_the_database(db: Path):
    exporter = StoreSpanExporter(db)
    t = Tracer(exporters=[exporter])
    tid = _make_trace(t)
    exporter.shutdown()

    reopened = SpanStore(db)
    assert [s["name"] for s in reopened.get_trace(tid)][0] == "agent.run bot"


def test_export_never_blocks_and_drops_when_queue_is_full(db: Path):
    started, gate = threading.Event(), threading.Event()

    class SlowStore(SpanStore):
        def add_rows(self, rows):  # the writer thread stalls here
            started.set()
            gate.wait(5)
            super().add_rows(rows)

    exporter = StoreSpanExporter(SlowStore(db), max_queue=1)
    t = Tracer(exporters=[exporter])
    try:
        with t.span("first"):
            pass
        assert started.wait(2), "writer never picked up the first span"

        t0 = time.perf_counter()
        for i in range(5):  # 1 fits in the queue, 4 are dropped
            with t.span(f"s{i}"):
                pass
        assert time.perf_counter() - t0 < 1.0  # the producer was not held up by the stuck writer
        assert exporter.dropped == 4
    finally:
        gate.set()
        exporter.shutdown()
    assert exporter.store.count_spans() == 2  # "first" plus the one that fit


def test_writer_errors_are_counted_not_raised(db: Path):
    class BrokenStore(SpanStore):
        def add_rows(self, rows):
            raise sqlite_error

    import sqlite3

    sqlite_error = sqlite3.OperationalError("disk I/O error")
    exporter = StoreSpanExporter(BrokenStore(db))
    t = Tracer(exporters=[exporter])
    with t.span("x"):
        pass
    assert exporter.drain()
    assert exporter.write_errors == 1
    exporter.shutdown()


def test_shutdown_is_idempotent_and_later_exports_are_ignored(db: Path):
    exporter = StoreSpanExporter(db)
    exporter.shutdown()
    exporter.shutdown()
    exporter.export(Span("late"))
    assert exporter.store.count_spans() == 0


def test_in_memory_path_is_rejected():
    with pytest.raises(ValueError):
        SpanStore(":memory:")


def test_install_span_store_is_idempotent_per_path(db: Path):
    t = Tracer(exporters=[])
    a = install_span_store(db, tracer=t)
    b = install_span_store(db, tracer=t)
    assert a is b and t.exporters == [a]
    other = install_span_store(db.with_name("other.db"), tracer=t)
    assert other is not a and len(t.exporters) == 2
    a.shutdown()
    other.shutdown()


@pytest.mark.asyncio
async def test_agent_run_lands_in_the_store_as_one_session_trace(db: Path):
    @tool
    def add(a: int, b: int) -> int:
        """Add two numbers."""
        return a + b

    exporter = install_span_store(db)  # global tracer, like a real app
    try:
        agent = Agent(
            name="math", model=MockLlm([tool_call("add", a=2, b=3), "5"]), instruction="m", tools=[add]
        )
        async for _ in Runner(agent=agent).run_stream("2+3", session_id="ses_store_e2e"):
            pass
        assert exporter.drain()

        (summary,) = exporter.store.list_traces(session_id="ses_store_e2e")
        assert summary.root_name == "agent.run math"
        assert summary.error_count == 0
        assert summary.total_tokens == 4  # two MockLlm calls x 2 tokens
        spans = exporter.store.get_trace(summary.trace_id)
        assert {s["kind"] for s in spans} >= {"agent", "llm", "tool"}
        assert exporter.store.trace_ids_for_session("ses_store_e2e") == [summary.trace_id]
    finally:
        tracer.remove_exporter(exporter)
        exporter.shutdown()
