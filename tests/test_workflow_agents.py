"""Tests for SequentialAgent, ParallelAgent, LoopAgent, RouterAgent (Phase 7)."""
from __future__ import annotations

import pytest

from agentforge import (
    Agent,
    Event,
    EventKind,
    MockLlm,
    Runner,
    SubAgentError,
    tool_call,
)
from agentforge.agents.workflow import LoopAgent, ParallelAgent, RouterAgent, SequentialAgent
from agentforge.sessions import InMemorySessionService


# ---- helpers ----------------------------------------------------------------------------------


def echo_agent(name: str, reply: str) -> Agent:
    return Agent(model=MockLlm([reply]), name=name, description=f"Replies: {reply!r}", instruction="")


def failing_agent(name: str) -> Agent:
    """Produces an error event."""
    from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse
    class BoomLlm(BaseLlm):
        async def generate(self, request: LlmRequest) -> LlmResponse:
            raise RuntimeError("boom")
    return Agent(model=BoomLlm(), name=name, description="Fails.", instruction="")


async def _run(agent: "Agent | SequentialAgent | ParallelAgent | LoopAgent | RouterAgent",
               message: str, user_id: str = "u1") -> str:
    """Convenience: run an agent through a Runner and return result text."""
    svc = InMemorySessionService()
    runner = Runner(agent, session_service=svc, validate_config=False)
    result = await runner.run(message, user_id=user_id)
    return result.text


# ---- SequentialAgent -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sequential_single_agent() -> None:
    seq = SequentialAgent(
        name="seq_single",
        agents=[echo_agent("a", "step A done")],
        description="Single step.",
    )
    assert await _run(seq, "go") == "step A done"


@pytest.mark.asyncio
async def test_sequential_chains_output() -> None:
    """Output of step N becomes input of step N+1."""
    received: list[str] = []

    from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse, Message, Usage

    class CaptureLlm(BaseLlm):
        def __init__(self, reply: str) -> None:
            self._reply = reply
        async def generate(self, request: LlmRequest) -> LlmResponse:
            # Record the last user message.
            for m in reversed(request.messages):
                if m.role == "user":
                    received.append(m.content or "")
                    break
            return LlmResponse(
                message=Message.assistant(self._reply),
                usage=Usage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            )

    step_a = Agent(model=CaptureLlm("from A"), name="step_a", description="Step A.", instruction="")
    step_b = Agent(model=CaptureLlm("from B"), name="step_b", description="Step B.", instruction="")

    seq = SequentialAgent(name="pipeline", agents=[step_a, step_b], description="Two steps.")
    await _run(seq, "original input")

    # step_a received the original user message; step_b received step_a's output.
    assert received[0] == "original input"
    assert received[1] == "from A"


@pytest.mark.asyncio
async def test_sequential_fail_fast() -> None:
    seq = SequentialAgent(
        name="seq_fail",
        agents=[failing_agent("bad"), echo_agent("good", "should not see this")],
        description="Will fail.",
        fail_fast=True,
    )
    svc = InMemorySessionService()
    runner = Runner(seq, session_service=svc, validate_config=False)
    from agentforge.errors import AgentRunError
    with pytest.raises(AgentRunError):
        await runner.run("go", user_id="u1")


@pytest.mark.asyncio
async def test_sequential_no_fail_fast_continues() -> None:
    seq = SequentialAgent(
        name="seq_nofail",
        agents=[failing_agent("bad"), echo_agent("good", "recovered")],
        description="Continues on error.",
        fail_fast=False,
    )
    text = await _run(seq, "go")
    # The good agent got the error message as input and replied "recovered".
    assert text == "recovered"


@pytest.mark.asyncio
async def test_sequential_emits_sub_agent_events() -> None:
    seq = SequentialAgent(
        name="seq_events",
        agents=[echo_agent("a", "done")],
        description="Event check.",
    )
    svc = InMemorySessionService()
    runner = Runner(seq, session_service=svc, validate_config=False)
    result = await runner.run("go", user_id="u1")
    session = await svc.get_session(app_name="agentforge", user_id="u1", session_id=result.session_id)
    assert session is not None
    kinds = [e.kind for e in session.events]
    assert EventKind.SUB_AGENT_CALL in kinds
    assert EventKind.SUB_AGENT_RESULT in kinds


