"""Request-answering routes.

POST /v1/sessions/{session_id}/requests/{request_id}
    — the session owner answers their own question or approval.

POST /v1/users/{user_id}/sessions/{session_id}/requests/{request_id}
    — an approver answers a request in someone else's session.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from agentforge._ids import new_id
from agentforge.hitl import find_pending
from agentforge.hitl.requests import ApprovalDecision, InputResponse
from agentforge.runner import Runner
from agentforge.server.auth import Principal
from agentforge.server.models import AnswerRequestBody

log = logging.getLogger("agentforge.server")


def _build_answer(
    body: AnswerRequestBody,
    kind: str,
    decided_by: str,
) -> ApprovalDecision | InputResponse:
    if kind == "approval":
        if body.approved is None:
            raise HTTPException(status_code=422, detail="'approved' is required for an approval request.")
        return ApprovalDecision(
            approved=body.approved,
            reason=body.reason,
            decided_by=decided_by,
            edited_arguments=body.edited_arguments,
        )
    else:  # input
        if body.answer is None and not body.declined:
            raise HTTPException(status_code=422, detail="'answer' or 'declined' is required for a question.")
        return InputResponse(
            answer=body.answer or "",
            declined=body.declined or False,
            reason=body.reason,
            answered_by=decided_by,
        )


def make_requests_router(
    runner: Runner,
    get_principal: Any,
    run_sem: asyncio.Semaphore,
    expose_error_details: bool,
    owner_may_approve: bool,
) -> APIRouter:
    router = APIRouter(tags=["requests"])

    # ---- user answers their own request -------------------------------------------------------

    @router.post(
        "/v1/sessions/{session_id}/requests/{request_id}",
        summary="Answer a pending request in your session",
    )
    async def answer_own_request(
        session_id: str,
        request_id: str,
        body: AnswerRequestBody,
        principal: Principal = Depends(get_principal),
    ) -> Any:
        session = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=principal.user_id, session_id=session_id
        )
        if session is None or session.user_id != principal.user_id:
            raise HTTPException(status_code=404, detail="Session not found.")

        pending = {p.id: p for p in find_pending(session.events)}
        pr = pending.get(request_id)
        if pr is None:
            raise HTTPException(status_code=404, detail="Pending request not found.")

        # Owners can only answer their own *questions*, not approvals (unless owner_may_approve=True).
        if pr.kind == "approval" and not owner_may_approve and not principal.is_approver:
            raise HTTPException(
                status_code=403,
                detail="Approvals must be answered by an approver. "
                       "Set ServerConfig(owner_may_approve=True) to allow the owner to approve.",
            )

        answer = _build_answer(body, pr.kind, decided_by=principal.user_id)
        try:
            async with run_sem:
                await runner.resume({request_id: answer}, session_id=session_id, user_id=principal.user_id)
            return {"status": "ok", "request_id": request_id}
        except Exception as exc:
            log.exception("answer request error")
            raise HTTPException(
                status_code=500,
                detail=str(exc) if expose_error_details else "Internal server error.",
            ) from exc

    # ---- approver answers another user's request ----------------------------------------------

    @router.post(
        "/v1/users/{target_user_id}/sessions/{session_id}/requests/{request_id}",
        summary="Approver answers a request in another user's session",
    )
    async def answer_other_request(
        target_user_id: str,
        session_id: str,
        request_id: str,
        body: AnswerRequestBody,
        principal: Principal = Depends(get_principal),
    ) -> Any:
        if not principal.is_approver:
            # 404, not 403: approvers and user IDs cannot be enumerated
            raise HTTPException(status_code=404, detail="Not found.")

        session = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=target_user_id, session_id=session_id
        )
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found.")

        pending = {p.id: p for p in find_pending(session.events)}
        pr = pending.get(request_id)
        if pr is None:
            raise HTTPException(status_code=404, detail="Pending request not found.")

        if pr.kind != "approval":
            raise HTTPException(
                status_code=403,
                detail="Questions must be answered by the session owner, not an approver.",
            )

        answer = _build_answer(body, pr.kind, decided_by=principal.user_id)
        try:
            async with run_sem:
                await runner.resume({request_id: answer}, session_id=session_id, user_id=target_user_id)
            return {"status": "ok", "request_id": request_id}
        except Exception as exc:
            log.exception("approver answer error")
            raise HTTPException(
                status_code=500,
                detail=str(exc) if expose_error_details else "Internal server error.",
            ) from exc

    return router
