"""Exception hierarchy. Everything raised on purpose derives from SelAgentError."""
from collections.abc import Sequence
from typing import Any


class SelAgentError(Exception):
    """Base class for all framework errors."""


class ConfigurationError(SelAgentError):
    """Invalid or missing configuration (bad agent name, missing env var, ...)."""


class ToolDefinitionError(SelAgentError):
    """A tool could not be built from the given function."""


class LlmError(SelAgentError):
    """The model backend failed or returned something unusable."""


class SessionError(SelAgentError):
    """Session store problem (duplicate id, unknown session, ...)."""


class AgentRunError(SelAgentError):
    """Raised by `run()` when a run ends in an error event."""

    def __init__(self, message: str, events: Sequence[Any] = ()) -> None:
        super().__init__(message)
        self.events = list(events)


class UnknownTaskError(SelAgentError):
    """No task with that name is registered on the agent."""


class TaskTimeoutError(TimeoutError):
    """A task attempt exceeded its timeout."""


class PendingRequestsError(SelAgentError):
    """The session is waiting for a human; resume it (or answer the requests) first."""


class UnknownRequestError(SelAgentError):
    """No pending human request with that id."""


class SkillError(SelAgentError):
    """A skill is malformed, unknown, or a requested file is not allowed."""


class SessionConflictError(SessionError):
    """Another run wrote to this session first. Reload the session and try again."""


class EmbeddingError(SelAgentError):
    """An embedding model failed, or returned something unusable."""


class SubAgentError(SelAgentError):
    """A sub-agent invoked by a workflow agent produced a fatal error event."""
