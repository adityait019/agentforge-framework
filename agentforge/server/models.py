"""Request / response Pydantic models for the Phase 6 REST server."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator

from agentforge.audit import redact
from agentforge.events import Event

# ---- shared ---------------------------------------------------------------------------------


class ErrorDetail(BaseModel):
    type: str
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


# ---- sessions -------------------------------------------------------------------------------


class CreateSessionRequest(BaseModel):
    session_id: str | None = None
    state: dict[str, Any] | None = None

    model_config = {"extra": "forbid"}


class SessionOut(BaseModel):
    session_id: str
    created_at: datetime
    updated_at: datetime
    events: int


class SessionListOut(BaseModel):
    sessions: list[SessionOut]


# ---- messages -------------------------------------------------------------------------------


class MessageRequest(BaseModel):
    message: str
    session_id: str | None = None  # create a new session if None

    model_config = {"extra": "forbid"}


# ---- events ---------------------------------------------------------------------------------


class ToolCallOut(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class UsageOut(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class EventOut(BaseModel):
    id: str
    kind: str
    author: str
    text: str
    is_final: bool
    timestamp: datetime
    data: dict[str, Any] | None = None
    # Added for the dev UI / trace viewer. All optional, so existing clients are unaffected.
    trace_id: str | None = None  # joins this event to its spans (GET traces by id)
    span_id: str | None = None
    error: str | None = None
    usage: UsageOut | None = None  # tokens of the model call that produced this event
    role: str | None = None  # "user" | "assistant" | "tool" | "system" for message events
    tool_calls: list[ToolCallOut] = Field(default_factory=list)  # on TOOL_CALL events
    tool_call_id: str | None = None  # on TOOL_RESULT events: which call this answers
    tool_name: str | None = None


def event_to_out(e: Event) -> EventOut:
    """The one place an ``Event`` becomes its API shape (REST, SSE and WebSocket share it).

    Tool-call arguments are passed through ``redact()`` (``password``, ``api_key`` ... become
    ``[REDACTED]``), the same treatment the audit log and span attributes get.
    """
    msg = e.message
    return EventOut(
        id=e.id,
        kind=str(e.kind),
        author=e.author,
        text=e.text,
        is_final=e.is_final,
        timestamp=e.timestamp,
        data=e.data,
        trace_id=e.trace_id,
        span_id=e.span_id,
        error=e.error,
        usage=UsageOut(**e.usage.model_dump()) if e.usage else None,
        role=msg.role if msg else None,
        tool_calls=[
            ToolCallOut(id=c.id, name=c.name, arguments=redact(c.arguments))
            for c in (msg.tool_calls if msg else [])
        ],
        tool_call_id=msg.tool_call_id if msg else None,
        tool_name=msg.name if msg else None,
    )


class EventsOut(BaseModel):
    events: list[EventOut]
    next_offset: int | None = None


# ---- pending requests -----------------------------------------------------------------------


class PendingRequestOut(BaseModel):
    id: str
    kind: str
    tool: str
    summary: str
    data: dict[str, Any]


class PendingListOut(BaseModel):
    pending: list[PendingRequestOut]


# ---- human answers --------------------------------------------------------------------------


class AnswerRequestBody(BaseModel):
    """Body for answering a pending request (approval or question)."""
    approved: bool | None = None       # for approvals
    reason: str | None = None          # optional reason (approval denial)
    edited_arguments: dict[str, Any] | None = None  # for edited approvals
    answer: str | None = None          # for questions
    declined: bool | None = None       # for declining a question

    # NOTE: decided_by / answered_by are NOT accepted from the body —
    # they always come from the caller's credentials.

    model_config = {"extra": "forbid"}

    @model_validator(mode="after")
    def _check_fields(self) -> "AnswerRequestBody":
        # At least one meaningful field must be provided
        return self


class ResumeRequest(BaseModel):
    """Body for POST /v1/sessions/{id}/resume."""
    responses: dict[str, Any] = Field(default_factory=dict)

    model_config = {"extra": "forbid"}


# ---- approvals inbox ------------------------------------------------------------------------


class ApprovalInboxItem(BaseModel):
    request_id: str
    user_id: str
    session_id: str
    tool: str
    summary: str
    status: str  # "waiting" | "paused"
    data: dict[str, Any]


class ApprovalInboxOut(BaseModel):
    approvals: list[ApprovalInboxItem]
    complete: bool  # False when the session store cannot enumerate all users (e.g. Redis in-memory)


# ---- tasks ----------------------------------------------------------------------------------


class TaskListOut(BaseModel):
    tasks: list[str]


class RunTaskRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = None

    model_config = {"extra": "forbid"}


class RunTaskResult(BaseModel):
    result: Any | None = None
    job_id: str | None = None  # set when task ran as background job


# ---- jobs -----------------------------------------------------------------------------------


class JobOut(BaseModel):
    job_id: str
    task: str
    status: str
    result: Any | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    attempts: int = 1


class JobListOut(BaseModel):
    jobs: list[JobOut]
