"""GET /v1/approvals — the approver inbox.

Lists pending approvals across all sessions visible to the store.
Requires the 'approver' role.
`complete: false` when the session store cannot enumerate all users (e.g. Redis in-memory).
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from agentforge.hitl import find_pending
from agentforge.runner import Runner
from agentforge.server.auth import Principal
from agentforge.server.models import ApprovalInboxItem, ApprovalInboxOut


def make_approvals_router(runner: Runner, get_principal: Any) -> APIRouter:
    router = APIRouter(tags=["approvals"])

    @router.get("/v1/approvals", summary="Approver inbox: pending approvals across all users")
    async def list_approvals(
        principal: Principal = Depends(get_principal),
    ) -> ApprovalInboxOut:
        if not principal.is_approver:
            # 404, not 403: role membership must not be probeable
            raise HTTPException(status_code=404, detail="Not found.")

        svc = runner.session_service
        # Try to enumerate sessions; some stores cannot enumerate all users.
        complete = True
        items: list[ApprovalInboxItem] = []
        try:
            # list_sessions only lists *one user's* sessions by design.
            # A production store would have a cross-user approvals view.
            # Here we expose what is in the approval broker if one is attached,
            # or fall back to a best-effort scan.
            from agentforge.hitl.handlers import ApprovalBroker, InputBroker
            agent = runner.agent

            # Try ApprovalBroker if available on the agent
            approval_broker: ApprovalBroker | None = getattr(agent, "_approval_handler", None)
            if not isinstance(approval_broker, ApprovalBroker):
                approval_broker = None

            if approval_broker is not None:
                for req in approval_broker.pending():
                    items.append(ApprovalInboxItem(
                        request_id=req.id,
                        user_id=req.user_id,
                        session_id=req.session_id,
                        tool=req.tool,
                        summary=f"Approve {req.tool}({req.arguments})? {req.reason}",
                        status="waiting",
                        data=req.model_dump(mode="json"),
                    ))
            else:
                # Fall back: incomplete, as we can only see one user's sessions
                complete = False
        except Exception:
            complete = False

        return ApprovalInboxOut(approvals=items, complete=complete)

    return router
