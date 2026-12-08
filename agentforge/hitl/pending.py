"""Which human requests are still unanswered? Derived purely from stored events, so it works
after a restart and with any session store."""

from collections.abc import Iterable

from agentforge.events import Event, EventKind
from agentforge.hitl.requests import (
    ApprovalDecision,
    ApprovalRequest,
    InputRequest,
    InputResponse,
    PendingRequest,
)


def find_pending(events: Iterable[Event]) -> list[PendingRequest]:
    pending: dict[str, PendingRequest] = {}
    for e in events:
        data = e.data or {}
        match e.kind:
            case EventKind.APPROVAL_REQUEST:
                req = ApprovalRequest.model_validate(data)
                pending[req.id] = PendingRequest.from_approval(req)
            case EventKind.INPUT_REQUEST:
                ireq = InputRequest.model_validate(data)
                pending[ireq.id] = PendingRequest.from_input(ireq)
            case EventKind.APPROVAL_DECISION:
                pending.pop(str(data.get("approval_id")), None)
            case EventKind.INPUT_RESPONSE:
                pending.pop(str(data.get("request_id")), None)
            case _:
                pass
    return list(pending.values())


def decision_event(author: str, request_id: str, tool: str, decision: ApprovalDecision) -> Event:
    """The event that records a human's decision (and, when resuming, claims the request)."""
    return Event(
        author=author,
        kind=EventKind.APPROVAL_DECISION,
        data={"approval_id": request_id, "tool": tool, **decision.model_dump()},
    )


def input_response_event(author: str, request_id: str, response: InputResponse) -> Event:
    return Event(
        author=author,
        kind=EventKind.INPUT_RESPONSE,
        data={"request_id": request_id, **response.model_dump()},
    )
