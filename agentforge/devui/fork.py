"""Turn-boundary session forking for the developer console."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Literal

from agentforge._ids import new_id
from agentforge.events import Event, EventKind
from agentforge.hitl import find_pending
from agentforge.sessions.base import BaseSessionService, Session, _unanswered


@dataclass(frozen=True)
class ForkResult:
    """Metadata returned after forking a session."""

    session: Session
    before_index: int
    copied_events: int
    state_mode: str
    state_warning: str | None = None


def _is_settled_prefix(prefix: list[Event]) -> bool:
    """Return True if ``prefix`` has no pending HITL requests or unanswered tool calls."""
    if find_pending(prefix):
        return False
    history = [e.message for e in prefix if e.message is not None]
    return len(_unanswered(history)) == 0


def valid_fork_points(session: Session) -> list[int]:
    """Return valid event slice boundaries ``N`` (``0 <= N <= len(events)``) for forking.

    Valid boundaries are:
    - ``0`` (empty history / before the first user turn),
    - before any user ``MESSAGE`` event,
    - after any ``is_final`` event, and
    - ``len(events)`` (end of session),
    provided the prefix ``events[:N]`` has no pending HITL requests or unanswered tool calls.
    """
    events = session.events
    candidates: set[int] = {0}
    for idx, evt in enumerate(events):
        if evt.kind is EventKind.MESSAGE and evt.message is not None and evt.message.role == "user":
            candidates.add(idx)
        if evt.is_final:
            candidates.add(idx + 1)
    candidates.add(len(events))

    return sorted(idx for idx in candidates if _is_settled_prefix(events[:idx]))


async def fork_session(
    session_service: BaseSessionService,
    *,
    app_name: str,
    user_id: str,
    source_session: Session,
    before_index: int | None = None,
    state_mode: Literal["copy_current", "empty"] | None = None,
    state_override: dict[str, Any] | None = None,
    new_session_id: str | None = None,
) -> ForkResult:
    """Clone ``source_session.events[:cut]`` into a brand-new session.

    Leaves ``source_session`` untouched. Raises ``ValueError`` if ``before_index`` is not
    a settled turn boundary.
    """
    points = valid_fork_points(source_session)
    if before_index is None:
        cut = points[-1] if points else 0
    else:
        if before_index not in points:
            raise ValueError(
                f"before_index={before_index} is not a settled turn boundary. Valid cut points: {points}"
            )
        cut = before_index

    at_end = cut == len(source_session.events)
    has_state = bool(source_session.state)

    warning: str | None = None
    if state_override is not None:
        resolved_state = copy.deepcopy(state_override)
        effective_mode = "override"
    elif state_mode == "copy_current" or (state_mode is None and at_end):
        resolved_state = copy.deepcopy(source_session.state)
        effective_mode = "copy_current"
        if not at_end and has_state:
            warning = "Copied current session.state; mid-history fork state may reflect later turns."
    else:
        resolved_state = {}
        effective_mode = "empty"
        if not at_end and has_state:
            warning = (
                "Mid-history fork reset session.state to empty because per-turn state snapshots "
                "are not recorded."
            )

    created = await session_service.create_session(
        app_name=app_name,
        user_id=user_id,
        session_id=new_session_id,
        state=resolved_state,
    )

    for evt in source_session.events[:cut]:
        cloned = evt.model_copy(deep=True, update={"id": new_id("evt_")})
        await session_service.append_event(created, cloned)

    return ForkResult(
        session=created,
        before_index=cut,
        copied_events=cut,
        state_mode=effective_mode,
        state_warning=warning,
    )
