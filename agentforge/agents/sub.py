"""AgentTool: wraps a BaseAgent as a callable tool for use inside another Agent.

The calling agent sees the sub-agent as a plain tool:
    reviewer = as_tool(code_reviewer, description="Review the given code for bugs.")
    orchestrator = Agent(model=..., name="orchestrator", tools=[reviewer, ...])

Each invocation runs the sub-agent in its own namespaced session so the parent's
conversation history is never mixed with the child's. Events from the child are
summarised in the parent's stream as SUB_AGENT_CALL / SUB_AGENT_RESULT events, so
the audit trail stays complete in both sessions.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, override

if TYPE_CHECKING:
    from agentforge.agents.base import BaseAgent

from agentforge._ids import new_id
from agentforge.agents.context import InvocationContext
from agentforge.errors import SubAgentError
from agentforge.events import Event, EventKind
from agentforge.models.base import Message, ToolSpec
from agentforge.sessions.base import BaseSessionService
from agentforge.sessions.in_memory import InMemorySessionService
from agentforge.tools.base import BaseTool, ToolContext

log = logging.getLogger("agentforge")


# ---- session helpers --------------------------------------------------------------------------


def _child_app(parent_app: str, child_name: str) -> str:
    """App namespace that keeps the child's sessions distinct from the parent's."""
    return f"{parent_app}:{child_name}"


def _child_session_id(parent_session_id: str, child_name: str, call_seq: str) -> str:
    return f"{parent_session_id}:child:{child_name}:{call_seq}"


# ---- AgentTool -------------------------------------------------------------------------------


class AgentTool(BaseTool):
    """Wraps a ``BaseAgent`` as a ``BaseTool`` the parent LLM can call.

    The sub-agent runs in its own isolated child session.  The parent only sees the
    final text reply; all intermediate events are stored in the child session for
    audit but do not clutter the parent's conversation.

    Args:
        agent: The sub-agent to invoke.
        name: Tool name shown to the model (defaults to ``agent.name``).
        description: Tool description shown to the model.  Required.
        input_param: Name of the single string argument the model passes to the tool.
        session_service: Where to store child sessions.  Defaults to sharing the
            parent's session service passed at call-time via ``ToolContext``; set
            an explicit one to use a different store.
        shared_state: If True, the child session starts with a copy of the parent's
            ``state`` dict.  The parent's state is **not** updated from the child;
            opt in explicitly if you need two-way state sharing.
        requires_human_approval: Propagated to HITL; gate the sub-agent call itself.
    """

    def __init__(
        self,
        agent: BaseAgent,
        *,
        name: str | None = None,
        description: str | None = None,
        input_param: str = "input",
        session_service: BaseSessionService | None = None,
        shared_state: bool = False,
        requires_human_approval: bool = False,
    ) -> None:
        from agentforge.agents.base import BaseAgent  # avoid circular import at module level

        if not isinstance(agent, BaseAgent):
            raise TypeError(f"AgentTool expects a BaseAgent, got {type(agent).__name__!r}.")
        if not description and not agent.description:
            raise ValueError(
                f"AgentTool wrapping {agent.name!r} needs a description: "
                "pass description= or give the agent a description."
            )
        self.agent: BaseAgent = agent
        self.name: str = name or agent.name
        self.description: str = description or agent.description
        self.input_param = input_param
        self._svc = session_service
        self.shared_state = shared_state
        self.requires_human_approval = requires_human_approval

    @override
    def spec(self) -> ToolSpec:
        schema: dict[str, Any] = {
            "type": "object",
            "properties": {
                self.input_param: {"type": "string", "description": "The request to send."},
            },
            "required": [self.input_param],
        }
        desc = self.description
        if self.requires_human_approval:
            desc += " Requires human approval before it runs."
        return ToolSpec(name=self.name, description=desc, parameters=schema)

    @override
    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> str:
        message = str(arguments.get(self.input_param, ""))
        if not message:
            raise ValueError(f"AgentTool {self.name!r}: argument {self.input_param!r} is empty.")

        svc = self._svc or _extract_session_service(ctx)
        call_seq = new_id("cseq_")
        child_app = _child_app(ctx.app_name, self.agent.name)
        child_session_id = _child_session_id(ctx.session_id, self.agent.name, call_seq)
        initial_state = dict(ctx.state) if self.shared_state else {}

        # Emit SUB_AGENT_CALL into the parent stream (audit trail).
        ctx.emit(
            Event(
                author=ctx.agent_name,
                kind=EventKind.SUB_AGENT_CALL,
                data={"sub_agent": self.agent.name, "input": message, "child_session_id": child_session_id},
            )
        )

        # Run the sub-agent in its own session.
        try:
            child_session = await svc.create_session(
                app_name=child_app,
                user_id=ctx.user_id,
                session_id=child_session_id,
                state=initial_state,
            )
            child_ctx = InvocationContext(
                app_name=child_app,
                user_id=ctx.user_id,
                session=child_session,
                session_service=svc,
            )
            # Plant the user message as the first event in the child session.
            user_evt = Event(author="user", kind=EventKind.MESSAGE, message=Message.user(message))
            await svc.append_event(child_session, user_evt)

            events: list[Event] = []
            async for event in self.agent.run_async(child_ctx):
                await svc.append_event(child_session, event)
                events.append(event)

            final = events[-1] if events else None
            if final is None or final.kind is EventKind.ERROR:
                error_text = (final.error or "sub-agent produced no output") if final else "no events"
                ctx.emit(
                    Event(
                        author=ctx.agent_name,
                        kind=EventKind.SUB_AGENT_RESULT,
                        data={
                            "sub_agent": self.agent.name,
                            "child_session_id": child_session_id,
                            "event_count": len(events),
                            "status": "error",
                        },
                    )
                )
                raise SubAgentError(f"Sub-agent {self.agent.name!r} failed: {error_text}")

            output = final.text or ""
            ctx.emit(
                Event(
                    author=ctx.agent_name,
                    kind=EventKind.SUB_AGENT_RESULT,
                    data={
                        "sub_agent": self.agent.name,
                        "child_session_id": child_session_id,
                        "event_count": len(events),
                        "status": "ok",
                    },
                )
            )
            return output

        except SubAgentError:
            raise
        except Exception as exc:
            log.exception("AgentTool %r: unexpected error", self.name)
            ctx.emit(
                Event(
                    author=ctx.agent_name,
                    kind=EventKind.SUB_AGENT_RESULT,
                    data={
                        "sub_agent": self.agent.name,
                        "child_session_id": child_session_id,
                        "status": "error",
                    },
                )
            )
            raise SubAgentError(f"Sub-agent {self.agent.name!r} raised {type(exc).__name__}: {exc}") from exc


def _extract_session_service(ctx: ToolContext) -> BaseSessionService:
    """Pull the session service the parent's Runner set on the ToolContext, or fall back to a
    fresh in-memory one (so offline tests don't need extra configuration)."""
    svc = getattr(ctx, "_session_service", None)
    if svc is not None and isinstance(svc, BaseSessionService):
        return svc
    return InMemorySessionService()


# ---- as_tool helper --------------------------------------------------------------------------


def as_tool(
    agent: BaseAgent,
    *,
    name: str | None = None,
    description: str | None = None,
    input_param: str = "input",
    session_service: BaseSessionService | None = None,
    shared_state: bool = False,
    requires_human_approval: bool = False,
) -> AgentTool:
    """Wrap ``agent`` as an ``AgentTool`` in one line.

    Example::

        from agentforge.agents.sub import as_tool
        reviewer = as_tool(code_reviewer_agent, description="Review code for bugs.")
        orchestrator = Agent(model=..., name="orch", tools=[reviewer])
    """
    return AgentTool(
        agent,
        name=name,
        description=description,
        input_param=input_param,
        session_service=session_service,
        shared_state=shared_state,
        requires_human_approval=requires_human_approval,
    )


# Avoid circular import: BaseAgent is imported lazily inside AgentTool.__init__.
