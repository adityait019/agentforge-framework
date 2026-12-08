"""RedisSessionService: fast live sessions, with optional expiry."""

import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from agentforge._ids import new_id
from agentforge.errors import ConfigurationError, SessionConflictError, SessionError
from agentforge.events import Event
from agentforge.sessions.base import BaseSessionService, Session, SessionSummary
from agentforge.sessions.serialize import state_to_json

# KEYS[1]=events list, KEYS[2]=session meta.  ARGV: expected_len, event_json, meta_json, ttl_sec
# Returns 1 on success, 0 if another run appended first, -1 if the session no longer exists.
_APPEND = """
if redis.call('EXISTS', KEYS[2]) == 0 then return -1 end
if redis.call('LLEN', KEYS[1]) ~= tonumber(ARGV[1]) then return 0 end
redis.call('RPUSH', KEYS[1], ARGV[2])
local ttl = tonumber(ARGV[4])
if ttl > 0 then
  redis.call('SET', KEYS[2], ARGV[3], 'EX', ttl)
  redis.call('EXPIRE', KEYS[1], ttl)
else
  redis.call('SET', KEYS[2], ARGV[3])
end
return 1
"""


def _iso(dt: datetime) -> str:
    return dt.isoformat()


class RedisSessionService(BaseSessionService):
    """
        sessions = RedisSessionService.from_url("redis://localhost:6379/0", ttl_sec=7 * 86400)

    Appends are atomic (one Lua script) and detect a concurrent writer with SessionConflictError.
    With `ttl_sec`, a session that sees no activity for that long is deleted, together with any
    approval it was waiting for. Redis also forgets data on eviction or a restart without
    persistence (AOF/RDB), so use Postgres for sessions that must never be lost.
    """

    def __init__(self, client: Any, *, prefix: str = "agentforge", ttl_sec: int | None = None) -> None:
        self._r = client
        self._prefix = prefix
        self._ttl = ttl_sec or 0
        self._append = client.register_script(_APPEND)

    @classmethod
    def from_url(
        cls, url: str, *, prefix: str = "agentforge", ttl_sec: int | None = None
    ) -> "RedisSessionService":
        try:
            import redis.asyncio as aioredis
        except ImportError as exc:
            raise ConfigurationError(
                "The 'redis' package is required: pip install 'agentforge[redis]'"
            ) from exc
        return cls(aioredis.from_url(url, decode_responses=True), prefix=prefix, ttl_sec=ttl_sec)

    async def close(self) -> None:
        await self._r.aclose()

    # keys: the {...} hash tag keeps one session's keys in one Redis Cluster slot
    def _tag(self, app: str, user: str, sid: str) -> str:
        return f"{self._prefix}:s:{{{quote(app, safe='')}:{quote(user, safe='')}:{quote(sid, safe='')}}}"

    def _index(self, app: str, user: str) -> str:
        return f"{self._prefix}:idx:{quote(app, safe='')}:{quote(user, safe='')}"

    @staticmethod
    def _meta_json(state_json: str, created: datetime, updated: datetime) -> str:
        return (
            '{"state":'
            + state_json
            + ',"created_at":'
            + json.dumps(_iso(created))
            + ',"updated_at":'
            + json.dumps(_iso(updated))
            + "}"
        )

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
        now = datetime.now(UTC)
        meta = self._meta_json(state_to_json(state), now, now)
        tag = self._tag(app_name, user_id, sid)
        created = await self._r.set(f"{tag}:meta", meta, nx=True, ex=self._ttl or None)
        if not created:
            raise SessionError(f"Session {sid!r} already exists for user {user_id!r}.")
        await self._r.zadd(self._index(app_name, user_id), {sid: now.timestamp()})
        return Session(
            id=sid, app_name=app_name, user_id=user_id, state=state, created_at=now, updated_at=now
        )

    async def get_session(self, *, app_name: str, user_id: str, session_id: str) -> Session | None:
        tag = self._tag(app_name, user_id, session_id)
        async with self._r.pipeline(transaction=False) as pipe:
            pipe.get(f"{tag}:meta")
            pipe.lrange(f"{tag}:events", 0, -1)
            meta_raw, events_raw = await pipe.execute()
        if meta_raw is None:
            return None
        meta = json.loads(meta_raw)
        return Session(
            id=session_id,
            app_name=app_name,
            user_id=user_id,
            state=meta["state"],
            created_at=datetime.fromisoformat(meta["created_at"]),
            updated_at=datetime.fromisoformat(meta["updated_at"]),
            events=[Event.model_validate_json(e) for e in events_raw],
        )

    async def append_event(self, session: Session, event: Event) -> None:
        tag = self._tag(session.app_name, session.user_id, session.id)
        now = datetime.now(UTC)
        meta = self._meta_json(state_to_json(session.state), session.created_at, now)
        result = await self._append(
            keys=[f"{tag}:events", f"{tag}:meta"],
            args=[len(session.events), event.model_dump_json(), meta, self._ttl],
        )
        if result == 0:
            raise SessionConflictError(
                f"Session {session.id!r} was changed by another run. Reload the session and try again."
            )
        if result == -1:
            raise SessionError(f"Session {session.id!r} no longer exists (deleted or expired).")
        session.events.append(event)
        session.updated_at = now
        await self._r.zadd(self._index(session.app_name, session.user_id), {session.id: now.timestamp()})

    async def delete_session(self, *, app_name: str, user_id: str, session_id: str) -> None:
        tag = self._tag(app_name, user_id, session_id)
        await self._r.delete(f"{tag}:meta", f"{tag}:events")
        await self._r.zrem(self._index(app_name, user_id), session_id)

    async def list_sessions(self, *, app_name: str, user_id: str, limit: int = 50) -> list[SessionSummary]:
        index = self._index(app_name, user_id)
        ids = await self._r.zrevrange(index, 0, limit - 1)
        out: list[SessionSummary] = []
        for sid in ids:
            tag = self._tag(app_name, user_id, sid)
            async with self._r.pipeline(transaction=False) as pipe:
                pipe.get(f"{tag}:meta")
                pipe.llen(f"{tag}:events")
                meta_raw, n = await pipe.execute()
            if meta_raw is None:  # expired: tidy the index
                await self._r.zrem(index, sid)
                continue
            meta = json.loads(meta_raw)
            out.append(
                SessionSummary(
                    session_id=sid,
                    created_at=datetime.fromisoformat(meta["created_at"]),
                    updated_at=datetime.fromisoformat(meta["updated_at"]),
                    events=n,
                )
            )
        return out
