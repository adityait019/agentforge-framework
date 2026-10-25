"""Schemas capturing full runtime execution traces for evaluation and replay."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from pydantic import BaseModel, Field


class RecordedEvent(BaseModel):
    """Captured framework Event representation."""
    kind: str
    author: str
    text: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    is_final: bool = False
    timestamp: float = Field(default_factory=lambda: datetime.now(timezone.utc).timestamp())


class RecordedToolCall(BaseModel):
    """Captured tool execution details."""
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: str | None = None
    duration_ms: float = 0.0


class ExecutionTrace(BaseModel):
    """Complete captured timeline and telemetry for a single evaluation case run."""
    trace_id: str
    case_id: str
    session_id: str
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None
    latency_sec: float = 0.0
    final_output: str = ""
    events: list[RecordedEvent] = Field(default_factory=list)
    tool_calls: list[RecordedToolCall] = Field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    error: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
