from datetime import UTC, datetime
from typing import Any

from agentforge._ids import new_id
from agentforge.errors import SessionConflictError, SessionError
from agentforge.events import Event
from agentforge.sessions.base import BaseSessionService, Session, SessionSummary
from agentforge.sessions.serialize import state_to_json
from agentforge.storage.postgres.db import PostgresDatabase


class PostgresSessionService(BaseSessionService):
    """Durable sessions. Every event is its own row; state is stored with each append.

    Two runs appending to the same session position collide on the (session, seq) primary key:
    the second gets SessionConflictError instead of silently interleaving.
    """

    def __init__(self, db: PostgresDatabase) -> None:
        self._pool = db.pool

    async def create_session(
        self,
        *,
        app_name: str,
        user_id: str,
        session_id: str | None = None,
        state: dict[str, Any] | None = None,
    ) -> Session:
        sid = session_id or new_id("ses_")
        state = dict(state or {})
        row = await self._pool.fetchrow(
            "INSERT INTO agentforge_sessions (app_name, user_id, session_id, state) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT DO NOTHING RETURNING created_at, updated_at",
            app_name,
            user_id,
            sid,
            state_to_json(state),
        )
        if row is None:
            raise SessionError(f"Session {sid!r} already exists for user {user_id!r}.")
        return Session(
            id=sid,
            app_name=app_name,
            user_id=user_id,
            state=state,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def get_session(self, *, app_name: str, user_id: str, session_id: str) -> Session | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT state, created_at, updated_at FROM agentforge_sessions "
                "WHERE app_name = $1 AND user_id = $2 AND session_id = $3",
                app_name,
                user_id,
                session_id,
            )
            if row is None:
                return None
            events = await conn.fetch(
                "SELECT event FROM agentforge_events WHERE app_name = $1 AND user_id = $2 "
                "AND session_id = $3 ORDER BY seq",
                app_name,
                user_id,
                session_id,
            )
        return Session(
            id=session_id,
            app_name=app_name,
            user_id=user_id,
            state=row["state"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            events=[Event.model_validate(r["event"]) for r in events],
        )

    async def append_event(self, session: Session, event: Event) -> None:
        import asyncpg

        seq = len(session.events)
        state_json = state_to_json(session.state)
        key = (session.app_name, session.user_id, session.id)
        async with self._pool.acquire() as conn, conn.transaction():
            try:
                await conn.execute(
                    "INSERT INTO agentforge_events (app_name, user_id, session_id, seq, event_id, kind, "
                    "author, event) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
                    *key,
                    seq,
                    event.id,
                    event.kind.value,
                    event.author,
                    event.model_dump_json(),
                )
            except asyncpg.UniqueViolationError:
                raise SessionConflictError(
                    f"Session {session.id!r} was changed by another run (event #{seq} already exists). "
                    "Reload the session and try again."
                ) from None
            except asyncpg.ForeignKeyViolationError:
                raise SessionError(f"Session {session.id!r} no longer exists.") from None
            await conn.execute(
                "UPDATE agentforge_sessions SET state = $4, updated_at = now() "
                "WHERE app_name = $1 AND user_id = $2 AND session_id = $3",
                *key,
                state_json,
            )
        session.events.append(event)
        session.updated_at = datetime.now(UTC)

    async def delete_session(self, *, app_name: str, user_id: str, session_id: str) -> None:
        await self._pool.execute(
            "DELETE FROM agentforge_sessions WHERE app_name = $1 AND user_id = $2 AND session_id = $3",
            app_name,
            user_id,
            session_id,
        )

    async def list_sessions(self, *, app_name: str, user_id: str, limit: int = 50) -> list[SessionSummary]:
        rows = await self._pool.fetch(
            "SELECT s.session_id, s.created_at, s.updated_at, "
            "(SELECT count(*) FROM agentforge_events e WHERE e.app_name = s.app_name "
            " AND e.user_id = s.user_id AND e.session_id = s.session_id) AS events "
            "FROM agentforge_sessions s WHERE s.app_name = $1 AND s.user_id = $2 "
            "ORDER BY s.updated_at DESC LIMIT $3",
            app_name,
            user_id,
            limit,
        )
        return [SessionSummary(**dict(r)) for r in rows]
