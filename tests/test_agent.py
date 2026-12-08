import asyncio

import pytest

from agentforge import (
    Agent,
    AgentRunError,
    ConfigurationError,
    EventKind,
    LlmConfig,
    Message,
    MockLlm,
    Runner,
    ToolContext,
    tool,
    tool_call,
    tool_calls,
)


@tool
def add(a: int, b: int) -> int:
    """Add numbers."""
    return a + b


def make_agent(replies, **kw):
    llm = MockLlm(replies)
    return Agent(model=llm, name="root_agent", instruction="Be brief.", **kw), llm


async def test_simple_answer():
    agent, llm = make_agent(["Hello!"])
    result = await agent.run("hi")
    assert result.text == "Hello!" and str(result) == "Hello!"
    assert [e.kind for e in result.events] == [EventKind.MESSAGE]
    assert result.usage.total_tokens == 2
    first = llm.requests[0]
    assert first.messages[0] == Message.system("Be brief.")
    assert first.messages[1] == Message.user("hi")
    assert first.tools == []


async def test_tool_call_loop():
    agent, llm = make_agent([tool_call("add", a=2, b=3), "The sum is 5."], tools=[add])
    result = await agent.run("2+3?")
    assert result.text == "The sum is 5."
    assert [e.kind for e in result.events] == [
        EventKind.TOOL_CALL,
        EventKind.TOOL_RESULT,
        EventKind.MESSAGE,
    ]
    # second model call saw: system, user, assistant(tool_calls), tool result
    roles = [m.role for m in llm.requests[1].messages]
    assert roles == ["system", "user", "assistant", "tool"]
    assert llm.requests[1].messages[-1].content == "5"
    assert llm.requests[0].tools[0].name == "add"
    assert result.usage.total_tokens == 4


async def test_plain_function_accepted_as_tool():
    def mul(a: int, b: int) -> int:
        """Multiply."""
        return a * b

    agent, _ = make_agent([tool_call("mul", a=3, b=4), "12"], tools=[mul])
    assert (await agent.run("x")).text == "12"


async def test_unknown_tool_error_goes_back_to_model():
    agent, llm = make_agent([tool_call("nope"), "sorry"], tools=[add])
    result = await agent.run("x")
    tool_event = result.events[1]
    assert tool_event.error and "Unknown tool" in tool_event.error
    assert "add" in llm.requests[1].messages[-1].content
    assert result.text == "sorry"


async def test_bad_arguments_and_tool_exception_do_not_crash_run():
    @tool
    def boom(x: int) -> int:
        """Always fails."""
        raise RuntimeError("kaput")

    agent, llm = make_agent(
        [tool_call("add", a="x", b=1), tool_call("boom", x=1), "gave up"], tools=[add, boom]
    )
    result = await agent.run("go")
    errs = [e.error for e in result.events if e.kind is EventKind.TOOL_RESULT]
    assert "Invalid arguments" in errs[0]
    assert "RuntimeError: kaput" in errs[1]
    assert result.text == "gave up"


async def test_parallel_tool_calls_run_concurrently_and_keep_order():
    order: list[str] = []

    @tool
    async def slow(tag: str, delay: float) -> str:
        """Sleep then return tag."""
        await asyncio.sleep(delay)
        order.append(tag)
        return tag

    agent, _ = make_agent(
        [tool_calls(("slow", {"tag": "A", "delay": 0.05}), ("slow", {"tag": "B", "delay": 0.0})), "done"],
        tools=[slow],
    )
    result = await agent.run("go")
    assert order == ["B", "A"]  # B finished first: ran concurrently
    results = [e.text for e in result.events if e.kind is EventKind.TOOL_RESULT]
    assert results == ["A", "B"]  # but reported in the model's order


async def test_tool_timeout():
    @tool
    async def hang() -> str:
        """Never returns."""
        await asyncio.sleep(10)
        return "x"

    agent, _ = make_agent([tool_call("hang"), "ok"], tools=[hang], tool_timeout_sec=0.05)
    result = await agent.run("go")
    assert "timed out" in result.events[1].error


