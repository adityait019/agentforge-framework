"""Data exchanged between an agent and its humans."""

import json
import secrets
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


def _new_request_id() -> str:
    return secrets.token_urlsafe(16)


class ApprovalRequest(BaseModel):
    """Sent to a human before a tool runs."""

    id: str = Field(default_factory=_new_request_id)
    tool: str
    description: str
    arguments: dict[str, Any]
    reason: str = "the tool requires human approval"
    agent: str
    user_id: str
    session_id: str
    tool_call_id: str
    estimated_duration_sec: int | None = None
    requested_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def task(self) -> str:
        """Old name of `tool` (approvals used to cover only tasks). Kept for existing handlers."""
        return self.tool


class ApprovalDecision(BaseModel):
    approved: bool
    reason: str | None = None
    decided_by: str | None = None
    edited_arguments: dict[str, Any] | None = Field(
        default=None,
        description="Approve with changes: the tool runs with these arguments instead "
        "(re-validated). Ignored when approved is False.",
    )


class InputRequest(BaseModel):
    """The model asked the human a question (the `ask_human` tool)."""

    id: str = Field(default_factory=_new_request_id)
    question: str
    options: list[str] | None = None
    agent: str
    user_id: str
    session_id: str
    tool_call_id: str
    requested_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InputResponse(BaseModel):
    answer: str = ""
    declined: bool = False  # the human chose not to answer, or none was available
    reason: str | None = None
    answered_by: str | None = None


class Deferred:
    """Returned by a handler to say "I will answer later": the run pauses (see `DEFER`)."""

    def __repr__(self) -> str:
        return "DEFER"


DEFER = Deferred()


class PendingRequest(BaseModel):
    """A question waiting for a human, as returned by a paused run. `id` is what you answer."""

    id: str
    kind: Literal["approval", "input"]
    tool_call_id: str
    tool: str
    summary: str
    data: dict[str, Any]  # the full ApprovalRequest / InputRequest as JSON

    @classmethod
    def from_approval(cls, req: ApprovalRequest) -> "PendingRequest":
        args = json.dumps(req.arguments, default=str)
        if len(args) > 120:
            args = args[:117] + "..."
        return cls(
            id=req.id,
            kind="approval",
            tool_call_id=req.tool_call_id,
            tool=req.tool,
            summary=f"Approve {req.tool}({args})? Reason: {req.reason}",
            data=req.model_dump(mode="json"),
        )

    @classmethod
    def from_input(cls, req: InputRequest) -> "PendingRequest":
        return cls(
            id=req.id,
            kind="input",
            tool_call_id=req.tool_call_id,
            tool="ask_human",
            summary=req.question,
            data=req.model_dump(mode="json"),
        )
