"""PostgresDatabase: one connection pool shared by every Postgres-backed service, plus migrations."""

import hashlib
import importlib.resources
import json
from dataclasses import dataclass
from typing import Any

from pydantic_core import to_json

from agentforge.errors import ConfigurationError

_MIGRATION_LOCK = 7_243_001  # arbitrary constant: serialises concurrent migrators


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()

    @property
    def needs_dimensions(self) -> bool:
        return "{dimensions}" in self.sql


def load_migrations() -> list[Migration]:
    root = importlib.resources.files("agentforge.storage.postgres") / "migrations"
    found = [
        Migration(int(f.name.split("_", 1)[0]), f.name, f.read_text(encoding="utf-8-sig"))
        for f in root.iterdir()
        if f.name.endswith(".sql")
    ]
    return sorted(found, key=lambda m: m.version)


def _encode_json(value: Any) -> str:
    return value if isinstance(value, str) else to_json(value).decode("utf-8")


async def _init_connection(conn: Any) -> None:
    # jsonb in/out as Python objects; a str is passed through (already serialised JSON)
    for typ in ("jsonb", "json"):
        await conn.set_type_codec(typ, encoder=_encode_json, decoder=json.loads, schema="pg_catalog")


def vector_literal(vec: list[float]) -> str:
    """pgvector's text format. Sent as text and cast in SQL, so no driver codec is needed."""
    return "[" + ",".join(f"{x:.8g}" for x in vec) + "]"


class PostgresDatabase:
    """
        db = await PostgresDatabase.connect("postgresql://user:pw@host/dbname")
        await db.migrate()                      # sessions, audit, jobs
        ...
        await db.close()

    Uses asyncpg, which (unlike psycopg's async mode) works on Windows' default event loop.
    """

    def __init__(self, pool: Any) -> None:
        self.pool = pool

    @classmethod
    async def connect(
        cls, dsn: str, *, min_size: int = 1, max_size: int = 10, command_timeout: float = 30.0
    ) -> "PostgresDatabase":
        try:
            import asyncpg
        except ImportError as exc:
            raise ConfigurationError(
                "The 'asyncpg' package is required for Postgres: pip install 'agentforge[postgres]'"
            ) from exc
        pool = await asyncpg.create_pool(
            dsn,
            min_size=min_size,
            max_size=max_size,
            command_timeout=command_timeout,
            init=_init_connection,
        )
        return cls(pool)

    async def close(self) -> None:
        await self.pool.close()

    async def migrate(self, *, embedding_dimensions: int | None = None) -> list[str]:
        """Apply pending migrations; returns the names applied. The memory table (002) is created
        only when `embedding_dimensions` is given. Safe to call from many processes at once."""
        applied_now: list[str] = []
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK)
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS agentforge_schema_migrations ("
                "version integer PRIMARY KEY, name text NOT NULL, checksum text NOT NULL, "
                "applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {
                r["version"]: r["checksum"]
                for r in await conn.fetch("SELECT version, checksum FROM agentforge_schema_migrations")
            }
            for m in load_migrations():
                if m.version in done:
                    if done[m.version] != m.checksum:
                        raise ConfigurationError(
                            f"migration {m.name} was changed after it was applied; never edit an "
                            "applied migration: add a new one"
                        )
                    continue
                if m.needs_dimensions and embedding_dimensions is None:
                    continue  # memory not requested yet
                sql = m.sql.replace("{dimensions}", str(int(embedding_dimensions or 0)))
                try:
                    await conn.execute(sql)
                except Exception as exc:
                    if "vector" in str(exc).lower() and "extension" in str(exc).lower():
                        raise ConfigurationError(
                            "could not enable the pgvector extension. Install pgvector on the server "
                            "and run `CREATE EXTENSION vector;` as a superuser (or use the "
                            "pgvector/pgvector Docker image)"
                        ) from exc
                    raise
                await conn.execute(
                    "INSERT INTO agentforge_schema_migrations (version, name, checksum) VALUES ($1, $2, $3)",
                    m.version,
                    m.name,
                    m.checksum,
                )
                applied_now.append(m.name)
        return applied_now

    async def status(self) -> list[dict[str, Any]]:
        """Applied and pending migrations."""
        async with self.pool.acquire() as conn:
            exists = await conn.fetchval("SELECT to_regclass('agentforge_schema_migrations') IS NOT NULL")
            done = (
                {r["version"]: r for r in await conn.fetch("SELECT * FROM agentforge_schema_migrations")}
                if exists
                else {}
            )
        return [
            {
                "version": m.version,
                "name": m.name,
                "applied": m.version in done,
                "applied_at": done[m.version]["applied_at"] if m.version in done else None,
            }
            for m in load_migrations()
        ]
