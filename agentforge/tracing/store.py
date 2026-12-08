"""A queryable span store (SQLite) and the exporter that fills it.

Spans normally vanish into logs. ``StoreSpanExporter`` keeps them so a developer (or the dev UI)
can ask "show me the trace for this session"::

    from agentforge.tracing import install_span_store
    exporter = install_span_store(".agentforge/traces.db")
    ...run agents...
    exporter.flush()
    exporter.store.list_traces(session_id="ses_123")
    exporter.store.get_trace(trace_id)

Design notes
------------
* ``export()`` is called synchronously from whatever code ends a span, often on the event loop.
  It therefore only serialises the span and puts it on a bounded queue; a daemon thread does
  the SQLite writes. When the queue is full the span is dropped and counted in ``dropped``
  rather than slowing the agent down.
* The database runs in WAL mode and every read opens its own short-lived connection, so a
  server can read while the writer thread writes (and other processes can read the file too).
* Only a file path is supported (no ``:memory:``), because reader and writer use separate
  connections.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import queue
import sqlite3
import threading
import time
from collections.abc import Iterable, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agentforge.tracing.exporters import BaseSpanExporter
from agentforge.tracing.semantic import agentforge_SESSION_ID
from agentforge.tracing.span import Span

log = logging.getLogger("agentforge.tracing")

DEFAULT_STORE_PATH = ".agentforge/traces.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS spans (
    trace_id       TEXT NOT NULL,
    span_id        TEXT NOT NULL,
    parent_span_id TEXT,
    name           TEXT NOT NULL,
    kind           TEXT NOT NULL,
    status         TEXT NOT NULL,
    status_message TEXT,
    start_time     TEXT NOT NULL,
    end_time       TEXT,
    start_ts       REAL NOT NULL,
    end_ts         REAL,
    duration_ms    REAL,
    session_id     TEXT,
    attributes     TEXT NOT NULL,
    events         TEXT NOT NULL,
    PRIMARY KEY (trace_id, span_id)
);
CREATE INDEX IF NOT EXISTS idx_spans_session ON spans(session_id) WHERE session_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_spans_start ON spans(start_ts);
"""

_INSERT = """
INSERT OR REPLACE INTO spans (
    trace_id, span_id, parent_span_id, name, kind, status, status_message,
    start_time, end_time, start_ts, end_ts, duration_ms, session_id, attributes, events
) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
"""

type _Row = tuple[Any, ...]


def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def span_to_row(span: Span | dict[str, Any]) -> _Row:
    """Serialise a finished span into a table row (done on the caller's thread on purpose:
    the span's attribute dicts must not be read later from the writer thread)."""
    d = span.to_dict() if isinstance(span, Span) else span
    attrs = d.get("attributes") or {}
    session_id = attrs.get(agentforge_SESSION_ID)
    return (
        d["trace_id"],
        d["span_id"],
        d.get("parent_span_id"),
        d["name"],
        d["kind"],
        d["status"],
        d.get("status_message"),
        d["start_time"],
        d.get("end_time"),
        _epoch(d["start_time"]),
        _epoch(d.get("end_time")),
        d.get("duration_ms"),
        str(session_id) if session_id is not None else None,
        json.dumps(attrs, ensure_ascii=False, default=str),
        json.dumps(d.get("events") or [], ensure_ascii=False, default=str),
    )


def _row_to_span(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "name": row["name"],
        "trace_id": row["trace_id"],
        "span_id": row["span_id"],
        "parent_span_id": row["parent_span_id"],
        "kind": row["kind"],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "duration_ms": row["duration_ms"],
        "status": row["status"],
        "status_message": row["status_message"],
        "attributes": json.loads(row["attributes"]),
        "events": json.loads(row["events"]),
    }


@dataclass
class TraceSummary:
    """One line of a trace list."""

    trace_id: str
    root_name: str
    session_id: str | None
    start_time: str
    duration_ms: float
    span_count: int
    error_count: int
    total_tokens: int
    cost_usd: float | None

    @property
    def status(self) -> str:
        return "error" if self.error_count else "ok"

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "status": self.status}


