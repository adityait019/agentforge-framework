"""An append-only record of what happened and who decided it.

Every event of every run can be recorded: tool calls, approvals (who, when, what they edited),
questions, skill loads (with content hashes), memories saved or recalled. Conversation text and
tool output are NOT copied here (they live in the session): the audit keeps lengths and SHA-256
hashes, and secrets in arguments are redacted.
"""

import hashlib
from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from agentforge.events import Event, EventKind

DEFAULT_REDACT_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "api_key",
        "apikey",
        "authorization",
        "access_token",
        "refresh_token",
        "client_secret",
        "private_key",
        "card_number",
        "cvv",
        "ssn",
        "otp",
    }
)
REDACTED = "[REDACTED]"


def redact(value: Any, keys: Iterable[str] = DEFAULT_REDACT_KEYS) -> Any:
    """Recursively replace values stored under sensitive-looking keys (`password`, `openai_api_key`,
    `Authorization`, ...). `max_tokens` is not a secret and is left alone."""
    names = {k.lower() for k in keys}

    def sensitive(key: str) -> bool:
        k = key.lower().replace("-", "_")
        return k in names or any(k.endswith("_" + n) for n in names)

    def walk(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: (REDACTED if sensitive(str(k)) else walk(x)) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    return walk(value)


class AuditRecord(BaseModel):
    id: int | None = None
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    app_name: str
    user_id: str
    session_id: str
    agent: str
    kind: str
    event_id: str
    summary: dict[str, Any] = Field(default_factory=dict)


def summarize(event: Event, redact_keys: Iterable[str] = DEFAULT_REDACT_KEYS) -> dict[str, Any]:
    """What the audit keeps about an event: decisions in full, content only as length + hash."""
    msg = event.message
    data = event.data or {}
    match event.kind:
        case EventKind.MESSAGE:
            return {"role": msg.role if msg else None, "chars": len(event.text)}
        case EventKind.TOOL_CALL:
            calls = msg.tool_calls if msg else []
            return {
                "calls": [
                    {"id": c.id, "name": c.name, "arguments": redact(c.arguments, redact_keys)} for c in calls
                ]
            }
        case EventKind.TOOL_RESULT:
            text = event.text
            return {
                "tool": msg.name if msg else None,
                "tool_call_id": msg.tool_call_id if msg else None,
                "chars": len(text),
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "error": event.error,
                **redact(data, redact_keys),
            }
        case EventKind.INPUT_RESPONSE:
            answer = str(data.get("answer", ""))
            rest = {k: v for k, v in data.items() if k != "answer"}
            return {**redact(rest, redact_keys), "answer_chars": len(answer)}
        case EventKind.ERROR:
            return {"error": event.error}
        case _:
            full: dict[str, Any] = redact(data, redact_keys)  # approvals, skills, memory: in full
            return full


class AuditLog(ABC):
    def __init__(self, *, redact_keys: Iterable[str] = DEFAULT_REDACT_KEYS) -> None:
        self.redact_keys = frozenset(redact_keys)

    def make_record(self, *, app_name: str, user_id: str, session_id: str, event: Event) -> AuditRecord:
        return AuditRecord(
            ts=event.timestamp,
            app_name=app_name,
            user_id=user_id,
            session_id=session_id,
            agent=event.author,
            kind=event.kind.value,
            event_id=event.id,
            summary=summarize(event, self.redact_keys),
        )

    @abstractmethod
    async def record(self, *, app_name: str, user_id: str, session_id: str, event: Event) -> None: ...

    @abstractmethod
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
        """Oldest first."""


class InMemoryAuditLog(AuditLog):
    def __init__(self, *, redact_keys: Iterable[str] = DEFAULT_REDACT_KEYS) -> None:
        super().__init__(redact_keys=redact_keys)
        self._records: list[AuditRecord] = []

    async def record(self, *, app_name: str, user_id: str, session_id: str, event: Event) -> None:
        rec = self.make_record(app_name=app_name, user_id=user_id, session_id=session_id, event=event)
        rec.id = len(self._records) + 1
        self._records.append(rec)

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
        wanted = set(kinds) if kinds else None
        out = [
            r
            for r in self._records
            if (app_name is None or r.app_name == app_name)
            and (user_id is None or r.user_id == user_id)
            and (session_id is None or r.session_id == session_id)
            and (wanted is None or r.kind in wanted)
            and (since is None or r.ts >= since)
        ]
        return out[:limit]
