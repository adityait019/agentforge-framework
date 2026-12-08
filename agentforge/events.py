"""Events: everything an agent emits during a run, and what a session stores."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from agentforge._ids import new_id
from agentforge.models.base import Message, Usage


class EventKind(StrEnum):
    MESSAGE = "message"  # user text or assistant text
    TOOL_CALL = "tool_call"  # assistant turn that requests tools
    TOOL_RESULT = "tool_result"  # one tool's output (or error text) going back to the model
    APPROVAL_REQUEST = "approval_request"  # a task is waiting for a human decision
    APPROVAL_DECISION = "approval_decision"  # the human (or policy) answered
    INPUT_REQUEST = "input_request"  # the model asked the human a question
    INPUT_RESPONSE = "input_response"  # the human answered (or declined)
    SKILL_LOADED = "skill_loaded"  # the agent read a skill's instructions (audit trail)
    SKILL_FILE_READ = "skill_file_read"  # the agent read a file that belongs to a skill
    MEMORY_SAVED = "memory_saved"  # the agent stored something about the user (audit trail)
    MEMORY_RECALLED = "memory_recalled"  # memories were looked up and shown to the model
    INTERRUPT = "interrupt"  # the run paused: humans must answer before it can continue
    ERROR = "error"  # the run failed; not part of the model-visible history
    SUB_AGENT_CALL = "sub_agent_call"  # parent dispatched to a sub-agent (name, input)
    SUB_AGENT_RESULT = "sub_agent_result"  # sub-agent returned (name, output, event count)
    THINKING = "thinking"  # reasoning/chain-of-thought tokens


def _active_trace_id() -> str | None:
    try:
        from agentforge.tracing.tracer import current_trace_id

        return current_trace_id()
    except Exception:
        return None


def _active_span_id() -> str | None:
    try:
        from agentforge.tracing.tracer import current_span_id

        return current_span_id()
    except Exception:
        return None


class Event(BaseModel):
    id: str = Field(default_factory=lambda: new_id("evt_"))
    author: str  # "user" or an agent name
    kind: EventKind
    message: Message | None = None  # set for everything the model should see on later turns
    is_final: bool = False  # last event of a run
    error: str | None = None
    data: dict[str, Any] | None = None  # structured details (approval info, task attempts, job id)
    usage: Usage | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    trace_id: str | None = Field(default_factory=_active_trace_id)
    span_id: str | None = Field(default_factory=_active_span_id)

    @property
    def text(self) -> str:
        if self.kind == EventKind.THINKING and self.data and "thinking_content" in self.data:
            return str(self.data["thinking_content"])
        return (self.message.content or "") if self.message else ""