class SpanStore:
    """SQLite-backed storage for finished spans."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = str(path)
        if self.path == ":memory:":
            raise ValueError("SpanStore needs a file path; ':memory:' is not supported")
        Path(self.path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.path = str(Path(self.path).expanduser())
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    # ---- writes -------------------------------------------------------------------------------

    def add(self, span: Span | dict[str, Any]) -> None:
        self.add_rows([span_to_row(span)])

    def add_rows(self, rows: Sequence[_Row]) -> None:
        if not rows:
            return
        with closing(self._connect()) as conn:
            conn.executemany(_INSERT, rows)
            conn.commit()

    def prune(self, older_than: datetime) -> int:
        """Delete spans that started before ``older_than``; returns how many were removed."""
        with closing(self._connect()) as conn:
            cur = conn.execute("DELETE FROM spans WHERE start_ts < ?", (older_than.timestamp(),))
            conn.commit()
            return cur.rowcount

    def clear(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM spans")
            conn.commit()

    # ---- reads --------------------------------------------------------------------------------

    def count_spans(self) -> int:
        with closing(self._connect()) as conn:
            return int(conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0])

    def get_trace(self, trace_id: str) -> list[dict[str, Any]]:
        """All spans of a trace in start order, as the dicts ``Span.to_dict()`` produces."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM spans WHERE trace_id = ? ORDER BY start_ts, rowid", (trace_id,)
            ).fetchall()
        return [_row_to_span(r) for r in rows]

    def trace_ids_for_session(self, session_id: str) -> list[str]:
        """Trace ids that contain an ``agent.run`` span of this session, oldest first."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT trace_id FROM spans WHERE session_id = ? GROUP BY trace_id ORDER BY MIN(start_ts)",
                (session_id,),
            ).fetchall()
        return [r["trace_id"] for r in rows]

    def list_traces(
        self,
        *,
        session_id: str | None = None,
        status: str | None = None,
        since: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TraceSummary]:
        """Trace summaries, newest first.

        ``status`` is ``"error"`` (some span failed) or ``"ok"``. ``session_id`` keeps traces
        that contain a span of that session, but the summary still covers the whole trace.
        """
        if status not in (None, "ok", "error"):
            raise ValueError("status must be 'ok', 'error' or None")
        where = ""
        params: list[Any] = []
        if session_id is not None:
            where = "WHERE trace_id IN (SELECT trace_id FROM spans WHERE session_id = ?)"
            params.append(session_id)
        having: list[str] = []
        if status == "error":
            having.append("SUM(status = 'error') > 0")
        elif status == "ok":
            having.append("SUM(status = 'error') = 0")
        if since is not None:
            having.append("MIN(start_ts) >= ?")
            params.append(since.timestamp())
        sql = f"""
            SELECT trace_id,
                   MIN(start_ts) AS first_ts,
                   MAX(COALESCE(end_ts, start_ts)) AS last_ts,
                   COUNT(*) AS span_count,
                   SUM(status = 'error') AS error_count,
                   MAX(session_id) AS session_id,
                   SUM(CASE WHEN kind = 'llm'
                            THEN COALESCE(json_extract(attributes, '$."gen_ai.usage.total_tokens"'), 0)
                            ELSE 0 END) AS total_tokens,
                   SUM(CASE WHEN kind = 'llm'
                            THEN json_extract(attributes, '$."gen_ai.usage.cost_usd"') END) AS cost_usd
            FROM spans {where}
            GROUP BY trace_id
            {"HAVING " + " AND ".join(having) if having else ""}
            ORDER BY first_ts DESC
            LIMIT ? OFFSET ?
        """  # noqa: S608 - only fixed fragments are interpolated; values are bound
        with closing(self._connect()) as conn:
            heads = conn.execute(sql, [*params, limit, offset]).fetchall()
            roots = self._root_names(conn, [h["trace_id"] for h in heads])
        return [
            TraceSummary(
                trace_id=h["trace_id"],
                root_name=roots.get(h["trace_id"], ""),
                session_id=h["session_id"],
                start_time=datetime.fromtimestamp(h["first_ts"], UTC).isoformat(),
                duration_ms=round((h["last_ts"] - h["first_ts"]) * 1000.0, 2),
                span_count=h["span_count"],
                error_count=int(h["error_count"] or 0),
                total_tokens=int(h["total_tokens"] or 0),
                cost_usd=h["cost_usd"],
            )
            for h in heads
        ]

    @staticmethod
    def _root_names(conn: sqlite3.Connection, trace_ids: Iterable[str]) -> dict[str, str]:
        """Name of each trace's root: its earliest span whose parent is absent from the trace.

        A trace can be started by an incoming ``traceparent``, so a root may point at a parent
        that was never stored here.
        """
        ids = list(trace_ids)
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT trace_id, span_id, parent_span_id, name FROM spans "  # noqa: S608
            f"WHERE trace_id IN ({marks}) ORDER BY start_ts, rowid",
            ids,
        ).fetchall()
        known: dict[str, set[str]] = {}
        for r in rows:
            known.setdefault(r["trace_id"], set()).add(r["span_id"])
        out: dict[str, str] = {}
        for r in rows:
            parent = r["parent_span_id"]
            if r["trace_id"] not in out and (parent is None or parent not in known[r["trace_id"]]):
                out[r["trace_id"]] = r["name"]
        return out

    def close(self) -> None:  # connections are per-call; kept for interface symmetry
        return None


class StoreSpanExporter(BaseSpanExporter):
    """Exporter that persists spans to a ``SpanStore`` without blocking the caller."""

    _STOP: Any = object()

    def __init__(
        self,
        store: SpanStore | str | os.PathLike[str] = DEFAULT_STORE_PATH,
        *,
        max_queue: int = 10_000,
        batch_size: int = 100,
    ) -> None:
        self.store = store if isinstance(store, SpanStore) else SpanStore(store)
        self.dropped = 0  # spans discarded because the queue was full
        self.write_errors = 0
        self._batch_size = batch_size
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=max_queue)
        self._closed = False
        self._thread = threading.Thread(target=self._run, name="agentforge-span-writer", daemon=True)
        self._thread.start()
        atexit.register(self.shutdown)

    # ---- BaseSpanExporter ---------------------------------------------------------------------

    def export(self, span: Span) -> None:
        if self._closed:
            return
        try:
            self._queue.put_nowait(span_to_row(span))
        except queue.Full:
            self.dropped += 1

    def flush(self) -> None:
        """Block (up to 5 s) until everything queued so far is written."""
        self.drain()

    def drain(self, timeout: float = 5.0) -> bool:
        """Like ``flush`` but with a timeout and a result: False if ``timeout`` ran out first."""
        deadline = time.monotonic() + timeout
        while self._queue.unfinished_tasks:
            if time.monotonic() >= deadline or not self._thread.is_alive():
                return not self._queue.unfinished_tasks
            time.sleep(0.005)
        return True

    def shutdown(self) -> None:
        if self._closed:
            return
        self.drain()
        self._closed = True
        try:
            self._queue.put(self._STOP, timeout=1.0)
        except queue.Full:  # pragma: no cover - the writer is gone or wedged
            pass
        self._thread.join(timeout=2.0)
        self.store.close()

    # ---- writer thread ------------------------------------------------------------------------

    def _run(self) -> None:
        stop = False
        while not stop:
            item = self._queue.get()
            batch: list[Any] = []
            taken = 1
            if item is self._STOP:
                stop = True
            else:
                batch.append(item)
            while not stop and len(batch) < self._batch_size:
                try:
                    nxt = self._queue.get_nowait()
                except queue.Empty:
                    break
                taken += 1
                if nxt is self._STOP:
                    stop = True
                else:
                    batch.append(nxt)
            try:
                self.store.add_rows(batch)
            except Exception:
                self.write_errors += len(batch)
                log.warning("span store write failed (%d spans lost)", len(batch), exc_info=True)
            finally:
                for _ in range(taken):
                    self._queue.task_done()


def install_span_store(
    path: str | os.PathLike[str] = DEFAULT_STORE_PATH,
    *,
    tracer: Any = None,
    **exporter_kwargs: Any,
) -> StoreSpanExporter:
    """Attach a ``StoreSpanExporter`` writing to ``path`` to the (global) tracer.

    Idempotent: calling it again for the same path returns the exporter already installed.
    """
    from agentforge.tracing.tracer import get_tracer

    tr = tracer if tracer is not None else get_tracer()
    resolved = str(Path(path).expanduser().resolve())
    for existing in tr.exporters:
        if isinstance(existing, StoreSpanExporter) and str(Path(existing.store.path).resolve()) == resolved:
            return existing
    exporter = StoreSpanExporter(path, **exporter_kwargs)
    tr.add_exporter(exporter)
    return exporter
