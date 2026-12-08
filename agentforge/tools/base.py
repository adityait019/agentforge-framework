"""Tool interface and the per-call context handed to tools."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from agentforge.events import Event
from agentforge.models.base import ToolSpec

if TYPE_CHECKING:
    from agentforge.sessions.base import BaseSessionService


def _no_emit(event: Event) -> None:
    return None


@dataclass
class ToolContext:
    """Optional first-class argument for tools: declare a parameter named `ctx` (or typed
    `ToolContext`) and the framework injects it. It is hidden from the model's schema.

    `state` is the session's mutable key-value state, shared across turns.
    `emit(event)` publishes an Event to the run's stream (and the session's stored history).
    It is safe to call from sync tools, which run in a worker thread.

    `_session_service` is a framework-internal field set by the Runner so that sub-agent
    tools (AgentTool) can create child sessions.  Do not use it in application code.
    """

    state: dict[str, Any]
    app_name: str = ""
    user_id: str = ""
    session_id: str = ""
    agent_name: str = ""
    tool_call_id: str = ""
    extras: dict[str, Any] = field(default_factory=dict)
    emit: Callable[[Event], None] = _no_emit
    _session_service: "BaseSessionService | None" = field(default=None, repr=False)


class BaseTool(ABC):
    name: str
    description: str
    requires_human_approval: bool = False

    def validate_arguments(self, arguments: dict[str, Any]) -> Any:
        """Check model-supplied arguments before anything irreversible happens (e.g. before a
        human is asked to approve). Raise pydantic.ValidationError if invalid. Default: accept."""
        return None

    @abstractmethod
    def spec(self) -> ToolSpec:
        """Name, description and JSON schema shown to the model."""

    @abstractmethod
    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> Any:
        """Execute the tool. Raise on failure; the agent reports the error to the model."""
