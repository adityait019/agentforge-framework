"""Execution trace recorder capturing events, tool calls, latencies, and token usage."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

from agentforge.evals.schemas.trace import ExecutionTrace, RecordedEvent, RecordedToolCall
from agentforge.events import Event, EventKind
from agentforge.tracing.pricing import DEFAULT_ESTIMATE_PER_M


class TraceRecorder:
    """Records real-time execution events and metrics from a Runner turn."""

    def __init__(self, case_id: str, session_id: str | None = None) -> None:
        self.case_id = case_id
        self.session_id = session_id or f"trace_{uuid.uuid4().hex[:10]}"
        self.trace_id = f"trc_{uuid.uuid4().hex[:12]}"
        self.started_at = datetime.now(UTC)
        self._start_perf = time.perf_counter()
        self.events: list[RecordedEvent] = []
        self.tool_calls: list[RecordedToolCall] = []
        self.final_output: str = ""
        self.error: str | None = None
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        self.tracer_trace_id: str | None = None  # the agentforge.tracing trace id of this run

    def record_event(self, event: Event) -> None:
        """Capture a streamed framework Event."""
        rec = RecordedEvent(
            kind=event.kind.value if hasattr(event.kind, "value") else str(event.kind),
            author=event.author,
            text=event.text,
            data=dict(event.data) if event.data else {},
            is_final=getattr(event, "is_final", False),
        )
        self.events.append(rec)

        usage = getattr(event, "usage", None)
        if usage is not None:  # every model call reports its tokens on the event it produced
            self.prompt_tokens += usage.prompt_tokens
            self.completion_tokens += usage.completion_tokens
            self.total_tokens += usage.total_tokens

        if event.kind == EventKind.TOOL_CALL:
            if event.message and event.message.tool_calls:
                for tc in event.message.tool_calls:
                    self.tool_calls.append(RecordedToolCall(tool=tc.name, arguments=tc.arguments or {}))
            else:
                tool_name = (event.data or {}).get("tool") or ""
                args = (event.data or {}).get("arguments") or {}
                self.tool_calls.append(RecordedToolCall(tool=tool_name, arguments=args))

        elif event.kind == EventKind.TOOL_RESULT:
            tool_name = (
                (event.message.name if event.message else None) or (event.data or {}).get("tool") or ""
            )
            res_content = (event.message.content if event.message else None) or (event.data or {}).get(
                "result"
            )
            # Match back to last tool call
            for recorded_tc in reversed(self.tool_calls):
                if (not tool_name or recorded_tc.tool == tool_name) and recorded_tc.result is None:
                    recorded_tc.result = res_content
                    recorded_tc.error = (event.data or {}).get("error")
                    break

        elif event.kind == EventKind.ERROR:
            self.error = event.error or "Error event recorded"

        if event.text:
            self.final_output = event.text

    def build_trace(self, fallback_output: str = "", error: str | None = None) -> ExecutionTrace:
        """Build and finalize the ExecutionTrace object."""
        duration = time.perf_counter() - self._start_perf
        completed_at = datetime.now(UTC)
        output = self.final_output or fallback_output

        # Rough, model-agnostic estimate (placeholder rates; real per-model prices live on spans).
        in_rate, out_rate = DEFAULT_ESTIMATE_PER_M
        cost = (self.prompt_tokens * in_rate + self.completion_tokens * out_rate) / 1_000_000

        return ExecutionTrace(
            trace_id=self.trace_id,
            case_id=self.case_id,
            session_id=self.session_id,
            started_at=self.started_at,
            completed_at=completed_at,
            latency_sec=round(duration, 4),
            final_output=output,
            events=self.events,
            tool_calls=self.tool_calls,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            total_tokens=self.total_tokens or (self.prompt_tokens + self.completion_tokens),
            estimated_cost_usd=round(cost, 6),
            error=self.error or error,
            metadata={"tracer_trace_id": self.tracer_trace_id} if self.tracer_trace_id else {},
        )
