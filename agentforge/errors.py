"""Exception hierarchy. Everything raised on purpose derives from agentforgeError."""

from collections.abc import Sequence
from typing import Any


class agentforgeError(Exception):
    """Base class for all framework errors."""


class ConfigurationError(agentforgeError):
    """Invalid or missing configuration (bad agent name, missing env var, ...)."""


class ToolDefinitionError(agentforgeError):
    """A tool could not be built from the given function."""


class LlmError(agentforgeError):
    """The model backend failed or returned something unusable."""


class SessionError(agentforgeError):
    """Session store problem (duplicate id, unknown session, ...)."""


class AgentRunError(agentforgeError):
    """Raised by `run()` when a run ends in an error event."""

    def __init__(self, message: str, events: Sequence[Any] = ()) -> None:
        super().__init__(message)
        self.events = list(events)


class UnknownTaskError(agentforgeError):
    """No task with that name is registered on the agent."""


class TaskTimeoutError(TimeoutError):
    """A task attempt exceeded its timeout."""


class PendingRequestsError(agentforgeError):
    """The session is waiting for a human; resume it (or answer the requests) first."""


class UnknownRequestError(agentforgeError):
    """No pending human request with that id."""


class SkillError(agentforgeError):
    """A skill is malformed, unknown, or a requested file is not allowed."""


class SessionConflictError(SessionError):
    """Another run wrote to this session first. Reload the session and try again."""


class EmbeddingError(agentforgeError):
    """An embedding model failed, or returned something unusable."""


class SubAgentError(agentforgeError):
    """A sub-agent invoked by a workflow agent produced a fatal error event."""
