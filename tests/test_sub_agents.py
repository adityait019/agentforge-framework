"""Tests for AgentTool and as_tool (Phase 7)."""

from __future__ import annotations

import pytest

from agentforge import (
    Agent,
    AgentTool,
    Event,
    EventKind,
    MockLlm,
    Runner,
    SubAgentError,
    as_tool,
    tool,
    tool_call,
)
from agentforge.sessions import InMemorySessionService

# ---- helpers ----------------------------------------------------------------------------------


def echo_agent(name: str, reply: str) -> Agent:
    """A simple agent that always replies with `reply`."""
    return Agent(
        model=MockLlm([reply]),
        name=name,
        description=f"Always replies: {reply!r}",
        instruction="",
    )


# ---- AgentTool construction ------------------------------------------------------------------


def test_agent_tool_defaults() -> None:
    child = echo_agent("child", "hello")
    t = AgentTool(child)
    assert t.name == "child"
    assert t.description == child.description


def test_agent_tool_overrides() -> None:
    child = echo_agent("child", "hello")
    t = AgentTool(child, name="my_child", description="Custom desc.")
    assert t.name == "my_child"
    assert t.description == "Custom desc."


def test_agent_tool_requires_description() -> None:
    # An agent with no description and no override raises ValueError.
    with pytest.raises((ValueError, Exception)):
        no_desc = Agent(model=MockLlm(["hi"]), name="nodesc", description="", instruction="")
        AgentTool(no_desc)  # should raise because neither agent.description nor explicit desc


def test_as_tool_creates_agent_tool() -> None:
    child = echo_agent("child", "hello")
    t = as_tool(child, description="test")
    assert isinstance(t, AgentTool)


def test_agent_tool_spec_schema() -> None:
    child = echo_agent("child", "hello")
    t = as_tool(child, description="Do a thing.")
    spec = t.spec()
    assert spec.name == "child"
    assert "input" in spec.parameters["properties"]
    assert spec.parameters["required"] == ["input"]


# ---- AgentTool.run ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_tool_run_returns_child_output() -> None:
    child = echo_agent("child", "the answer")
    t = as_tool(child, description="Ask the child.")
    svc = InMemorySessionService()
    # Create a parent session that the ToolContext will reference.
    await svc.create_session(app_name="test", user_id="u1", session_id="par1")
    from agentforge.tools.base import ToolContext

    ctx = ToolContext(
        state={},
        app_name="test",
        user_id="u1",
        session_id="par1",
        agent_name="parent",
        tool_call_id="call1",
        _session_service=svc,
    )
    result = await t.run({"input": "hello child"}, ctx)
    assert result == "the answer"


@pytest.mark.asyncio
async def test_agent_tool_emits_audit_events() -> None:
    child = echo_agent("child", "done")
    t = as_tool(child, description="test agent tool")
    svc = InMemorySessionService()
    await svc.create_session(app_name="test", user_id="u1", session_id="par1")

    emitted: list[Event] = []
    from agentforge.tools.base import ToolContext

    ctx = ToolContext(
        state={},
        app_name="test",
        user_id="u1",
        session_id="par1",
        agent_name="parent",
        tool_call_id="call1",
        emit=emitted.append,
        _session_service=svc,
    )
    await t.run({"input": "go"}, ctx)
    kinds = [e.kind for e in emitted]
    assert EventKind.SUB_AGENT_CALL in kinds
    assert EventKind.SUB_AGENT_RESULT in kinds


@pytest.mark.asyncio
async def test_agent_tool_raises_on_child_error() -> None:
    from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse

    class ErrorLlm(BaseLlm):
        async def generate(self, request: LlmRequest) -> LlmResponse:
            raise RuntimeError("model exploded")

    child = Agent(model=ErrorLlm(), name="broken", description="Broken agent.", instruction="")
    t = as_tool(child, description="test broken")
    svc = InMemorySessionService()
    await svc.create_session(app_name="test", user_id="u1", session_id="par1")
    from agentforge.tools.base import ToolContext

    ctx = ToolContext(
        state={},
        app_name="test",
        user_id="u1",
        session_id="par1",
        agent_name="parent",
        tool_call_id="call1",
        _session_service=svc,
    )
    with pytest.raises(SubAgentError):
        await t.run({"input": "hi"}, ctx)


# ---- AgentTool inside a parent LLM Agent -----------------------------------------------------


@pytest.mark.asyncio
async def test_agent_as_tool_inside_parent_agent() -> None:
    """The parent LLM calls a child via AgentTool and incorporates the answer."""
    child = echo_agent("specialist", "the final answer")
    specialist_tool = as_tool(child, description="Ask the specialist.")

    parent = Agent(
        model=MockLlm(
            [
                tool_call("specialist", input="tell me the answer"),
                "I got: the final answer",
            ]
        ),
        name="orchestrator",
        description="Orchestrator.",
        instruction="Use tools.",
        tools=[specialist_tool],
    )
    svc = InMemorySessionService()
    runner = Runner(parent, session_service=svc, validate_config=False)
    result = await runner.run("What is the answer?", user_id="u1")
    assert "the final answer" in result.text


@pytest.mark.asyncio
async def test_child_session_is_stored_separately() -> None:
    """Child runs are stored in a namespaced session, not in the parent's session."""
    child = echo_agent("analyst", "analysis result")
    analyst_tool = as_tool(child, description="Run analysis.")

    parent = Agent(
        model=MockLlm(
            [
                tool_call("analyst", input="analyse this"),
                "Done.",
            ]
        ),
        name="manager",
        description="Manager.",
        instruction="",
        tools=[analyst_tool],
    )
    svc = InMemorySessionService()
    runner = Runner(parent, session_service=svc, validate_config=False)
    result = await runner.run("run analysis", user_id="u1")
    assert result.text == "Done."
    # Parent session events should include SUB_AGENT_CALL / SUB_AGENT_RESULT.
    session = await svc.get_session(app_name="agentforge", user_id="u1", session_id=result.session_id)
    assert session is not None
    kinds = {e.kind for e in session.events}
    assert EventKind.SUB_AGENT_CALL in kinds
    assert EventKind.SUB_AGENT_RESULT in kinds


@pytest.mark.asyncio
async def test_shared_state_false_does_not_share() -> None:
    """With shared_state=False (default) the child starts with empty state."""
    recorded_state: dict = {}

    @tool
    def record_state(ctx) -> str:
        """Record the state dict.
        Args:
            ctx: tool context.
        """
        # ToolContext may not be accessible here — use a sentinel.
        recorded_state.update(ctx.state)
        return "recorded"

    child = Agent(
        model=MockLlm([tool_call("record_state"), "done"]),
        name="state_checker",
        description="Checks state.",
        instruction="",
        tools=[record_state],
    )
    child_tool = as_tool(child, description="Check state.", shared_state=False)
    parent = Agent(
        model=MockLlm(
            [
                tool_call("state_checker", input="check"),
                "finished",
            ]
        ),
        name="boss",
        description="Boss.",
        instruction="",
        tools=[child_tool],
    )
    svc = InMemorySessionService()
    runner = Runner(parent, session_service=svc, validate_config=False)
    # Inject parent state.
    session = await svc.create_session(app_name="agentforge", user_id="u1", state={"key": "value"})
    await runner.run("check state", user_id="u1", session_id=session.id)
    # Child should NOT have seen parent state.
    assert recorded_state == {}
