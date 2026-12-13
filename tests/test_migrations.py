import asyncio
import os
import subprocess
import sys

import pytest

from agentforge import ConfigurationError
from agentforge.storage.postgres.db import load_migrations, vector_literal
from tests.backends import PG_DSN, open_postgres


async def test_migrations_are_idempotent_and_memory_is_opt_in():
    db = await open_postgres()  # core only
    try:
        assert await db.migrate() == []  # nothing new
        assert [m["applied"] for m in await db.status()] == [True, False]
        assert await db.migrate(embedding_dimensions=32) == ["002_memory.sql"]
        assert await db.migrate(embedding_dimensions=32) == []
        col = await db.pool.fetchval(
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = 'agentforge_memories'::regclass AND attname = 'embedding'"
        )
        assert col == "vector(32)"
    finally:
        await db.close()


async def test_an_edited_migration_is_detected():
    db = await open_postgres()
    try:
        await db.pool.execute(
            "UPDATE agentforge_schema_migrations SET checksum = 'tampered' WHERE version = 1"
        )
        with pytest.raises(ConfigurationError, match="never edit an applied migration"):
            await db.migrate()
    finally:
        await db.close()


async def test_many_processes_migrating_at_once_is_safe():
    from agentforge.storage.postgres import PostgresDatabase
    from tests.backends import _TABLES

    db = await open_postgres()
    await db.pool.execute(
        f"DROP TABLE IF EXISTS {_TABLES} CASCADE; DROP FUNCTION IF EXISTS agentforge_audit_immutable() CASCADE"
    )
    others = [await PostgresDatabase.connect(PG_DSN, max_size=1) for _ in range(5)]
    try:
        results = await asyncio.gather(*(d.migrate(embedding_dimensions=8) for d in [db, *others]))
        applied = [name for r in results for name in r]
        assert sorted(applied) == ["001_core.sql", "002_memory.sql"]  # each applied exactly once
    finally:
        for d in others:
            await d.close()
        await db.close()


def test_migration_files_are_numbered_and_only_memory_needs_dimensions():
    ms = load_migrations()
    assert [m.version for m in ms] == [1, 2]
    assert [m.needs_dimensions for m in ms] == [False, True]


def test_vector_literal_is_pgvectors_text_format():
    assert vector_literal([0.5, -1.0, 1e-9]) == "[0.5,-1,1e-09]"


async def test_the_cli_reports_and_applies():
    db = await open_postgres()
    await db.close()
    base = [sys.executable, "-m", "agentforge.storage.postgres"]

    def run(*args, env=None):
        return subprocess.run([*base, *args], capture_output=True, text=True, timeout=60, env=env)

    out = await asyncio.to_thread(run, "status", "--dsn", PG_DSN)
    assert out.returncode == 0 and "x 001_core.sql" in out.stdout and "  002_memory.sql" in out.stdout
    out = await asyncio.to_thread(run, "migrate", "--dsn", PG_DSN, "--dimensions", "8")
    assert "applied: 002_memory.sql" in out.stdout and "x 002_memory.sql" in out.stdout
    no_dsn_env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    no_dsn = await asyncio.to_thread(run, "status", env=no_dsn_env)
    assert no_dsn.returncode == 2  # no DSN: a clear failure
