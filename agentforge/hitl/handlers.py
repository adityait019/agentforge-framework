"""Ready-made handlers. A handler is `async def h(request) -> decision | answer | DEFER`.

* answer now, in-process  : auto_approve, auto_deny, console_approval, console_input
* answer from elsewhere   : ApprovalBroker / InputBroker (the run waits; a web UI resolves it)
* answer later (pause)    : pause_for_human (the run stops; `resume()` continues it)
"""

import asyncio
import json
from collections.abc import Awaitable, Callable

from pydantic import BaseModel

from agentforge.hitl.requests import (
    ApprovalDecision,
    ApprovalRequest,
    Deferred,
    InputRequest,
    InputResponse,
)

type ApprovalHandler = Callable[[ApprovalRequest], Awaitable[ApprovalDecision | bool | Deferred]]
type InputHandler = Callable[[InputRequest], Awaitable[InputResponse | str | Deferred]]


async def auto_approve(request: ApprovalRequest) -> ApprovalDecision:
    """Approve everything. For tests and trusted automation only."""
    return ApprovalDecision(approved=True, decided_by="auto_approve")


async def auto_deny(request: ApprovalRequest) -> ApprovalDecision:
    return ApprovalDecision(approved=False, reason="denied by policy", decided_by="auto_deny")


async def pause_for_human(request: ApprovalRequest | InputRequest) -> Deferred:
    """Use for approval_handler and/or input_handler to pause the run instead of waiting.

    The run ends with `result.interrupted == True` and the pending requests; answer them later
    with `runner.resume({...})`, even from another process sharing the session store.
    """
    from agentforge.hitl.requests import DEFER

    return DEFER


async def console_approval(request: ApprovalRequest) -> ApprovalDecision:
    """Ask on the terminal (y/N). Handy for local development."""
    args = json.dumps(request.arguments, default=str)
    prompt = (
        f"\nApproval needed: {request.tool}: {request.description}\n"
        f"  why: {request.reason}\n  arguments: {args}\n  approve? [y/N] "
    )
    answer = await asyncio.to_thread(input, prompt)
    ok = answer.strip().lower() in {"y", "yes"}
    return ApprovalDecision(
        approved=ok, decided_by="console", reason=None if ok else "declined at the console"
    )


async def console_input(request: InputRequest) -> InputResponse:
    """Ask the model's question on the terminal. An empty answer counts as declining."""
    opts = f"\n  options: {', '.join(request.options)}" if request.options else ""
    answer = (await asyncio.to_thread(input, f"\nThe agent asks: {request.question}{opts}\n  > ")).strip()
    if not answer:
        return InputResponse(declined=True, reason="no answer given", answered_by="console")
    return InputResponse(answer=answer, answered_by="console")


class _Broker[Req: BaseModel, Res]:
    """Holds requests whose answer arrives from elsewhere. The run waits at the gate."""

    def __init__(self) -> None:
        self._pending: dict[str, tuple[Req, asyncio.Future[Res]]] = {}

    async def _wait(self, request_id: str, request: Req) -> Res:
        future: asyncio.Future[Res] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (request, future)
        try:
            return await future
        finally:
            self._pending.pop(request_id, None)

    def pending(self, *, user_id: str | None = None) -> list[Req]:
        return [r for r, _ in self._pending.values() if user_id is None or getattr(r, "user_id") == user_id]  # noqa: B009

    def _resolve(self, request_id: str, result: Res) -> bool:
        entry = self._pending.get(request_id)
        if entry is None or entry[1].done():
            return False
        entry[1].set_result(result)
        return True


class ApprovalBroker(_Broker[ApprovalRequest, ApprovalDecision]):
    """Use an instance as `approval_handler` when approvals arrive from somewhere else.

        broker = ApprovalBroker()
        agent.approval_handler = broker
        broker.pending()                                   # what is waiting
        broker.resolve(request_id, True, decided_by="alice")

    Call `resolve` from the event-loop thread. Authenticate approvers in your API layer.
    """

    async def __call__(self, request: ApprovalRequest) -> ApprovalDecision:
        return await self._wait(request.id, request)

    def resolve(
        self,
        approval_id: str,
        approved: bool,
        *,
        reason: str | None = None,
        decided_by: str | None = None,
        edited_arguments: dict[str, object] | None = None,
    ) -> bool:
        """Answer a waiting request. False if it is unknown, already answered or expired."""
        return self._resolve(
            approval_id,
            ApprovalDecision(
                approved=approved,
                reason=reason,
                decided_by=decided_by,
                edited_arguments=edited_arguments,
            ),
        )


class InputBroker(_Broker[InputRequest, InputResponse]):
    """Like ApprovalBroker, for `ask_human` questions."""

    async def __call__(self, request: InputRequest) -> InputResponse:
        return await self._wait(request.id, request)

    def resolve(
        self,
        request_id: str,
        answer: str = "",
        *,
        answered_by: str | None = None,
        declined: bool = False,
        reason: str | None = None,
    ) -> bool:
        return self._resolve(
            request_id,
            InputResponse(answer=answer, declined=declined, reason=reason, answered_by=answered_by),
        )