# ---- ParallelAgent ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_parallel_merges_outputs() -> None:
    par = ParallelAgent(
        name="fan_out",
        agents=[echo_agent("a", "result A"), echo_agent("b", "result B")],
        description="Two paths.",
    )
    text = await _run(par, "go")
    assert "result A" in text
    assert "result B" in text


@pytest.mark.asyncio
async def test_parallel_custom_merge_fn() -> None:
    par = ParallelAgent(
        name="par_custom",
        agents=[echo_agent("a", "X"), echo_agent("b", "Y")],
        description="Custom merge.",
        merge_fn=lambda outputs: " + ".join(outputs),
    )
    assert await _run(par, "go") == "X + Y"


@pytest.mark.asyncio
async def test_parallel_fail_fast_mode() -> None:
    par = ParallelAgent(
        name="par_fail",
        agents=[echo_agent("a", "ok"), failing_agent("bad")],
        description="Fails fast.",
        fail_fast=True,
    )
    svc = InMemorySessionService()
    runner = Runner(par, session_service=svc, validate_config=False)
    from agentforge.errors import AgentRunError
    with pytest.raises(AgentRunError):
        await runner.run("go", user_id="u1")


@pytest.mark.asyncio
async def test_parallel_best_effort_mode() -> None:
    par = ParallelAgent(
        name="par_best",
        agents=[echo_agent("a", "ok"), failing_agent("bad")],
        description="Best effort.",
        fail_fast=False,
    )
    text = await _run(par, "go")
    assert "ok" in text
    assert "[bad error:" in text.lower() or "error" in text.lower()


@pytest.mark.asyncio
async def test_parallel_order_preserved() -> None:
    """Outputs appear in agents list order, not arrival order."""
    import asyncio

    from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse, Message, Usage

    class SlowLlm(BaseLlm):
        def __init__(self, delay: float, reply: str) -> None:
            self._delay = delay
            self._reply = reply

        async def generate(self, request: LlmRequest) -> LlmResponse:
            await asyncio.sleep(self._delay)
            return LlmResponse(
                message=Message.assistant(self._reply),
                usage=Usage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            )

    slow = Agent(model=SlowLlm(0.05, "slow result"), name="slow", description="Slow.", instruction="")
    fast = Agent(model=SlowLlm(0.0, "fast result"), name="fast", description="Fast.", instruction="")

    par = ParallelAgent(
        name="ordered",
        agents=[slow, fast],
        description="Order test.",
        merge_fn=lambda outs: "|".join(outs),
    )
    text = await _run(par, "go")
    assert text == "slow result|fast result"


# ---- LoopAgent -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_loop_stops_on_condition() -> None:
    counter = {"n": 0}

    from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse, Message, Usage

    class CounterLlm(BaseLlm):
        async def generate(self, request: LlmRequest) -> LlmResponse:
            counter["n"] += 1
            done_text = "DONE" if counter["n"] >= 3 else f"iteration {counter['n']}"
            return LlmResponse(
                message=Message.assistant(done_text),
                usage=Usage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            )

    inner = Agent(model=CounterLlm(), name="counter", description="Counts.", instruction="")
    loop = LoopAgent(
        name="looper",
        agent=inner,
        description="Loop until DONE.",
        stop_condition=lambda out, _i: "DONE" in out,
        max_iterations=10,
    )
    text = await _run(loop, "start")
    assert "DONE" in text
    assert counter["n"] == 3


@pytest.mark.asyncio
async def test_loop_respects_max_iterations() -> None:
    # MockLlm needs max_iterations replies — one per loop iteration.
    never_done_agent = Agent(
        model=MockLlm(["not done", "not done", "not done"]),
        name="runner",
        description="Never finishes.",
        instruction="",
    )
    loop = LoopAgent(
        name="bounded",
        agent=never_done_agent,
        description="Bounded.",
        stop_condition=lambda _o, _i: False,  # never stops
        max_iterations=3,
    )
    text = await _run(loop, "go")
    assert text == "not done"  # last output


