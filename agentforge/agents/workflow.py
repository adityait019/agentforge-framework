"""Workflow agents: orchestrate sub-agents without writing a model loop yourself.

All four classes extend ``BaseAgent`` and produce the same ``Event`` stream as a
regular ``Agent``, so they plug into any ``Runner`` unchanged.

Patterns
--------
SequentialAgent  – run sub-agents one after another (output of N is input of N+1)
ParallelAgent    – run sub-agents concurrently, then merge their outputs
LoopAgent        – run one sub-agent repeatedly until a stop condition is met
RouterAgent      – use an LLM to pick which sub-agent to call, then call it once

Session namespacing
-------------------
Each sub-agent invocation gets its own child session so the parent's conversation
history is never polluted.  Child session IDs are::

    {parent_session_id}:child:{child_agent_name}:{step_index}

Events
------
A ``SUB_AGENT_CALL`` event is emitted before each child run and a
``SUB_AGENT_RESULT`` event after.  The parent's ``is_final`` ``MESSAGE`` event
carries the merged or routed output as usual.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any, override

from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.agents.sub import _child_app, _child_session_id
from agentforge.errors import ConfigurationError, SubAgentError
from agentforge.events import Event, EventKind
from agentforge.models.base import BaseLlm, Message
from agentforge.models.config import LlmConfig
from agentforge.sessions.base import BaseSessionService
from agentforge.tracing import (
    SpanKind,
    agentforge_WORKFLOW_AGENT,
    agentforge_WORKFLOW_STEP,
    trace,
)

log = logging.getLogger("agentforge")


# ---- shared helpers --------------------------------------------------------------------------


async def _run_child(
    parent_ctx: InvocationContext,
    child_agent: BaseAgent,
    message: str,
    step: int | str,
    *,
    svc: BaseSessionService | None = None,
) -> tuple[str, list[Event]]:
    """Run ``child_agent`` in its own namespaced child session and return
    ``(output_text, events)``.  Raises ``SubAgentError`` if the child ends with an
    error event.  Emits SUB_AGENT_CALL / SUB_AGENT_RESULT into *parent_ctx*'s stream.
    """
    actual_svc: BaseSessionService = svc or parent_ctx.session_service
    child_app = _child_app(parent_ctx.app_name, child_agent.name)
    child_sid = _child_session_id(parent_ctx.session.id, child_agent.name, str(step))

    with trace(
        f"workflow.sub_agent {child_agent.name}",
        kind=SpanKind.WORKFLOW,
        attributes={
            agentforge_WORKFLOW_AGENT: child_agent.name,
            agentforge_WORKFLOW_STEP: str(step),
            "agentforge.child_session_id": child_sid,
        },
    ) as sub_span:
        log.info("Workflow invoking sub-agent '%s' (step %s)", child_agent.name, step)

        # Emit into parent stream.
        _emit(
            parent_ctx,
            EventKind.SUB_AGENT_CALL,
            {
                "sub_agent": child_agent.name,
                "step": step,
                "input": message[:200],  # brief for audit; full text is in child session
                "child_session_id": child_sid,
            },
        )

        child_session = await actual_svc.create_session(
            app_name=child_app,
            user_id=parent_ctx.user_id,
            session_id=child_sid,
            state={},
        )
        user_evt = Event(author="user", kind=EventKind.MESSAGE, message=Message.user(message))
        await actual_svc.append_event(child_session, user_evt)

        child_ctx = InvocationContext(
            app_name=child_app,
            user_id=parent_ctx.user_id,
            session=child_session,
            session_service=actual_svc,
        )

        events: list[Event] = []
        try:
            async for event in child_agent.run_async(child_ctx):
                await actual_svc.append_event(child_session, event)
                events.append(event)
        except Exception as exc:
            sub_span.record_exception(exc)
            _emit(
                parent_ctx,
                EventKind.SUB_AGENT_RESULT,
                {
                    "sub_agent": child_agent.name,
                    "step": step,
                    "child_session_id": child_sid,
                    "event_count": len(events),
                    "status": "error",
                },
            )
            raise SubAgentError(f"Sub-agent {child_agent.name!r} raised {type(exc).__name__}: {exc}") from exc

        final = events[-1] if events else None
        if final is None or final.kind is EventKind.ERROR:
            err = (final.error or "no output") if final else "no events"
            _emit(
                parent_ctx,
                EventKind.SUB_AGENT_RESULT,
                {
                    "sub_agent": child_agent.name,
                    "step": step,
                    "child_session_id": child_sid,
                    "event_count": len(events),
                    "status": "error",
                    "error": err,
                },
            )
            raise SubAgentError(f"Sub-agent {child_agent.name!r} failed: {err}")

        _emit(
            parent_ctx,
            EventKind.SUB_AGENT_RESULT,
            {
                "sub_agent": child_agent.name,
                "step": step,
                "child_session_id": child_sid,
                "event_count": len(events),
                "status": "ok",
            },
        )
        log.info("Sub-agent '%s' completed step %s in %.2fms", child_agent.name, step, sub_span.duration_ms)
        return final.text or "", events


def _emit(ctx: InvocationContext, kind: EventKind, data: dict[str, Any]) -> None:
    """Create and append an event to *ctx*'s session synchronously. Workflow agents
    yield events lazily, so we can do this safely between yields."""
    # We do NOT await here—these are audit events, not model messages.
    # The event will be appended by the Runner when it collects yielded events.
    # We store it on a side-channel list that the workflow picks up via _PENDING_EVENTS.
    # To keep things simple we store the event to be yielded next.
    ctx.session.events.append(  # in-memory append for audit inside child ctx
        Event(author=ctx.session.app_name, kind=kind, data=data)
    )


def _make_emit_event(author: str, kind: EventKind, data: dict[str, Any]) -> Event:
    return Event(author=author, kind=kind, data=data)


# ---- SequentialAgent -------------------------------------------------------------------------


class SequentialAgent(BaseAgent):
    """Runs sub-agents one after another.  The output of step *N* is the input of step *N+1*.

    Args:
        agents: Ordered list of sub-agents to run.
        name: Agent name (letters, digits, underscore).
        description: What this pipeline does.
        fail_fast: If True (default), a sub-agent failure stops the pipeline.
            If False, the error text is forwarded as input to the next agent.
    """

    def __init__(
        self,
        *,
        name: str,
        agents: Sequence[BaseAgent],
        description: str = "",
        fail_fast: bool = True,
    ) -> None:
        super().__init__(name=name, description=description)
        if not agents:
            raise ConfigurationError("SequentialAgent requires at least one sub-agent.")
        self._agents = list(agents)
        self._fail_fast = fail_fast

    @override
    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        # Recover the user's latest message as the pipeline's initial input.
        current_input = _last_user_message(ctx)

        for step, agent in enumerate(self._agents):
            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_CALL,
                {
                    "sub_agent": agent.name,
                    "step": step,
                    "input": current_input[:200],
                },
            )
            try:
                output, child_events = await _run_child(ctx, agent, current_input, step)
            except SubAgentError as exc:
                if self._fail_fast:
                    yield Event(author=self.name, kind=EventKind.ERROR, error=str(exc), is_final=True)
                    return
                output = f"[Error from {agent.name}: {exc}]"

            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_RESULT,
                {
                    "sub_agent": agent.name,
                    "step": step,
                    "status": "ok",
                },
            )
            current_input = output

        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(current_input),
            is_final=True,
        )


# ---- ParallelAgent ---------------------------------------------------------------------------


class ParallelAgent(BaseAgent):
    """Runs sub-agents concurrently and merges their outputs.

    Args:
        agents: Sub-agents to run in parallel.
        name: Agent name.
        description: What this fan-out does.
        merge_fn: Called with the list of outputs (in ``agents`` order) to produce the
            final text.  Defaults to joining with ``\\n---\\n``.
        fail_fast: If True (default), the first failure cancels siblings and the whole
            agent fails.  If False, failed agents contribute ``"[Error: ...]"`` lines.
    """

    def __init__(
        self,
        *,
        name: str,
        agents: Sequence[BaseAgent],
        description: str = "",
        merge_fn: Callable[[list[str]], str] | None = None,
        fail_fast: bool = True,
    ) -> None:
        super().__init__(name=name, description=description)
        if not agents:
            raise ConfigurationError("ParallelAgent requires at least one sub-agent.")
        self._agents = list(agents)
        self._merge_fn = merge_fn or _default_merge
        self._fail_fast = fail_fast

    @override
    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        user_message = _last_user_message(ctx)

        # Emit one CALL event per sub-agent before we start.
        for i, agent in enumerate(self._agents):
            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_CALL,
                {
                    "sub_agent": agent.name,
                    "step": i,
                    "input": user_message[:200],
                },
            )

        # Run all sub-agents concurrently.
        tasks = [
            asyncio.create_task(_run_child(ctx, agent, user_message, i), name=agent.name)
            for i, agent in enumerate(self._agents)
        ]
        results: list[tuple[str, list[Event]] | SubAgentError] | SubAgentError
        if self._fail_fast:
            fast_res = await _gather_fail_fast(tasks)
            results = fast_res if isinstance(fast_res, SubAgentError) else list(fast_res)
        else:
            results = await _gather_best_effort(tasks)

        # Check for fatal failure in fail_fast mode.
        if isinstance(results, SubAgentError):
            # Cancel remaining tasks before yielding error.
            for t in tasks:
                t.cancel()
            yield Event(author=self.name, kind=EventKind.ERROR, error=str(results), is_final=True)
            return

        outputs: list[str] = []
        for i, (agent, result) in enumerate(zip(self._agents, results, strict=True)):
            if isinstance(result, SubAgentError):
                outputs.append(f"[{agent.name} error: {result}]")
                yield _make_emit_event(
                    self.name,
                    EventKind.SUB_AGENT_RESULT,
                    {
                        "sub_agent": agent.name,
                        "step": i,
                        "status": "error",
                    },
                )
            else:
                output_text, _ = result
                outputs.append(output_text)
                yield _make_emit_event(
                    self.name,
                    EventKind.SUB_AGENT_RESULT,
                    {
                        "sub_agent": agent.name,
                        "step": i,
                        "status": "ok",
                    },
                )

        merged = self._merge_fn(outputs)
        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(merged),
            is_final=True,
        )


async def _gather_fail_fast(
    tasks: list[asyncio.Task[tuple[str, list[Event]]]],
) -> list[tuple[str, list[Event]]] | SubAgentError:
    """Return results list or the first SubAgentError."""
    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
    for t in done:
        exc = t.exception()
        if exc is not None:
            for other in tasks:
                other.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            return SubAgentError(str(exc)) if not isinstance(exc, SubAgentError) else exc
    # All done without exception; gather in order.
    return [t.result() for t in tasks]


async def _gather_best_effort(
    tasks: list[asyncio.Task[tuple[str, list[Event]]]],
) -> list[tuple[str, list[Event]] | SubAgentError]:
    """Collect all results, converting exceptions to SubAgentError."""
    raw = await asyncio.gather(*tasks, return_exceptions=True)
    out: list[tuple[str, list[Event]] | SubAgentError] = []
    for r in raw:
        if isinstance(r, SubAgentError):
            out.append(r)
        elif isinstance(r, BaseException):
            out.append(SubAgentError(str(r)))
        else:
            out.append(r)
    return out


def _default_merge(outputs: list[str]) -> str:
    return "\n---\n".join(outputs)


# ---- LoopAgent -------------------------------------------------------------------------------


class LoopAgent(BaseAgent):
    """Runs a single sub-agent repeatedly until a stop condition is satisfied.

    Args:
        agent: The sub-agent to repeat.
        name: Agent name.
        description: What the loop does.
        stop_condition: ``(output: str, iteration: int) -> bool``.  Return ``True`` to
            stop the loop.  Defaults to stopping when the output contains ``"DONE"``.
        max_iterations: Safety cap (default 10).  The loop stops even if the condition
            hasn't fired yet; the last output is used as the final answer.
    """

    def __init__(
        self,
        *,
        name: str,
        agent: BaseAgent,
        description: str = "",
        stop_condition: Callable[[str, int], bool] | None = None,
        max_iterations: int = 10,
    ) -> None:
        super().__init__(name=name, description=description)
        if max_iterations < 1:
            raise ConfigurationError("LoopAgent max_iterations must be >= 1.")
        self._agent = agent
        self._stop = stop_condition or _default_stop
        self._max_iter = max_iterations

    @override
    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        current_input = _last_user_message(ctx)
        output = ""
        for i in range(self._max_iter):
            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_CALL,
                {
                    "sub_agent": self._agent.name,
                    "iteration": i,
                    "input": current_input[:200],
                },
            )
            try:
                output, _ = await _run_child(ctx, self._agent, current_input, i)
            except SubAgentError as exc:
                yield Event(author=self.name, kind=EventKind.ERROR, error=str(exc), is_final=True)
                return

            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_RESULT,
                {
                    "sub_agent": self._agent.name,
                    "iteration": i,
                    "status": "ok",
                },
            )

            if self._stop(output, i):
                break
            current_input = output  # feed output as next input

        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(output),
            is_final=True,
        )


def _default_stop(output: str, _iteration: int) -> bool:
    return "DONE" in output


# ---- RouterAgent -----------------------------------------------------------------------------


class RouterAgent(BaseAgent):
    """Uses an LLM to pick which sub-agent to call, then calls it once.

    The router sends the user's message plus the list of available sub-agents
    (names and descriptions) to the model and asks it to return the name of the
    best match as plain text.

    Args:
        model: LLM used for routing decisions only.
        agents: The sub-agents the router can dispatch to.
        name: Agent name.
        description: What the router does.
        default_agent: Fallback if routing fails or produces an unknown name.
            If None and routing fails, the router yields an error.
    """

    def __init__(
        self,
        *,
        name: str,
        model: LlmConfig | BaseLlm | str,
        agents: Sequence[BaseAgent],
        description: str = "",
        default_agent: BaseAgent | None = None,
    ) -> None:
        super().__init__(name=name, description=description)
        if not agents:
            raise ConfigurationError("RouterAgent requires at least one sub-agent.")
        self._agents = {a.name: a for a in agents}
        self._default = default_agent

        if isinstance(model, str):
            model = LlmConfig(model=model)
        self._model_spec: LlmConfig | BaseLlm = model
        self._llm: BaseLlm | None = model if isinstance(model, BaseLlm) else None

    @property
    def llm(self) -> BaseLlm:
        if self._llm is None:
            assert isinstance(self._model_spec, LlmConfig)
            self._llm = self._model_spec.build()
        return self._llm

    @override
    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        from agentforge.models.base import LlmRequest

        user_message = _last_user_message(ctx)

        # Build routing prompt.
        catalog = "\n".join(f"- {n}: {a.description}" for n, a in self._agents.items())
        routing_prompt = (
            "You are a routing agent.  Given the user's message and the list of available agents, "
            "respond with ONLY the name of the best agent to handle this request.  "
            "Do not explain; output the agent name alone.\n\n"
            f"Available agents:\n{catalog}\n\n"
            f"User message: {user_message}"
        )
        request = LlmRequest(messages=[Message.user(routing_prompt)])

        try:
            response = await self.llm.generate(request)
        except Exception as exc:
            chosen = self._default
            if chosen is None:
                yield Event(
                    author=self.name,
                    kind=EventKind.ERROR,
                    error=f"RouterAgent LLM call failed: {exc}",
                    is_final=True,
                )
                return
        else:
            chosen_name = (response.message.content or "").strip()
            cleaned_name = chosen_name.strip("`'\"* \t\n\r.")
            chosen = self._agents.get(chosen_name) or self._agents.get(cleaned_name, self._default)
            if chosen is None:
                yield Event(
                    author=self.name,
                    kind=EventKind.ERROR,
                    error=(
                        f"RouterAgent: model chose {chosen_name!r} which is not a known agent. "
                        f"Known: {', '.join(self._agents)}. Set default_agent to handle unknowns."
                    ),
                    is_final=True,
                )
                return

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_CALL,
            {
                "sub_agent": chosen.name,
                "step": 0,
                "input": user_message[:200],
            },
        )
        try:
            output, _ = await _run_child(ctx, chosen, user_message, 0)
        except SubAgentError as exc:
            yield Event(author=self.name, kind=EventKind.ERROR, error=str(exc), is_final=True)
            return

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_RESULT,
            {
                "sub_agent": chosen.name,
                "step": 0,
                "status": "ok",
            },
        )
        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(output),
            is_final=True,
        )


# ---- utilities -------------------------------------------------------------------------------


def _last_user_message(ctx: InvocationContext) -> str:
    """Extract the latest user text from the session history."""
    for msg in reversed(ctx.session.history()):
        if msg.role == "user" and msg.content:
            return msg.content
    return ""
