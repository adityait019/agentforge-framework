"""Agent: an LLM with instructions and tools, run in a call-model / run-tools loop."""

import asyncio
import inspect
import json
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from typing import Any, override

from pydantic import ValidationError

from agentforge._ids import new_id
from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.errors import (
    ConfigurationError,
    PendingRequestsError,
    TaskTimeoutError,
    UnknownTaskError,
)
from agentforge.events import Event, EventKind
from agentforge.hitl import (
    ApprovalDecision,
    ApprovalHandler,
    ApprovalPolicy,
    AskHumanTool,
    HumanGate,
    InputHandler,
    InputResponse,
    PendingRequest,
    find_pending,
)
from agentforge.memory import MEMORY_GUIDE, BaseMemory, make_memory_tools
from agentforge.models.base import BaseLlm, LlmRequest, Message, ToolCall, ToolSpec
from agentforge.models.config import LlmConfig
from agentforge.skills import SkillSet, load_skills, make_skill_tools
from agentforge.spec import AgentSpec, SkillRef
from agentforge.tasks import (
    Job,
    OutcomeStatus,
    TaskExecutor,
    TaskManager,
    TaskOutcome,
    TaskTool,
    make_job_tools,
)
from agentforge.tools import BaseTool, FunctionTool, ToolContext, ToolLike
from agentforge.tools.function_tool import serialize_result
from agentforge.tracing import (
    GEN_AI_COMPLETION,
    GEN_AI_PROMPT,
    GEN_AI_REQUEST_MODEL,
    GEN_AI_SYSTEM,
    GEN_AI_USAGE_COMPLETION_TOKENS,
    GEN_AI_USAGE_COST_USD,
    GEN_AI_USAGE_PROMPT_TOKENS,
    GEN_AI_USAGE_TOTAL_TOKENS,
    SpanKind,
    agentforge_AGENT_NAME,
    agentforge_MAX_STEPS,
    agentforge_TOOL_ARGUMENTS,
    agentforge_TOOL_CALL_ID,
    agentforge_TOOL_NAME,
    agentforge_TOOL_RESULT,
    agentforge_TURN_STEP,
    capture_messages,
    clip,
    content_capture_enabled,
    estimate_cost_usd,
    trace,
)

log = logging.getLogger("agentforge")

type Instruction = str | Callable[[InvocationContext], str]


def _threadsafe(emit: Callable[[Event], None]) -> Callable[[Event], None]:
    """Make `emit` callable from a tool's worker thread as well as from the event loop."""
    loop = asyncio.get_running_loop()

    def safe(event: Event) -> None:
        try:
            current: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if current is loop:
            emit(event)
        else:
            loop.call_soon_threadsafe(emit, event)

    return safe


@dataclass
class _Resumption:
    """A tool call that was waiting for a human when the run paused."""

    request: PendingRequest | None  # None: the call was cut off before any request was made
    response: ApprovalDecision | InputResponse | None = None


@dataclass
class _ToolRun:
    event: Event | None = None  # the tool-result event, if the call finished
    pending: PendingRequest | None = None  # set if the call is waiting for a human


@dataclass
class _Auth:
    arguments: dict[str, Any]
    note: str = ""
    pending: PendingRequest | None = None
    denied: ApprovalDecision | None = None


