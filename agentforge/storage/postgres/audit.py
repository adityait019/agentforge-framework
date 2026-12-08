from collections.abc import Iterable
from datetime import datetime
from typing import Any

from agentforge.audit import DEFAULT_REDACT_KEYS, AuditLog, AuditRecord
from agentforge.events import Event
from agentforge.storage.postgres.db import PostgresDatabase


class PostgresAuditLog(AuditLog):
    """Append-only: the table rejects UPDATE, DELETE and TRUNCATE with a trigger. (A database
    superuser can still drop the trigger. Use database permissions for hard guarantees.)"""

    def __init__(self, db: PostgresDatabase, *, redact_keys: Iterable[str] = DEFAULT_REDACT_KEYS) -> None:
        super().__init__(redact_keys=redact_keys)
        self._pool = db.pool

    async def record(self, *, app_name: str, user_id: str, session_id: str, event: Event) -> None:
        r = self.make_record(app_name=app_name, user_id=user_id, session_id=session_id, event=event)
        await self._pool.execute(
            "INSERT INTO agentforge_audit_log (ts, app_name, user_id, session_id, agent, kind, event_id, "
            "summary) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
            r.ts,
            r.app_name,
            r.user_id,
            r.session_id,
            r.agent,
            r.kind,
            r.event_id,
            r.summary,
        )

    async def query(
        self,
        *,
        app_name: str | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        kinds: Iterable[str] | None = None,
        since: datetime | None = None,
        limit: int = 100,
    ) -> list[AuditRecord]:
        where: list[str] = []
        args: list[Any] = []

        def add(clause: str, value: Any) -> None:
            args.append(value)
            where.append(clause.format(n=len(args)))

        if app_name is not None:
            add("app_name = ${n}", app_name)
        if user_id is not None:
            add("user_id = ${n}", user_id)
        if session_id is not None:
            add("session_id = ${n}", session_id)
        if kinds:
            add("kind = ANY(${n})", list(kinds))
        if since is not None:
            add("ts >= ${n}", since)
        args.append(limit)
        sql = (
            "SELECT id, ts, app_name, user_id, session_id, agent, kind, event_id, summary "
            f"FROM agentforge_audit_log {'WHERE ' + ' AND '.join(where) if where else ''} "
            f"ORDER BY id LIMIT ${len(args)}"
        )
        return [AuditRecord(**dict(r)) for r in await self._pool.fetch(sql, *args)]
