"""HumanGate: decides when a human is needed, asks, and fails safe."""
import asyncio
import logging
from collections.abc import Callable
from typing import Any

from agentforge.events import Event, EventKind
from agentforge.hitl.handlers import ApprovalHandler, InputHandler
from agentforge.hitl.pending import decision_event, input_response_event
from agentforge.hitl.requests import (
    ApprovalDecision,
    ApprovalRequest,
    Deferred,
    InputRequest,
    InputResponse,
    PendingRequest,
)
from agentforge.tools.base import BaseTool, ToolContext
from agentforge.tracing import (
    agentforge_AGENT_NAME,
    agentforge_HITL_CHECKPOINT,
    agentforge_TOOL_NAME,
    SpanKind,
    trace,
)

log = logging.getLogger("agentforge")

type Emit = Callable[[Event], None]
type ApprovalPolicy = Callable[[str, dict[str, Any], ToolContext], bool | str]
"""`policy(tool_name, arguments, ctx)`: True (or a reason string) means approval is required."""


class HumanGate:
    """Approval: fail CLOSED. No handler, a timeout or a crash means "denied".
    Questions: fail SOFT. The model is told no answer came and carries on or tells the user."""

    def __init__(
        self,
        *,
        approval_handler: ApprovalHandler | None = None,
        input_handler: InputHandler | None = None,
        approval_policy: ApprovalPolicy | None = None,
        approval_timeout_sec: float | None = 600.0,
        input_timeout_sec: float | None = 600.0,
    ) -> None:
        self.approval_handler = approval_handler
        self.input_handler = input_handler
        self.approval_policy = approval_policy
        self.approval_timeout_sec = approval_timeout_sec
        self.input_timeout_sec = input_timeout_sec

    def needs_approval(self, tool: BaseTool, arguments: dict[str, Any], ctx: ToolContext) -> str | None:
        """Why this call needs a human, or None if it does not."""
        if tool.requires_human_approval:
            return "the tool is marked as requiring human approval"
        if self.approval_policy is not None:
            try:
                verdict = self.approval_policy(tool.name, arguments, ctx)
            except Exception:
                log.exception("approval_policy failed for %s; requiring approval", tool.name)
                return "the approval policy failed, so approval is required by default"
            if verdict:
                return verdict if isinstance(verdict, str) else "the approval policy requires it"
        return None

    async def request_approval(
        self,
        tool: BaseTool,
        arguments: dict[str, Any],
        ctx: ToolContext,
        *,
        agent_name: str,
        reason: str,
        emit: Emit,
        allow_defer: bool = True,
    ) -> ApprovalDecision | PendingRequest:
        request = ApprovalRequest(
            tool=tool.name,
            description=tool.description,
            arguments=arguments,
            reason=reason,
            agent=agent_name,
            user_id=ctx.user_id,
            session_id=ctx.session_id,
            tool_call_id=ctx.tool_call_id,
            estimated_duration_sec=getattr(tool, "estimated_duration_sec", None),
        )
        with trace(
            f"hitl.approval {tool.name}",
            kind=SpanKind.HITL,
            attributes={
                agentforge_TOOL_NAME: tool.name,
                agentforge_AGENT_NAME: agent_name,
                "agentforge.hitl.reason": reason,
            },
        ) as hitl_span:
            emit(Event(author=agent_name, kind=EventKind.APPROVAL_REQUEST, data=request.model_dump(mode="json")))
            log.info("Approval requested for tool '%s' by agent '%s'", tool.name, agent_name)

            handler = self.approval_handler
            if handler is None:
                decision = ApprovalDecision(
                    approved=False, reason="no approval handler is configured (denied by default)"
                )
            else:
                try:
                    async with asyncio.timeout(self.approval_timeout_sec):
                        raw = await handler(request)
                except TimeoutError:
                    decision = ApprovalDecision(
                        approved=False, reason=f"no decision within {self.approval_timeout_sec}s"
                    )
                except Exception as exc:
                    hitl_span.record_exception(exc)
                    log.exception("approval handler failed for %s", tool.name)
                    decision = ApprovalDecision(
                        approved=False, reason=f"approval handler failed ({type(exc).__name__})"
                    )
                else:
                    if isinstance(raw, Deferred):
                        hitl_span.set_attribute("agentforge.hitl.status", "deferred")
                        if allow_defer:
                            return PendingRequest.from_approval(request)  # run pauses; no decision yet
                        decision = ApprovalDecision(
                            approved=False,
                            reason="deferred approval needs a session: call it through a Runner",
                        )
                    elif isinstance(raw, ApprovalDecision):
                        decision = raw
                    else:
                        decision = ApprovalDecision(approved=bool(raw))

            hitl_span.set_attribute("agentforge.hitl.approved", decision.approved)
            hitl_span.set_attribute("agentforge.hitl.decision", "approved" if decision.approved else "denied")
            log.info(
                "Approval decision for tool '%s': %s (by %s)",
                tool.name,
                "APPROVED" if decision.approved else "DENIED",
                decision.decided_by or "policy",
            )
            self.record_decision(request.id, tool.name, decision, agent_name=agent_name, emit=emit)
            return decision

    def record_decision(
        self, request_id: str, tool_name: str, decision: ApprovalDecision, *, agent_name: str, emit: Emit
    ) -> None:
        emit(decision_event(agent_name, request_id, tool_name, decision))

    async def request_input(
        self,
        question: str,
        options: list[str] | None,
        ctx: ToolContext,
        *,
        agent_name: str,
        emit: Emit,
    ) -> InputResponse | PendingRequest:
        request = InputRequest(
            question=question,
            options=options,
            agent=agent_name,
            user_id=ctx.user_id,
            session_id=ctx.session_id,
            tool_call_id=ctx.tool_call_id,
        )
        emit(Event(author=agent_name, kind=EventKind.INPUT_REQUEST, data=request.model_dump(mode="json")))

        handler = self.input_handler
        if handler is None:
            response = InputResponse(declined=True, reason="no input handler is configured")
        else:
            try:
                async with asyncio.timeout(self.input_timeout_sec):
                    raw = await handler(request)
            except TimeoutError:
                response = InputResponse(declined=True, reason=f"no answer within {self.input_timeout_sec}s")
            except Exception as exc:
                log.exception("input handler failed")
                response = InputResponse(
                    declined=True, reason=f"input handler failed ({type(exc).__name__})"
                )
            else:
                if isinstance(raw, Deferred):
                    return PendingRequest.from_input(request)
                response = raw if isinstance(raw, InputResponse) else InputResponse(answer=str(raw))

        self.record_input_response(request.id, response, agent_name=agent_name, emit=emit)
        return response

    def record_input_response(
        self, request_id: str, response: InputResponse, *, agent_name: str, emit: Emit
    ) -> None:
        emit(input_response_event(agent_name, request_id, response))
