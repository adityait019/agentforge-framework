"""Pluggable span exporters for agentforge tracing."""

from __future__ import annotations

import io
import json
import logging
import sys
from abc import ABC, abstractmethod
from typing import Any

from agentforge.tracing.span import Span, SpanStatus

log = logging.getLogger("agentforge.tracing")


class BaseSpanExporter(ABC):
    """Abstract base class for span exporters."""

    @abstractmethod
    def export(self, span: Span) -> None:
        """Process and export a single finalized span."""

    def flush(self) -> None:  # noqa: B027
        """Flush any pending buffered spans."""

    def shutdown(self) -> None:  # noqa: B027
        """Cleanup resources on application termination."""


class InMemorySpanExporter(BaseSpanExporter):
    """Retains finished spans in memory. Ideal for testing, evals, and audit assertions."""

    def __init__(self, max_spans: int = 10000) -> None:
        self.spans: list[Span] = []
        self.max_spans = max_spans

    def export(self, span: Span) -> None:
        if len(self.spans) >= self.max_spans:
            self.spans.pop(0)
        self.spans.append(span)

    def get_spans(self) -> list[Span]:
        """Return a copy of all captured spans."""
        return list(self.spans)

    def get_finished_spans(self) -> list[Span]:
        """Alias for get_spans()."""
        return self.get_spans()

    def get_spans_by_name(self, name: str) -> list[Span]:
        """Filter spans by name."""
        return [s for s in self.spans if s.name == name]

    def clear(self) -> None:
        """Clear all stored spans."""
        self.spans.clear()


class ConsoleSpanExporter(BaseSpanExporter):
    """Outputs human-readable trace spans to a stream or the agentforge logger."""

    def __init__(self, stream: Any = None, logger: logging.Logger | None = None) -> None:
        self.stream = stream or sys.stderr
        self.logger = logger or log

    def export(self, span: Span) -> None:
        status_flag = "[OK]" if span.status == SpanStatus.OK else f"[{span.status.value.upper()}]"
        parent_str = f" parent={span.parent_span_id[:8]}" if span.parent_span_id else ""
        summary = (
            f"[TRACE] {status_flag} {span.name:<28} "
            f"({span.kind.value}) {span.duration_ms:>6.1f}ms "
            f"[trc:{span.trace_id[:8]} span:{span.span_id[:8]}{parent_str}]"
        )
        self.logger.debug(summary)


class JsonSpanExporter(BaseSpanExporter):
    """Writes JSON Lines representations of completed spans to a file or stream."""

    def __init__(self, filepath_or_stream: Any = None) -> None:
        self.file: Any
        if filepath_or_stream is None:
            self.file = io.StringIO()
            self._owns_file = False
        elif isinstance(filepath_or_stream, str):
            self.file = open(filepath_or_stream, "a", encoding="utf-8")
            self._owns_file = True
        else:
            self.file = filepath_or_stream
            self._owns_file = False

    def export(self, span: Span) -> None:
        line = json.dumps(span.to_dict(), ensure_ascii=False) + "\n"
        self.file.write(line)
        self.file.flush()

    def get_json_lines(self) -> list[str]:
        """Return lines written if using an in-memory buffer."""
        if hasattr(self.file, "getvalue"):
            val = self.file.getvalue()
            return [line for line in val.strip().split("\n") if line]
        return []

    def shutdown(self) -> None:
        if self._owns_file and self.file:
            self.file.close()


class OpenTelemetryBridge(BaseSpanExporter):
    """Seamlessly bridges agentforge Spans to an external OpenTelemetry TracerProvider if installed."""

    def __init__(self, otel_tracer: Any = None) -> None:
        self._otel_tracer = otel_tracer
        self._available = False

        if self._otel_tracer is None:
            try:
                from opentelemetry import trace

                self._otel_tracer = trace.get_tracer("agentforge")
                self._available = True
            except ImportError:
                self._available = False
        else:
            self._available = True

    def export(self, span: Span) -> None:
        if not self._available or not self._otel_tracer:
            return

        try:
            # Recreate span in OTel SDK
            otel_span = self._otel_tracer.start_span(
                name=span.name,
                start_time=int(span.start_time.timestamp() * 1e9),
            )
            for k, v in span.attributes.items():
                if isinstance(v, (str, bool, int, float)):
                    otel_span.set_attribute(k, v)
                elif isinstance(v, (list, tuple)):
                    otel_span.set_attribute(k, [str(item) for item in v])
                elif v is not None:
                    otel_span.set_attribute(k, json.dumps(v))

            for ev in span.events:
                otel_span.add_event(
                    name=ev.name,
                    attributes={k: str(v) for k, v in ev.attributes.items()},
                    timestamp=int(ev.timestamp.timestamp() * 1e9),
                )

            end_ns = int(span.end_time.timestamp() * 1e9) if span.end_time else None
            otel_span.end(end_time=end_ns)
        except Exception as exc:
            log.warning("Failed forwarding span to OpenTelemetry: %s", exc)
