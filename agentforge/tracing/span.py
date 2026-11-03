"""Span model representing an individual execution segment within a distributed trace."""
from __future__ import annotations

import secrets
import time
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from agentforge.audit import DEFAULT_REDACT_KEYS, redact


class SpanKind(StrEnum):
    """Types of spans aligned with OpenTelemetry conventions and agent tasks."""
    INTERNAL = "internal"
    SERVER = "server"
    CLIENT = "client"
    PRODUCER = "producer"
    CONSUMER = "consumer"
    # Agent-specific domain kinds
    AGENT = "agent"
    LLM = "llm"
    TOOL = "tool"
    WORKFLOW = "workflow"
    HITL = "hitl"


class SpanStatus(StrEnum):
    """Outcome status of a span."""
    UNSET = "unset"
    OK = "ok"
    ERROR = "error"


class SpanEvent(BaseModel):
    """A timestamped event or annotation recorded within the lifetime of a span."""
    name: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    attributes: dict[str, Any] = Field(default_factory=dict)


def generate_trace_id() -> str:
    """Generate a standard 32-character hex trace ID (128-bit)."""
    return secrets.token_hex(16)


def generate_span_id() -> str:
    """Generate a standard 16-character hex span ID (64-bit)."""
    return secrets.token_hex(8)


class Span:
    """An individual operation span within a distributed trace tree."""

    def __init__(
        self,
        name: str,
        *,
        trace_id: str | None = None,
        span_id: str | None = None,
        parent_span_id: str | None = None,
        kind: SpanKind = SpanKind.INTERNAL,
        attributes: dict[str, Any] | None = None,
        redact_keys: bool = True,
    ) -> None:
        self.name = name
        self.trace_id = trace_id or generate_trace_id()
        self.span_id = span_id or generate_span_id()
        self.parent_span_id = parent_span_id
        self.kind = kind
        self.start_time = datetime.now(UTC)
        self._start_perf = time.perf_counter()
        self.end_time: datetime | None = None
        self._end_perf: float | None = None
        self.status = SpanStatus.UNSET
        self.status_message: str | None = None
        self.redact_keys = redact_keys

        initial_attrs = attributes or {}
        self.attributes: dict[str, Any] = redact(initial_attrs) if redact_keys else dict(initial_attrs)
        self.events: list[SpanEvent] = []
        self._on_end_callbacks: list[Any] = []

    @property
    def duration_sec(self) -> float | None:
        """Elapsed duration in seconds, or None if the span is still active."""
        if self._end_perf is None:
            return None
        return max(0.0, self._end_perf - self._start_perf)

    @property
    def duration_ms(self) -> float | None:
        """Elapsed duration in milliseconds, or None if the span is still active."""
        if self.duration_sec is None:
            return None
        return self.duration_sec * 1000.0

    @property
    def is_recording(self) -> bool:
        """True if the span has not ended."""
        return self.end_time is None

    def set_attribute(self, key: str, value: Any) -> Span:
        """Set an attribute on the span, automatically redacting sensitive values."""
        if not self.is_recording:
            return self
        if self.redact_keys:
            self.attributes[key] = redact({key: value}).get(key)
        else:
            self.attributes[key] = value
        return self

    def set_attributes(self, attributes: dict[str, Any]) -> Span:
        """Batch set multiple attributes on the span."""
        if not self.is_recording:
            return self
        to_merge = redact(attributes) if self.redact_keys else attributes
        self.attributes.update(to_merge)
        return self

    def add_event(self, name: str, attributes: dict[str, Any] | None = None) -> Span:
        """Record an in-span event (e.g. prompt token receipt, checkpoint pause)."""
        if not self.is_recording:
            return self
        ev_attrs = redact(attributes or {}) if self.redact_keys else (attributes or {})
        self.events.append(SpanEvent(name=name, attributes=ev_attrs))
        return self

    def record_exception(self, exc: BaseException, escaped: bool = True) -> Span:
        """Record an exception event and mark status as ERROR."""
        self.status = SpanStatus.ERROR
        self.status_message = f"{str(exc)}"
        self.add_event(
            "exception",
            {
                "exception.type": type(exc).__name__,
                "exception.message": str(exc),
                "exception.escaped": escaped,
            },
        )
        return self

    def end(self, status: SpanStatus | None = None, status_message: str | None = None) -> None:
        """Finalize the span and notify trace exporters."""
        if self.end_time is not None:
            return  # Already ended

        self._end_perf = time.perf_counter()
        self.end_time = datetime.now(UTC)

        if status is not None:
            self.status = status
        elif self.status == SpanStatus.UNSET:
            self.status = SpanStatus.OK

        if status_message is not None:
            self.status_message = status_message

        # Notify exporters
        for cb in self._on_end_callbacks:
            try:
                cb(self)
            except Exception:
                pass

    def to_traceparent(self) -> str:
        """Format as W3C Trace Context traceparent header (version 00)."""
        flags = "01" if self.status != SpanStatus.ERROR else "00"
        return f"00-{self.trace_id}-{self.span_id}-{flags}"

    @classmethod
    def from_traceparent(cls, traceparent: str | None) -> tuple[str | None, str | None, bool]:
        """Parse a W3C traceparent header into (trace_id, parent_span_id, is_sampled)."""
        if not traceparent:
            return None, None, False
        parts = traceparent.strip().split("-")
        if len(parts) != 4 or parts[0] != "00" or len(parts[1]) != 32 or len(parts[2]) != 16:
            return None, None, False
        trace_id = parts[1]
        parent_span_id = parts[2]
        flags = parts[3]
        is_sampled = flags.endswith("1")
        return trace_id, parent_span_id, is_sampled

    def to_dict(self) -> dict[str, Any]:
        """Serialize span into an OpenTelemetry-compatible JSON dictionary."""
        return {
            "name": self.name,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "kind": self.kind.value,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "duration_ms": round(self.duration_ms, 2) if self.duration_ms is not None else None,
            "status": self.status.value,
            "status_message": self.status_message,
            "attributes": self.attributes,
            "events": [
                {
                    "name": e.name,
                    "timestamp": e.timestamp.isoformat(),
                    "attributes": e.attributes,
                }
                for e in self.events
            ],
        }

    def __repr__(self) -> str:
        return (
            f"<Span '{self.name}' trace_id={self.trace_id[:8]} span_id={self.span_id[:8]} "
            f"kind={self.kind.value} status={self.status.value} duration={self.duration_ms:.1f}ms>"
        )
