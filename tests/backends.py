"""Helpers to open the real Redis / Postgres used by the persistence tests.

Set these to run them (they are skipped when unset, so the suite still passes without services):
    agentforge_TEST_REDIS_URL=redis://localhost:6379/0
    agentforge_TEST_POSTGRES_DSN=postgresql://user:pw@localhost:5432/agentforge_test
The Postgres database name MUST contain "test": the fixtures drop agentforge_* tables.
"""

import os
import uuid
from urllib.parse import urlparse

import pytest

REDIS_URL = os.environ.get("agentforge_TEST_REDIS_URL")
PG_DSN = os.environ.get("agentforge_TEST_POSTGRES_DSN")

_TABLES = (
    "agentforge_memories, agentforge_jobs, agentforge_audit_log, agentforge_events, agentforge_sessions, "
    "agentforge_meta, agentforge_schema_migrations"
)


async def open_postgres(*, dimensions: int | None = None):
    from agentforge.storage.postgres import PostgresDatabase

    if not PG_DSN:
        pytest.skip("set agentforge_TEST_POSTGRES_DSN to run the Postgres tests")
    name = urlparse(PG_DSN).path.strip("/")
    if "test" not in name:
        pytest.skip(f"refusing to drop tables in database {name!r}: its name must contain 'test'")
    db = await PostgresDatabase.connect(PG_DSN, max_size=6)
    await db.pool.execute(
        f"DROP TABLE IF EXISTS {_TABLES} CASCADE; DROP FUNCTION IF EXISTS agentforge_audit_immutable() CASCADE"
    )
    await db.migrate(embedding_dimensions=dimensions)
    return db


async def reopen_postgres():
    """A second, independent connection pool: what a restarted process would have."""
    from agentforge.storage.postgres import PostgresDatabase

    return await PostgresDatabase.connect(PG_DSN, max_size=4)


async def open_redis(ttl_sec: int | None = None, prefix: str | None = None):
    from agentforge.storage.redis_sessions import RedisSessionService

    if not REDIS_URL:
        pytest.skip("set agentforge_TEST_REDIS_URL to run the Redis tests")
    return RedisSessionService.from_url(
        REDIS_URL, prefix=prefix or f"agentforge_test_{uuid.uuid4().hex[:8]}", ttl_sec=ttl_sec
    )


async def close_redis(svc) -> None:
    keys = [k async for k in svc._r.scan_iter(match=f"{svc._prefix}:*")]
    if keys:
        await svc._r.delete(*keys)
    await svc.close()
