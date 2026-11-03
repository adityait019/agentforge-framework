from datetime import UTC, datetime
from typing import Any

from agentforge._ids import new_id
from agentforge.errors import SessionError
from agentforge.events import Event
from agentforge.sessions.base import BaseSessionService, Session, SessionSummary


class InMemorySessionService(BaseSessionService):
    """Process-local store. Fine for development and tests; lost on restart."""

    def __init__(self) -> None:
        self._sessions: dict[tuple[str, str, str], Session] = {}

    async def create_session(
        self,
        *,
        app_name: str,
        user_id: str,
        session_id: str | None = None,
        state: dict[str, Any] | None = None,
    ) -> Session:
        sid = session_id or new_id("ses_")
        key = (app_name, user_id, sid)
        if key in self._sessions:
            raise SessionError(f"Session {sid!r} already exists for user {user_id!r}.")
        session = Session(id=sid, app_name=app_name, user_id=user_id, state=dict(state or {}))
        self._sessions[key] = session
        return session

    async def get_session(self, *, app_name: str, user_id: str, session_id: str) -> Session | None:
        return self._sessions.get((app_name, user_id, session_id))

    async def append_event(self, session: Session, event: Event) -> None:
        session.events.append(event)
        session.updated_at = datetime.now(UTC)

    async def delete_session(self, *, app_name: str, user_id: str, session_id: str) -> None:
        self._sessions.pop((app_name, user_id, session_id), None)

    async def list_sessions(
        self, *, app_name: str, user_id: str, limit: int = 50
    ) -> list[SessionSummary]:
        mine = [s for (a, u, _), s in self._sessions.items() if a == app_name and u == user_id]
        mine.sort(key=lambda s: s.updated_at, reverse=True)
        return [
            SessionSummary(
                session_id=s.id, created_at=s.created_at, updated_at=s.updated_at, events=len(s.events)
            )
            for s in mine[:limit]
        ]
