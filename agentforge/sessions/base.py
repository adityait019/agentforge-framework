"""Session model and the storage interface. Phase 5 adds Redis/Postgres implementations."""
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from agentforge.events import Event
from agentforge.models.base import Message, ToolCall


class Session(BaseModel):
    id: str
    app_name: str
    user_id: str
    state: dict[str, Any] = Field(default_factory=dict)
    events: list[Event] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def history(self) -> list[Message]:
        """Model-visible conversation so far, in order."""
        return [e.message for e in self.events if e.message is not None]

    def unanswered_tool_calls(self) -> list[ToolCall]:
        """Tool calls of the model's last turn that have no result yet: the turn was paused for a
        human, or cut off (for example by a crash)."""
        return _unanswered(self.history())


def _unanswered(history: list[Message]) -> list[ToolCall]:
    last = next(
        (
            i
            for i in range(len(history) - 1, -1, -1)
            if history[i].role == "assistant" and history[i].tool_calls
        ),
        None,
    )
    if last is None:
        return []
    answered = {m.tool_call_id for m in history[last + 1 :] if m.role == "tool"}
    return [c for c in history[last].tool_calls if c.id not in answered]


class SessionSummary(BaseModel):
    session_id: str
    created_at: datetime
    updated_at: datetime
    events: int


class BaseSessionService(ABC):
    @abstractmethod
    async def create_session(
        self,
        *,
        app_name: str,
        user_id: str,
        session_id: str | None = None,
        state: dict[str, Any] | None = None,
    ) -> Session: ...

    @abstractmethod
    async def get_session(self, *, app_name: str, user_id: str, session_id: str) -> Session | None: ...

    @abstractmethod
    async def append_event(self, session: Session, event: Event) -> None:
        """Persist the event and the session's current `state`, then add the event to
        `session.events`. Persistent stores raise SessionConflictError (and change nothing) if
        another run appended to the session since it was loaded."""

    @abstractmethod
    async def delete_session(self, *, app_name: str, user_id: str, session_id: str) -> None: ...

    @abstractmethod
    async def list_sessions(
        self, *, app_name: str, user_id: str, limit: int = 50
    ) -> list[SessionSummary]:
        """The user's sessions, most recently updated first."""
