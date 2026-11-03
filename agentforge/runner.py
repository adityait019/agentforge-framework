"""Runner: owns the session lifecycle and drives an agent for one user turn."""
import asyncio
import logging
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field

from agentforge._ids import new_id
from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.audit import AuditLog
from agentforge.errors import (
    AgentRunError,
    ConfigurationError,
    PendingRequestsError,
    SessionError,
    UnknownRequestError,
)
from agentforge.events import Event, EventKind
from agentforge.hitl import (
    ApprovalDecision,
    InputResponse,
    PendingRequest,
    decision_event,
    find_pending,
    input_response_event,
)
from agentforge.models.base import Message, Usage
from agentforge.sessions import BaseSessionService, InMemorySessionService, Session

log = logging.getLogger("agentforge")

type HumanAnswer = ApprovalDecision | InputResponse | bool | str
"""What you may pass to `resume()` per request: a decision/response object, or a shortcut:
`True`/`False` approves/denies an approval request; a string answers an `ask_human` question."""


@dataclass
class RunResult:
    text: str
    session_id: str
    events: list[Event] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    interrupted: bool = False  # paused: humans must answer `pending` before the run can continue
    pending: list[PendingRequest] = field(default_factory=list)

    def __str__(self) -> str:
        return self.text


class Runner:
    """
    Note: one session should have at most one run in flight at a time. Concurrent runs on the
    same session interleave their events.
    """

    def __init__(
        self,
        agent: BaseAgent,
        *,
        app_name: str = "agentforge",
        session_service: BaseSessionService | None = None,
        validate_config: bool = True,
        audit_log: AuditLog | None = None,
        audit_failure: str = "raise",
    ) -> None:
        """`validate_config`: before the first run, check the env vars/secrets/files declared in
        the agent's spec and raise ConfigurationError (not AgentRunError) if any are missing.

        `audit_log`: record every event (see agentforge.audit). `audit_failure="raise"` stops the run
        if the audit cannot be written (the safe choice); "log" logs the failure and carries on.
        The audit is written as events stream by, not before a tool acts, so it is a faithful
        record, not a write-ahead gate."""
        self.agent = agent
        self.app_name = app_name
        self.session_service = session_service or InMemorySessionService()
        self._validate_config = validate_config
        self._config_ok = False
        self._started = False
        self.audit_log = audit_log
        if audit_failure not in ("raise", "log"):
            raise ConfigurationError("audit_failure must be 'raise' or 'log'")
        self._audit_failure = audit_failure

    async def _ensure_started(self) -> None:
        if self._validate_config and not self._config_ok:
            self.agent.validate_config()
            self._config_ok = True  # only cached on success, so fixing the env and retrying works
        if not self._started:
            await self.agent.startup(session_service=self.session_service)
            self._started = True

    async def _record(self, session: Session, event: Event) -> None:
        """Store the event in the session, then in the audit log."""
        await self.session_service.append_event(session, event)
        if self.audit_log is None:
            return
        try:
            await self.audit_log.record(
                app_name=self.app_name, user_id=session.user_id, session_id=session.id, event=event
            )
        except Exception:
            if self._audit_failure == "raise":
                raise
            log.exception("audit log write failed for event %s", event.id)

    # ---- new turn ----------------------------------------------------------------------------

    async def run_stream(
        self, message: str, *, user_id: str = "default", session_id: str | None = None
    ) -> AsyncIterator[Event]:
        await self._ensure_started()
        svc = self.session_service
        session = None
        if session_id is not None:
            session = await svc.get_session(
                app_name=self.app_name, user_id=user_id, session_id=session_id
            )
        if session is None:
            session = await svc.create_session(
                app_name=self.app_name, user_id=user_id, session_id=session_id
            )

        waiting = find_pending(session.events)
        if waiting:
            raise PendingRequestsError(
                f"Session {session.id!r} is waiting for a human on {len(waiting)} request(s): "
                + "; ".join(f"{p.id} ({p.summary})" for p in waiting)
                + ". Answer them with resume() before sending a new message."
            )
        if session.unanswered_tool_calls():
            raise PendingRequestsError(
                f"Session {session.id!r} has a turn that was cut off before its tool results were "
                "recorded (a crash or restart). Call resume({}) to close it, then send your message."
            )

        from agentforge.logging import log_context
        from agentforge.tracing import (
            agentforge_AGENT_NAME,
            agentforge_SESSION_ID,
            agentforge_USER_ID,
            SpanKind,
            trace,
        )

        with log_context(session_id=session.id, user_id=user_id, agent_name=self.agent.name):
            with trace(
                f"agent.run {self.agent.name}",
                kind=SpanKind.AGENT,
                attributes={
                    agentforge_SESSION_ID: session.id,
                    agentforge_USER_ID: user_id,
                    agentforge_AGENT_NAME: self.agent.name,
                    "agentforge.input": message[:200],
                },
            ) as span:
                log.info("Agent '%s' started turn for session '%s'", self.agent.name, session.id)
                await self._record(
                    session, Event(author="user", kind=EventKind.MESSAGE, message=Message.user(message))
                )
                ctx = InvocationContext(
                    app_name=self.app_name, user_id=user_id, session=session, session_service=svc
                )
                total_events = 0
                async for event in self._drive(session, ctx):
                    total_events += 1
                    yield event

                log.info(
                    "Agent '%s' completed turn for session '%s' in %.2fms (%d events)",
                    self.agent.name,
                    session.id,
                    span.duration_ms,
                    total_events,
                )

    async def run(
        self, message: str, *, user_id: str = "default", session_id: str | None = None
    ) -> RunResult:
        session_id = session_id or new_id("ses_")
        events = [e async for e in self.run_stream(message, user_id=user_id, session_id=session_id)]
        return self._result(events, session_id)

    def run_sync(
        self, message: str, *, user_id: str = "default", session_id: str | None = None
    ) -> RunResult:
        return asyncio.run(self.run(message, user_id=user_id, session_id=session_id))

    # ---- human in the loop: pending requests and resuming a paused run -----------------------------

    async def pending(self, *, user_id: str = "default", session_id: str) -> list[PendingRequest]:
        """Requests in this session still waiting for a human (empty if none)."""
        session = await self.session_service.get_session(
            app_name=self.app_name, user_id=user_id, session_id=session_id
        )
        return find_pending(session.events) if session else []

    async def needs_recovery(self, *, user_id: str = "default", session_id: str) -> bool:
        """True if the last turn was cut off (crash/restart) with no human involved: tool calls with
        no result and no pending request. `resume({})` closes the turn and lets the model continue."""
        session = await self.session_service.get_session(
            app_name=self.app_name, user_id=user_id, session_id=session_id
        )
        return bool(session and session.unanswered_tool_calls() and not find_pending(session.events))

    async def resume_stream(
        self,
        responses: Mapping[str, HumanAnswer],
        *,
        session_id: str,
        user_id: str = "default",
    ) -> AsyncIterator[Event]:
        """Answer pending requests (by request id) and continue the paused run.

        You may answer only some of them: the answered calls run, the rest stay pending and the
        run pauses again. Works from a different process or Runner instance as long as it shares
        the session store, because pending state is derived from the stored events.

        Each answer is saved BEFORE its tool runs, and that save claims the request: if two
        servers resume the same request at once, exactly one saves it (the other gets
        SessionConflictError) and the tool runs exactly once. A crash after the save but before
        the tool finishes leaves the call with an unknown outcome: `resume({})` then tells the
        model so, instead of running it again. Call `resume({})` with no pending requests to close
        a turn that was cut off.
        """
        await self._ensure_started()
        session = await self.session_service.get_session(
            app_name=self.app_name, user_id=user_id, session_id=session_id
        )
        if session is None:
            raise SessionError(f"No session {session_id!r} for user {user_id!r}.")
        waiting = {p.id: p for p in find_pending(session.events)}
        if not waiting and not session.unanswered_tool_calls():
            raise PendingRequestsError(f"Session {session_id!r} is not waiting for any human.")

        answers: dict[str, ApprovalDecision | InputResponse] = {}
        for request_id, raw in responses.items():
            request = waiting.get(request_id)
            if request is None:
                raise UnknownRequestError(
                    f"No pending request {request_id!r}. Pending: {', '.join(waiting) or 'none'}."
                )
            answers[request_id] = _normalize(request, raw)

        from agentforge.logging import log_context
        from agentforge.tracing import (
            agentforge_AGENT_NAME,
            agentforge_SESSION_ID,
            agentforge_USER_ID,
            SpanKind,
            trace,
        )

        with log_context(session_id=session.id, user_id=user_id, agent_name=self.agent.name):
            with trace(
                f"agent.resume {self.agent.name}",
                kind=SpanKind.AGENT,
                attributes={
                    agentforge_SESSION_ID: session.id,
                    agentforge_USER_ID: user_id,
                    agentforge_AGENT_NAME: self.agent.name,
                    "agentforge.resumed_requests": list(answers.keys()),
                },
            ) as span:
                log.info(
                    "Agent '%s' resuming session '%s' with %d answer(s)",
                    self.agent.name,
                    session.id,
                    len(answers),
                )
                for request_id, answer in answers.items():
                    request = waiting[request_id]
                    event = (
                        decision_event(self.agent.name, request_id, request.tool, answer)
                        if isinstance(answer, ApprovalDecision)
                        else input_response_event(self.agent.name, request_id, answer)
                    )
                    await self._record(session, event)
                    yield event

                ctx = InvocationContext(
                    app_name=self.app_name,
                    user_id=user_id,
                    session=session,
                    session_service=self.session_service,
                    resume=answers,
                    resume_requests=waiting,
                )
                async for event in self._drive(session, ctx):
                    yield event

                log.info(
                    "Agent '%s' finished resume for session '%s' in %.2fms",
                    self.agent.name,
                    session.id,
                    span.duration_ms,
                )

    async def resume(
        self,
        responses: Mapping[str, HumanAnswer],
        *,
        session_id: str,
        user_id: str = "default",
    ) -> RunResult:
        events = [
            e
            async for e in self.resume_stream(responses, session_id=session_id, user_id=user_id)
        ]
        return self._result(events, session_id)

    # ---- internals ---------------------------------------------------------------------------------

    async def _drive(self, session: Session, ctx: InvocationContext) -> AsyncIterator[Event]:
        async for event in self.agent.run_async(ctx):
            await self._record(session, event)
            yield event

    @staticmethod
    def _result(events: list[Event], session_id: str) -> RunResult:
        usage = Usage()
        for e in events:
            if e.usage:
                usage = usage + e.usage
        last = events[-1] if events else None
        if last is None or last.kind is EventKind.ERROR:
            raise AgentRunError(
                last.error if last and last.error else "Run produced no events.", events
            )
        if last.kind is EventKind.INTERRUPT:
            pending = [PendingRequest.model_validate(p) for p in (last.data or {}).get("pending", [])]
            return RunResult(
                text="", session_id=session_id, events=events, usage=usage,
                interrupted=True, pending=pending,
            )
        return RunResult(text=last.text, session_id=session_id, events=events, usage=usage)


def _normalize(request: PendingRequest, raw: HumanAnswer) -> ApprovalDecision | InputResponse:
    if request.kind == "approval":
        if isinstance(raw, ApprovalDecision):
            return raw
        if isinstance(raw, bool):
            return ApprovalDecision(approved=raw)
        raise ConfigurationError(
            f"Request {request.id!r} is an approval: answer with True/False or an ApprovalDecision."
        )
    if isinstance(raw, InputResponse):
        return raw
    if isinstance(raw, str):
        return InputResponse(answer=raw)
    raise ConfigurationError(
        f"Request {request.id!r} is a question: answer with a string or an InputResponse."
    )