@pytest.mark.asyncio
async def test_loop_fails_on_child_error() -> None:
    loop = LoopAgent(
        name="loop_fail",
        agent=failing_agent("broken"),
        description="Will fail.",
        max_iterations=5,
    )
    svc = InMemorySessionService()
    runner = Runner(loop, session_service=svc, validate_config=False)
    from agentforge.errors import AgentRunError
    with pytest.raises(AgentRunError):
        await runner.run("go", user_id="u1")


# ---- RouterAgent -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_router_picks_correct_agent() -> None:
    billing = echo_agent("billing", "billing response")
    shipping = echo_agent("shipping", "shipping response")

    # MockLlm will produce "billing" as the routing decision.
    router = RouterAgent(
        name="triage",
        model=MockLlm(["billing"]),
        agents=[billing, shipping],
        description="Route to the right agent.",
    )
    text = await _run(router, "I need help with my invoice")
    assert text == "billing response"


@pytest.mark.asyncio
async def test_router_uses_default_on_bad_choice() -> None:
    fallback = echo_agent("fallback", "fallback response")
    billing = echo_agent("billing", "billing response")

    router = RouterAgent(
        name="triage",
        model=MockLlm(["UNKNOWN_AGENT"]),  # model picks nonexistent agent
        agents=[billing],
        description="Route.",
        default_agent=fallback,
    )
    text = await _run(router, "I need help")
    assert text == "fallback response"


@pytest.mark.asyncio
async def test_router_error_without_default() -> None:
    billing = echo_agent("billing", "billing response")
    router = RouterAgent(
        name="triage",
        model=MockLlm(["UNKNOWN"]),
        agents=[billing],
        description="Route.",
        default_agent=None,
    )
    svc = InMemorySessionService()
    runner = Runner(router, session_service=svc, validate_config=False)
    from agentforge.errors import AgentRunError
    with pytest.raises(AgentRunError):
        await runner.run("help", user_id="u1")


@pytest.mark.asyncio
async def test_router_emits_sub_agent_events() -> None:
    billing = echo_agent("billing", "ok")
    router = RouterAgent(
        name="triage",
        model=MockLlm(["billing"]),
        agents=[billing],
        description="Route.",
    )
    svc = InMemorySessionService()
    runner = Runner(router, session_service=svc, validate_config=False)
    result = await runner.run("invoice help", user_id="u1")
    session = await svc.get_session(app_name="agentforge", user_id="u1", session_id=result.session_id)
    assert session is not None
    kinds = [e.kind for e in session.events]
    assert EventKind.SUB_AGENT_CALL in kinds
    assert EventKind.SUB_AGENT_RESULT in kinds


# ---- Nesting (workflow inside workflow) -------------------------------------------------------


@pytest.mark.asyncio
async def test_nested_sequential_inside_parallel() -> None:
    """Workflow agents are BaseAgent subclasses, so they can be nested freely."""
    seq = SequentialAgent(
        name="seq_inner",
        agents=[echo_agent("s1", "from seq")],
        description="Inner sequential.",
    )
    par = ParallelAgent(
        name="par_outer",
        agents=[seq, echo_agent("direct", "from direct")],
        description="Outer parallel.",
        merge_fn=lambda outs: " & ".join(outs),
    )
    text = await _run(par, "go")
    assert "from seq" in text
    assert "from direct" in text


@pytest.mark.asyncio
async def test_sequential_then_router() -> None:
    """Sequential ending with a RouterAgent."""
    preprocess = echo_agent("preprocess", "BILLING invoice query")
    billing = echo_agent("billing", "billing handled")
    shipping = echo_agent("shipping", "shipping handled")

    router = RouterAgent(
        name="router",
        model=MockLlm(["billing"]),
        agents=[billing, shipping],
        description="Routes by topic.",
    )
    pipeline = SequentialAgent(
        name="full_pipeline",
        agents=[preprocess, router],
        description="Preprocess then route.",
    )
    text = await _run(pipeline, "help with invoice")
    assert text == "billing handled"
