"""Context-propagating distributed tracer for the agentforge framework."""

from __future__ import annotations

import contextvars
from typing import Any

from agentforge.logging import set_log_context
from agentforge.tracing.exporters import BaseSpanExporter, ConsoleSpanExporter
from agentforge.tracing.span import Span, SpanKind, SpanStatus

# Active span context variable across async tasks & coroutines
_active_span_var: contextvars.ContextVar[Span | None] = contextvars.ContextVar(
    "agentforge_active_span", default=None
)


class _SpanContextManager:
    """Supports both `with tracer.span(...):` and `async with tracer.span(...):`."""

    def __init__(self, tracer: Tracer, span: Span, *, end_on_exit: bool = True) -> None:
        self.tracer = tracer
        self.span = span
        self._end_on_exit = end_on_exit
        self._token: contextvars.Token[Span | None] | None = None

    def __enter__(self) -> Span:
        self._token = _active_span_var.set(self.span)
        # Update logging context with active trace/span IDs
        set_log_context(trace_id=self.span.trace_id, span_id=self.span.span_id)
        return self.span

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self._end_on_exit:
            if exc_val is not None:
                self.span.record_exception(exc_val)
                self.span.end(status=SpanStatus.ERROR)
            else:
                self.span.end(status=SpanStatus.OK)

        if self._token is not None:
            _active_span_var.reset(self._token)
            # Revert logging context to parent span if any
            parent = _active_span_var.get()
            if parent:
                set_log_context(trace_id=parent.trace_id, span_id=parent.span_id)

    async def __aenter__(self) -> Span:
        return self.__enter__()

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.__exit__(exc_type, exc_val, exc_tb)


class Tracer:
    """Manages spans, context propagation, and exporter pipelines."""

    def __init__(
        self,
        service_name: str = "agentforge",
        exporters: list[BaseSpanExporter] | None = None,
    ) -> None:
        self.service_name = service_name
        self.exporters: list[BaseSpanExporter] = (
            list(exporters) if exporters is not None else [ConsoleSpanExporter()]
        )

    def add_exporter(self, exporter: BaseSpanExporter) -> None:
        """Register a new span exporter."""
        self.exporters.append(exporter)

    def remove_exporter(self, exporter: BaseSpanExporter) -> None:
        """Remove a registered exporter."""
        if exporter in self.exporters:
            self.exporters.remove(exporter)

    def clear_exporters(self) -> None:
        """Clear all exporters (useful in tests)."""
        self.exporters.clear()

    def start_span(
        self,
        name: str,
        *,
        kind: SpanKind = SpanKind.INTERNAL,
        parent: Span | str | None = None,
        parent_span_id: str | None = None,
        trace_id: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Span:
        """Create and start a new Span, auto-resolving parent context if not explicitly provided."""
        resolved_parent_span_id: str | None = parent_span_id
        resolved_trace_id: str | None = trace_id

        if isinstance(parent, Span):
            resolved_parent_span_id = parent.span_id
            resolved_trace_id = parent.trace_id
        elif isinstance(parent, str):
            resolved_parent_span_id = parent
        elif resolved_parent_span_id is None:
            active = _active_span_var.get()
            if active is not None:
                resolved_parent_span_id = active.span_id
                resolved_trace_id = active.trace_id

        attrs = {"service.name": self.service_name}
        if attributes:
            attrs.update(attributes)

        span = Span(
            name=name,
            trace_id=resolved_trace_id,
            parent_span_id=resolved_parent_span_id,
            kind=kind,
            attributes=attrs,
        )

        # Wire span completion to our exporters
        span._on_end_callbacks.append(self._on_span_end)
        return span

    def span(
        self,
        name: str,
        *,
        kind: SpanKind = SpanKind.INTERNAL,
        parent: Span | str | None = None,
        parent_span_id: str | None = None,
        trace_id: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> _SpanContextManager:
        """Create a sync & async context manager for an instrumented code block."""
        s = self.start_span(
            name=name,
            kind=kind,
            parent=parent,
            parent_span_id=parent_span_id,
            trace_id=trace_id,
            attributes=attributes,
        )
        return _SpanContextManager(self, s)

    def use_span(self, span: Span, *, end_on_exit: bool = False) -> _SpanContextManager:
        """Activate an already-started ``Span`` in the current context without ending it by default."""
        return _SpanContextManager(self, span, end_on_exit=end_on_exit)

    def _on_span_end(self, span: Span) -> None:
        """Internal callback invoked when a span finishes."""
        for exporter in self.exporters:
            try:
                exporter.export(span)
            except Exception:
                pass


# Global singleton tracer
_global_tracer = Tracer()


def get_tracer(service_name: str | None = None) -> Tracer:
    """Retrieve the global or customized Tracer."""
    if service_name and service_name != _global_tracer.service_name:
        return Tracer(service_name=service_name)
    return _global_tracer


def current_span() -> Span | None:
    """Retrieve the currently active Span in the execution context."""
    return _active_span_var.get()


def current_trace_id() -> str | None:
    """Retrieve the active trace ID, if any."""
    span = current_span()
    return span.trace_id if span else None


def current_span_id() -> str | None:
    """Retrieve the active span ID, if any."""
    span = current_span()
    return span.span_id if span else None


def trace(
    name: str,
    *,
    kind: SpanKind = SpanKind.INTERNAL,
    parent: Span | str | None = None,
    trace_id: str | None = None,
    attributes: dict[str, Any] | None = None,
) -> _SpanContextManager:
    """Global convenience helper: `with trace('my_operation'):` or `async with trace(...):`."""
    return _global_tracer.span(
        name=name,
        kind=kind,
        parent=parent,
        trace_id=trace_id,
        attributes=attributes,
    )