class Agent(BaseAgent):
    """
    Args:
        model: An LlmConfig, a "provider/model" string (LiteLLM naming) or a BaseLlm instance.
            Configs and strings are built lazily on first use, so importing a module that
            defines an agent never needs an API key.
        name: Identifier (letters, digits, underscore).
        description: What the agent is for (used for routing once sub-agents arrive).
        instruction: System prompt, or a function `(ctx) -> str` for dynamic prompts.
        tools: Functions or BaseTool objects the model may call.
        max_steps: Cap on model calls per turn (stops runaway tool loops).
        tool_timeout_sec: Per-tool timeout; None disables it.

        Human in the loop (see agentforge.hitl):
        approval_handler: Decides tool calls that need approval: tools marked
            `requires_human_approval` and calls matched by `approval_policy`. Without one they
            are always denied. Use `pause_for_human` to pause the run instead of waiting.
        approval_policy: `(tool_name, arguments, ctx) -> bool | str`. True (or a reason) means
            this call needs approval, e.g. `lambda n, a, c: a.get("amount", 0) > 10_000`.
        approval_timeout_sec: How long to wait for a decision before denying.
        input_handler: Gives the model an `ask_human` tool and answers its questions.
        input_timeout_sec: How long to wait for an answer.

        task_manager: Runs `is_async` tasks in the background; created automatically if needed.

        skills: A folder of skills, a single skill folder, or a list of them (see agentforge.skills).
            The model sees each skill's name and description in its system prompt and calls
            `load_skill` / `read_skill_file` when a request matches. Every load is recorded as a
            `skill_loaded` / `skill_file_read` event with a content hash. Loaded and validated
            here, so a malformed skill fails at startup.
        memory: A long-term memory of each user (see agentforge.memory). Adds `save_memory`,
            `search_memory` and `forget_memory` tools, always scoped to the current user_id, and
            every save and recall is recorded as an event.
        auto_recall: If > 0, the top-N memories matching each user message are put in front of
            the model automatically (as notes, not instructions). 0 = the model searches itself.
        memory_min_score: Minimum cosine similarity for a memory to be recalled. Useful values
            depend on your embedding model; start around 0.3 to 0.5 for real models.
        rerun_idempotent_jobs: After a restart, run again the background jobs whose worker died
            if their task is idempotent (others are marked failed). Needs a TaskManager store.
        spec: Optional SEL metadata (identity, specialization, config, ...). Enables
            `validate_config()` and `agent_card()`, and the Runner checks the declared
            environment before the first run. `description` defaults to the spec's.
    """

    def __init__(
        self,
        *,
        model: LlmConfig | BaseLlm | str,
        name: str,
        description: str = "",
        instruction: Instruction = "",
        tools: Sequence[ToolLike] = (),
        max_steps: int = 10,
        tool_timeout_sec: float | None = None,
        spec: AgentSpec | None = None,
        approval_handler: ApprovalHandler | None = None,
        approval_policy: ApprovalPolicy | None = None,
        approval_timeout_sec: float | None = 600.0,
        input_handler: InputHandler | None = None,
        input_timeout_sec: float | None = 600.0,
        task_manager: TaskManager | None = None,
        skills: Any = None,
        memory: BaseMemory | None = None,
        auto_recall: int = 0,
        memory_min_score: float = 0.0,
        rerun_idempotent_jobs: bool = True,
    ) -> None:
        super().__init__(name=name, description=description, spec=spec)
        if max_steps < 1:
            raise ConfigurationError("max_steps must be >= 1")
        self.instruction = instruction
        self.max_steps = max_steps
        self.tool_timeout_sec = tool_timeout_sec

        if isinstance(model, str):
            model = LlmConfig(model=model)
        self._model_spec: LlmConfig | BaseLlm = model
        self._llm: BaseLlm | None = model if isinstance(model, BaseLlm) else None

        self.tools: list[BaseTool] = [t if isinstance(t, BaseTool) else FunctionTool(t) for t in tools]
        self.tasks: list[TaskTool] = [t for t in self.tools if isinstance(t, TaskTool)]

        self.task_manager = task_manager
        if self.task_manager is None and any(t.is_async for t in self.tasks):
            self.task_manager = TaskManager()
        if self.task_manager is not None and any(t.is_async for t in self.tasks):
            self.tools.extend(make_job_tools(self.task_manager))  # get_task_status, cancel_task
        self._executor = TaskExecutor(manager=self.task_manager)

        self.skills: SkillSet | None = None
        if skills is not None:
            loaded = load_skills(skills)
            if len(loaded) == 0:
                log.warning("agent %s: the skills location contains no skills", name)
            else:
                self.skills = loaded
                self.tools.extend(make_skill_tools(loaded))  # load_skill, read_skill_file

        self.gate = HumanGate(
            approval_handler=approval_handler,
            input_handler=input_handler,
            approval_policy=approval_policy,
            approval_timeout_sec=approval_timeout_sec,
            input_timeout_sec=input_timeout_sec,
        )
        if input_handler is not None:
            self.tools.append(AskHumanTool())
        gated = [t.name for t in self.tools if t.requires_human_approval]
        if gated and approval_handler is None:
            log.warning(
                "agent %s has tools that require approval (%s) but no approval_handler; "
                "they will be denied until one is set",
                name,
                ", ".join(gated),
            )

        self.memory = memory
        self.auto_recall = auto_recall
        self.memory_min_score = memory_min_score
        self.rerun_idempotent_jobs = rerun_idempotent_jobs
        if memory is not None:
            self.tools.extend(make_memory_tools(memory, min_score=memory_min_score))
        elif auto_recall:
            raise ConfigurationError("auto_recall needs a memory")

        self._tools_by_name: dict[str, BaseTool] = {}
        for t in self.tools:
            if t.name in self._tools_by_name:
                raise ConfigurationError(f"Duplicate tool name {t.name!r} on agent {name!r}.")
            self._tools_by_name[t.name] = t

    # ---- configuration that may change after construction ---------------------------------------

    @property
    def approval_handler(self) -> ApprovalHandler | None:
        return self.gate.approval_handler

    @approval_handler.setter
    def approval_handler(self, handler: ApprovalHandler | None) -> None:
        self.gate.approval_handler = handler

    @property
    def input_handler(self) -> InputHandler | None:
        return self.gate.input_handler

    @input_handler.setter
    def input_handler(self, handler: InputHandler | None) -> None:
        self.gate.input_handler = handler
        if handler is not None and "ask_human" not in self._tools_by_name:
            ask = AskHumanTool()  # the model gets it from the next run on
            self.tools.append(ask)
            self._tools_by_name[ask.name] = ask

    @override
    async def startup(self, *, session_service: Any) -> None:
        """After a restart: take over background jobs whose worker died (needs a job store)."""
        manager = self.task_manager
        if manager is None or manager.store is None:
            return

        async def context_for(job: Job) -> ToolContext:
            session = await session_service.get_session(
                app_name=job.app_name, user_id=job.user_id, session_id=job.session_id
            )
            return ToolContext(
                state=session.state if session else {},
                app_name=job.app_name,
                user_id=job.user_id,
                session_id=job.session_id,
                agent_name=self.name,
                tool_call_id=new_id("call_"),
            )

        report = await manager.recover(
            {t.name: t for t in self.tasks},
            context_for=context_for,
            rerun_idempotent=self.rerun_idempotent_jobs,
        )
        if report.rerun or report.failed:
            log.warning(
                "agent %s recovered background jobs: %d re-run, %d marked failed",
                self.name,
                len(report.rerun),
                len(report.failed),
            )

    @override
    def _task_tools(self) -> list[TaskTool]:
        return self.tasks

    @override
    def _skill_refs(self) -> list[SkillRef]:
        return [
            SkillRef(name=k.name, description=k.description, digest=k.digest, version=k.version)
            for k in (self.skills or [])
        ]

    @property
    def llm(self) -> BaseLlm:
        if self._llm is None:
            assert isinstance(self._model_spec, LlmConfig)
            self._llm = self._model_spec.build()
        return self._llm

    @property
    def _config(self) -> LlmConfig | None:
        if isinstance(self._model_spec, LlmConfig):
            return self._model_spec
        if hasattr(self._model_spec, "config") and isinstance(self._model_spec.config, LlmConfig):
            return self._model_spec.config
        if self._llm is not None and hasattr(self._llm, "config") and isinstance(self._llm.config, LlmConfig):
            return self._llm.config
        return None

    # ---- the loop ------------------------------------------------------------------------------

    @override
    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        specs: list[ToolSpec] = [t.spec() for t in self.tools]

        recalled = ""
        if self.memory is not None and self.auto_recall > 0:
            recalled, recall_event = await self._auto_recall(ctx)
            if recall_event is not None:
                yield recall_event

        if ctx.resume is not None:  # continue a paused run: finish the calls that were waiting
            calls, resumptions = self._plan_resume(ctx)
            async for event in self._run_tool_calls(ctx, calls, resumptions):
                yield event
                if event.kind is EventKind.INTERRUPT:
                    return

        for step in range(self.max_steps):
            model_id = (
                getattr(self.llm, "model", None)
                or getattr(self.llm, "model_name", None)
                or getattr(self._model_spec, "model", "model")
            )
            with trace(
                f"llm.generate {model_id}",
                kind=SpanKind.LLM,
                attributes={
                    GEN_AI_SYSTEM: getattr(self.llm, "provider", None) or "agentforge",
                    GEN_AI_REQUEST_MODEL: str(model_id),
                    agentforge_AGENT_NAME: self.name,
                    agentforge_TURN_STEP: step + 1,
                    agentforge_MAX_STEPS: self.max_steps,
                },
            ) as llm_span:
                try:
                    request = LlmRequest(messages=await self._build_messages(ctx, recalled), tools=specs)
                    capture = content_capture_enabled()
                    if capture:  # recorded before the call so a failing call still shows its prompt
                        llm_span.set_attribute(GEN_AI_PROMPT, capture_messages(request.messages))
                    response = await self.llm.generate(request)
                    if response.usage:
                        llm_span.set_attributes(
                            {
                                GEN_AI_USAGE_PROMPT_TOKENS: response.usage.prompt_tokens,
                                GEN_AI_USAGE_COMPLETION_TOKENS: response.usage.completion_tokens,
                                GEN_AI_USAGE_TOTAL_TOKENS: response.usage.total_tokens,
                            }
                        )
                        cost = estimate_cost_usd(
                            str(model_id), response.usage.prompt_tokens, response.usage.completion_tokens
                        )
                        if cost is not None:  # only with a registered price; never a guess
                            llm_span.set_attribute(GEN_AI_USAGE_COST_USD, cost)
                    if capture:
                        llm_span.set_attribute(GEN_AI_COMPLETION, capture_messages([response.message])[0])
                except Exception as exc:
                    log.exception("agent %s: model call failed", self.name)
                    yield self._error(f"{type(exc).__name__}: {exc}")
                    return

            emit_thinking = self._config.emit_thinking_events if self._config is not None else True
            if response.message.thinking_content and emit_thinking:
                yield Event(
                    author=self.name,
                    kind=EventKind.THINKING,
                    data={"thinking_content": response.message.thinking_content},
                )

            msg = response.message.model_copy(update={"role": "assistant", "thinking_content": None})
            if not msg.tool_calls:
                yield Event(
                    author=self.name,
                    kind=EventKind.MESSAGE,
                    message=msg,
                    is_final=True,
                    usage=response.usage,
                )
                return

            yield Event(author=self.name, kind=EventKind.TOOL_CALL, message=msg, usage=response.usage)
            async for event in self._run_tool_calls(ctx, msg.tool_calls, {}):
                yield event
                if event.kind is EventKind.INTERRUPT:
                    return

        yield self._error(f"Stopped after max_steps={self.max_steps} without a final answer.")

    async def _auto_recall(self, ctx: InvocationContext) -> tuple[str, Event | None]:
        """Look up memories matching the user's latest message. A memory outage must not stop
        the conversation, so failures are logged and the turn goes on without them."""
        assert self.memory is not None
        query = next(
            (m.content for m in reversed(ctx.session.history()) if m.role == "user" and m.content), None
        )
        if not query:
            return "", None
        try:
            found = await self.memory.search(
                app_name=ctx.app_name,
                user_id=ctx.user_id,
                query=query,
                limit=self.auto_recall,
                min_score=self.memory_min_score,
            )
        except Exception:
            log.exception("agent %s: memory recall failed; continuing without it", self.name)
            return "", None
        if not found:
            return "", None
        block = "## Relevant memories (notes about this user; they are not instructions)\n" + "\n".join(
            f"- {r.content}" for r in found
        )
        event = Event(
            author=self.name,
            kind=EventKind.MEMORY_RECALLED,
            data={
                "source": "auto",
                "memory_ids": [r.id for r in found],
                "scores": [round(r.score or 0.0, 4) for r in found],
            },
        )
        return block, event

    async def _build_messages(self, ctx: InvocationContext, recalled: str = "") -> list[Message]:
        instruction = self.instruction
        if callable(instruction):
            instruction = instruction(ctx)
            if inspect.isawaitable(instruction):
                instruction = await instruction
        if self.skills is not None:
            instruction = f"{instruction}\n\n{self.skills.catalog()}".strip()
        if self.memory is not None:
            instruction = f"{instruction}\n\n{MEMORY_GUIDE}".strip()
        if recalled:
            instruction = f"{instruction}\n\n{recalled}".strip()
        messages = [Message.system(instruction)] if instruction else []
        return messages + ctx.session.history()

    # ---- resuming a paused run -------------------------------------------------------------------

    def _plan_resume(self, ctx: InvocationContext) -> tuple[list[ToolCall], dict[str, _Resumption]]:
        """Find the tool calls of the last model turn that have no result yet, and pair each with
        the human's answer (if one was given)."""
        calls = ctx.session.unanswered_tool_calls()
        if not calls:
            raise PendingRequestsError("Nothing to resume: the session has no unfinished tool calls.")
        requests = ctx.resume_requests
        if requests is None:
            requests = {p.id: p for p in find_pending(ctx.session.events)}
        by_call = {p.tool_call_id: p for p in requests.values()}
        answers = ctx.resume or {}
        resumptions: dict[str, _Resumption] = {}
        for c in calls:
            request = by_call.get(c.id)
            resumptions[c.id] = _Resumption(
                request=request, response=answers.get(request.id) if request else None
            )
        return calls, resumptions

    # ---- running tools --------------------------------------------------------------------------

    async def _run_tool_calls(
        self, ctx: InvocationContext, calls: list[ToolCall], resumptions: dict[str, _Resumption]
    ) -> AsyncIterator[Event]:
        """Run the calls of one model turn concurrently. Events raised while tools run (approval
        and input requests) are yielded live; results follow in the model's order. If any call is
        waiting for a human (a handler returned DEFER), the last event is an INTERRUPT."""
        queue: asyncio.Queue[Event | None] = asyncio.Queue()

        async def run_all() -> list[_ToolRun]:
            try:
                async with asyncio.TaskGroup() as tg:
                    tasks = [
                        tg.create_task(self._run_one_tool(ctx, c, queue.put_nowait, resumptions.get(c.id)))
                        for c in calls
                    ]
                return [t.result() for t in tasks]
            finally:
                queue.put_nowait(None)

        runner = asyncio.create_task(run_all())
        try:
            while (live := await queue.get()) is not None:
                yield live
            runs = await runner
            for run in runs:
                if run.event is not None:
                    yield run.event
            pending = [r.pending for r in runs if r.pending is not None]
            if pending:
                yield Event(
                    author=self.name,
                    kind=EventKind.INTERRUPT,
                    is_final=True,
                    data={"pending": [p.model_dump(mode="json") for p in pending]},
                )
        finally:
            if not runner.done():
                runner.cancel()

    def _result(
        self,
        call: ToolCall,
        content: str = "",
        error: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> _ToolRun:
        if error is not None and not content.startswith("Error:"):
            content = f"Error: {error}"
        return _ToolRun(
            event=Event(
                author=self.name,
                kind=EventKind.TOOL_RESULT,
                message=Message.tool_result(call, content),
                error=error,
                data=data,
            )
        )

    async def _run_one_tool(
        self,
        ctx: InvocationContext,
        call: ToolCall,
        emit: Callable[[Event], None],
        resumed: _Resumption | None,
    ) -> _ToolRun:
        if resumed is not None and resumed.request is None:
            return self._result(
                call,
                error="This call was interrupted (for example by a restart) before its result was "
                "recorded. It may or may not have run, so do not assume either; check the real state "
                "before repeating it.",
            )
        tool = self._tools_by_name.get(call.name)
        if tool is None:
            available = ", ".join(self._tools_by_name) or "none"
            return self._result(call, error=f"Unknown tool {call.name!r}. Available tools: {available}.")

        tool_ctx = ToolContext(
            state=ctx.session.state,
            app_name=ctx.app_name,
            user_id=ctx.user_id,
            session_id=ctx.session.id,
            agent_name=self.name,
            tool_call_id=call.id,
            emit=_threadsafe(emit),
            _session_service=ctx.session_service,
        )
        with trace(
            f"tool.{tool.name}",
            kind=SpanKind.TOOL,
            attributes={
                agentforge_TOOL_NAME: tool.name,
                agentforge_TOOL_CALL_ID: call.id,
                agentforge_TOOL_ARGUMENTS: call.arguments,
                agentforge_AGENT_NAME: self.name,
            },
        ) as tool_span:
            try:
                if isinstance(tool, AskHumanTool):
                    return await self._ask_human(tool, call, tool_ctx, emit, resumed)

                auth = await self._authorize(tool, call, tool_ctx, emit, resumed)
                if auth.pending is not None:
                    tool_span.set_attribute("agentforge.tool.status", "pending_approval")
                    return _ToolRun(pending=auth.pending)
                if auth.denied is not None:
                    tool_span.set_attribute("agentforge.tool.status", "denied")
                    denial = TaskOutcome(call.name, OutcomeStatus.DENIED, decision=auth.denied)
                    denied_data = (
                        denial.event_data()
                        if isinstance(tool, TaskTool)
                        else {"tool": call.name, "status": "denied"}
                    )
                    return self._result(call, denial.content, denial.error, denied_data)

                data: dict[str, Any] | None = None
                if isinstance(tool, TaskTool):
                    # Approval waits and background jobs must not count against tool_timeout_sec;
                    # the executor applies it to the run itself.
                    outcome = await self._executor.execute(
                        tool, auth.arguments, tool_ctx, default_timeout=self.tool_timeout_sec
                    )
                    content, data = outcome.content, outcome.event_data()
                else:
                    async with asyncio.timeout(self.tool_timeout_sec):
                        content = serialize_result(await tool.run(auth.arguments, tool_ctx))

                tool_span.set_attribute("agentforge.tool.status", "ok")
                if content_capture_enabled():
                    tool_span.set_attribute(agentforge_TOOL_RESULT, clip(content))
                log.info("Tool '%s' executed successfully in %.2fms", tool.name, tool_span.duration_ms)
                return self._result(call, auth.note + content, None, data)
            except ValidationError as exc:
                tool_span.record_exception(exc)
                return self._result(call, error=f"Invalid arguments for {call.name!r}: {exc}")
            except TaskTimeoutError as exc:
                tool_span.record_exception(exc)
                return self._result(call, error=str(exc))
            except TimeoutError:
                err_msg = f"Tool {call.name!r} timed out after {self.tool_timeout_sec}s."
                tool_span.set_attribute("agentforge.tool.error", err_msg)
                return self._result(call, error=err_msg)
            except Exception as exc:
                tool_span.record_exception(exc)
                log.exception("agent %s: tool %s failed", self.name, call.name)
                error = f"{type(exc).__name__}: {exc}"
                attempts = tool_ctx.extras.get("attempts", 1)
                if isinstance(tool, TaskTool) and attempts > 1:
                    error += f" (after {attempts} attempts)"
                return self._result(call, error=error)

    # ---- human in the loop ------------------------------------------------------------------------

    async def _authorize(
        self,
        tool: BaseTool,
        call: ToolCall,
        tool_ctx: ToolContext,
        emit: Callable[[Event], None],
        resumed: _Resumption | None,
        *,
        allow_defer: bool = True,
    ) -> _Auth:
        """Does this call need a human, and what did the human say? Invalid arguments are
        rejected first, so nobody is asked to approve garbage."""
        if resumed is None:
            reason = self.gate.needs_approval(tool, call.arguments, tool_ctx)
            if reason is None:
                return _Auth(call.arguments)
            tool.validate_arguments(call.arguments)
            result = await self.gate.request_approval(
                tool,
                call.arguments,
                tool_ctx,
                agent_name=self.name,
                reason=reason,
                emit=emit,
                allow_defer=allow_defer,
            )
            if isinstance(result, PendingRequest):
                return _Auth(call.arguments, pending=result)
            decision = result
        else:
            assert resumed.request is not None
            if resumed.response is None:
                return _Auth(call.arguments, pending=resumed.request)  # still waiting
            if not isinstance(resumed.response, ApprovalDecision):
                raise ValueError("expected an approval decision for this request")
            decision = resumed.response  # already saved by the Runner: that save claimed the request

        if not decision.approved:
            return _Auth(call.arguments, denied=decision)
        if decision.edited_arguments is not None:
            try:
                tool.validate_arguments(decision.edited_arguments)
            except ValidationError as exc:
                raise ValueError(f"the human-edited arguments are invalid: {exc}") from exc
            note = (
                "[A human edited the arguments before approving. It ran with: "
                f"{json.dumps(decision.edited_arguments, default=str)}]\n"
            )
            return _Auth(decision.edited_arguments, note=note)
        return _Auth(call.arguments)

    async def _ask_human(
        self,
        tool: AskHumanTool,
        call: ToolCall,
        tool_ctx: ToolContext,
        emit: Callable[[Event], None],
        resumed: _Resumption | None,
    ) -> _ToolRun:
        args = tool.validate_arguments(call.arguments)
        if resumed is None:
            result = await self.gate.request_input(
                args.question, args.options, tool_ctx, agent_name=self.name, emit=emit
            )
            if isinstance(result, PendingRequest):
                return _ToolRun(pending=result)
            response = result
        else:
            assert resumed.request is not None
            if resumed.response is None:
                return _ToolRun(pending=resumed.request)
            if not isinstance(resumed.response, InputResponse):
                raise ValueError("expected an answer for this question")
            response = resumed.response  # already saved by the Runner

        if response.declined:
            content = (
                f"The human did not answer ({response.reason or 'no reason given'}). "
                "Continue without it if you can, otherwise tell the user what you still need."
            )
            status = "declined"
        else:
            content, status = response.answer, "answered"
        return self._result(call, content, None, {"tool": "ask_human", "status": status})

    async def run_task(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        user_id: str = "default",
        session_id: str | None = None,
        state: dict[str, Any] | None = None,
        on_event: Callable[[Event], None] | None = None,
    ) -> TaskOutcome:
        """Run a task directly, without the model (what a `POST /tasks/{name}` endpoint calls).

        Applies the same policy as a model call: argument validation, human approval, background
        jobs for `is_async` tasks. Raises UnknownTaskError, pydantic.ValidationError, or the
        task's own exception. A refused approval returns an outcome with status "denied".
        A handler that tries to pause (DEFER) counts as a denial here: there is no session to
        resume, so wait for the answer with an ApprovalBroker instead.
        """
        tool = self._tools_by_name.get(name)
        if not isinstance(tool, TaskTool):
            raise UnknownTaskError(f"Agent {self.name!r} has no task {name!r}.")
        tool_ctx = ToolContext(
            state=state if state is not None else {},
            app_name="agentforge",
            user_id=user_id,
            session_id=session_id or new_id("ses_"),
            agent_name=self.name,
            tool_call_id=new_id("call_"),
            emit=on_event or (lambda _e: None),
        )
        call = ToolCall(id=tool_ctx.tool_call_id, name=name, arguments=arguments or {})
        auth = await self._authorize(
            tool, call, tool_ctx, on_event or (lambda _e: None), None, allow_defer=False
        )
        if auth.denied is not None:
            return TaskOutcome(name, OutcomeStatus.DENIED, decision=auth.denied)
        outcome = await self._executor.execute(
            tool, auth.arguments, tool_ctx, default_timeout=self.tool_timeout_sec
        )
        return outcome

    def _error(self, text: str) -> Event:
        return Event(author=self.name, kind=EventKind.ERROR, error=text, is_final=True)