async def test_max_steps_raises_agent_run_error():
    agent, _ = make_agent([tool_call("add", a=1, b=1)] * 5, tools=[add], max_steps=3)
    with pytest.raises(AgentRunError, match="max_steps=3") as ei:
        await agent.run("loop")
    assert ei.value.events[-1].kind is EventKind.ERROR


async def test_llm_failure_becomes_error_event_and_run_raises():
    agent, _ = make_agent([])  # MockLlm raises LlmError immediately
    events = [e async for e in agent.run_stream("hi")]
    assert events[-1].kind is EventKind.ERROR and events[-1].is_final
    with pytest.raises(AgentRunError, match="ran out"):
        await agent.run("hi")


async def test_multi_turn_session_memory():
    agent, llm = make_agent(["First.", "Second."])
    r1 = await agent.run("one")
    r2 = await agent.run("two", session_id=r1.session_id)
    contents = [m.content for m in llm.requests[1].messages]
    assert contents == ["Be brief.", "one", "First.", "two"]
    assert r2.session_id == r1.session_id


async def test_separate_sessions_are_isolated():
    agent, llm = make_agent(["a", "b"])
    await agent.run("one")
    await agent.run("two")
    assert [m.content for m in llm.requests[1].messages] == ["Be brief.", "two"]


async def test_tool_state_persists_across_turns():
    @tool
    def count(ctx: ToolContext) -> int:
        """Increment a counter."""
        ctx.state["n"] = ctx.state.get("n", 0) + 1
        return ctx.state["n"]

    agent, llm = make_agent([tool_call("count"), "ok", tool_call("count"), "ok2"], tools=[count])
    r1 = await agent.run("a")
    await agent.run("b", session_id=r1.session_id)
    last_tool_msg = [m for m in llm.requests[3].messages if m.role == "tool"][-1]
    assert last_tool_msg.content == "2"


async def test_dynamic_instruction_sync_and_async():
    llm = MockLlm(["a", "b"])
    agent = Agent(model=llm, name="dyn", instruction=lambda ctx: f"user={ctx.user_id}")
    await agent.run("x", user_id="bob")
    assert llm.requests[0].messages[0].content == "user=bob"

    async def ainstr(ctx):
        await asyncio.sleep(0)
        return f"async user={ctx.user_id}"

    llm2 = MockLlm(["a"])
    await Agent(model=llm2, name="dyn2", instruction=ainstr).run("x", user_id="amy")
    assert llm2.requests[0].messages[0].content == "async user=amy"


def test_run_sync():
    agent, _ = make_agent(["sync!"])
    assert agent.run_sync("hi").text == "sync!"


async def test_runner_with_custom_app_name_and_stream_events_are_stored():
    agent, _ = make_agent([tool_call("add", a=1, b=2), "3"], tools=[add])
    runner = Runner(agent, app_name="myapp")
    events = [e async for e in runner.run_stream("q", user_id="u", session_id="s1")]
    session = await runner.session_service.get_session(app_name="myapp", user_id="u", session_id="s1")
    assert [e.id for e in session.events[1:]] == [e.id for e in events]  # [0] is the user message
    assert [m.role for m in session.history()] == ["user", "assistant", "tool", "assistant"]


def test_configuration_validation():
    with pytest.raises(ConfigurationError, match="Invalid agent name"):
        Agent(model=MockLlm([]), name="bad name")
    with pytest.raises(ConfigurationError, match="max_steps"):
        Agent(model=MockLlm([]), name="x", max_steps=0)
    with pytest.raises(ConfigurationError, match="Duplicate tool"):
        Agent(model=MockLlm([]), name="x", tools=[add, add])


def test_model_config_is_lazy_and_fails_clearly(monkeypatch):
    monkeypatch.delenv("MISSING_KEY", raising=False)
    cfg = LlmConfig(model="openai/gpt-4o-mini", api_key_env="MISSING_KEY")
    agent = Agent(model=cfg, name="lazy")  # constructing must not need the key
    with pytest.raises(ConfigurationError, match="MISSING_KEY"):
        _ = agent.llm
    with pytest.raises(ConfigurationError, match="Unknown LLM provider"):
        LlmConfig(model="m", provider="nope").build()
