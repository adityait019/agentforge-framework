import uuid
from typing import Any

from agentforge.embeddings.base import BaseEmbedder
from agentforge.errors import ConfigurationError
from agentforge.memory.base import BaseMemory, MemoryRecord, check_content
from agentforge.storage.postgres.db import PostgresDatabase, vector_literal


class PgVectorMemory(BaseMemory):
    """Per-user long-term memory in Postgres with pgvector. Build it with `create()`:

        memory = await PgVectorMemory.create(db, embedder)

    which runs the migrations for the embedder's vector size and refuses to start if the stored
    memories were made by a different embedding model (their vectors would not be comparable).
    """

    def __init__(
        self, db: PostgresDatabase, embedder: BaseEmbedder, *, dedupe_threshold: float = 0.97
    ) -> None:
        self._pool = db.pool
        self.embedder = embedder
        self.dedupe_threshold = dedupe_threshold

    @classmethod
    async def create(
        cls,
        db: PostgresDatabase,
        embedder: BaseEmbedder,
        *,
        dedupe_threshold: float = 0.97,
        allow_model_change: bool = False,
    ) -> "PgVectorMemory":
        dims = await embedder.dimensions()
        await db.migrate(embedding_dimensions=dims)
        info = {"model": embedder.model_name, "dimensions": dims}
        async with db.pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO agentforge_meta (key, value) VALUES ('embedding', $1) ON CONFLICT DO NOTHING",
                info,
            )
            stored = await conn.fetchval("SELECT value FROM agentforge_meta WHERE key = 'embedding'")
        if stored["dimensions"] != dims:
            raise ConfigurationError(
                f"stored memories use {stored['model']!r} ({stored['dimensions']} dimensions) but this "
                f"embedder ({embedder.model_name!r}) produces {dims}. Use the original model, or "
                "re-embed into a new database."
            )
        if stored["model"] != embedder.model_name and not allow_model_change:
            raise ConfigurationError(
                f"stored memories were embedded with {stored['model']!r}, not {embedder.model_name!r}. "
                "Vectors from different models are not comparable even when the sizes match. Re-embed, "
                "or pass allow_model_change=True if the models are known to be compatible."
            )
        return cls(db, embedder, dedupe_threshold=dedupe_threshold)

    @staticmethod
    def _record(row: Any) -> MemoryRecord:
        return MemoryRecord(
            id=str(row["id"]),
            user_id=row["user_id"],
            content=row["content"],
            metadata=row["metadata"],
            created_at=row["created_at"],
            score=row["score"] if "score" in row else None,
        )

    async def add(
        self, *, app_name: str, user_id: str, content: str, metadata: dict[str, Any] | None = None
    ) -> MemoryRecord:
        text = check_content(content)
        (vec,) = await self.embedder.embed_documents([text])
        literal = vector_literal(vec)
        async with self._pool.acquire() as conn, conn.transaction():
            # serialise concurrent adds for one user so near-duplicates are caught
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"mem:{app_name}:{user_id}")
            near = await conn.fetchrow(
                "SELECT id, user_id, content, metadata, created_at, "
                "1 - (embedding <=> $3::text::vector) AS score FROM agentforge_memories "
                "WHERE app_name = $1 AND user_id = $2 ORDER BY embedding <=> $3::text::vector LIMIT 1",
                app_name,
                user_id,
                literal,
            )
            if near is not None and near["score"] >= self.dedupe_threshold:
                return self._record(near).model_copy(update={"duplicate": True})
            row = await conn.fetchrow(
                "INSERT INTO agentforge_memories (app_name, user_id, content, metadata, embedding) "
                "VALUES ($1, $2, $3, $4, $5::text::vector) "
                "RETURNING id, user_id, content, metadata, created_at",
                app_name,
                user_id,
                text,
                metadata or {},
                literal,
            )
        return self._record(row)

    async def search(
        self, *, app_name: str, user_id: str, query: str, limit: int = 5, min_score: float = 0.0
    ) -> list[MemoryRecord]:
        literal = vector_literal(await self.embedder.embed_query(query))
        rows = await self._pool.fetch(
            "SELECT id, user_id, content, metadata, created_at, "
            "1 - (embedding <=> $3::text::vector) AS score "
            "FROM agentforge_memories WHERE app_name = $1 AND user_id = $2 "
            "ORDER BY embedding <=> $3::text::vector LIMIT $4",
            app_name,
            user_id,
            literal,
            limit,
        )
        return [self._record(r) for r in rows if r["score"] >= min_score]

    async def list(self, *, app_name: str, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        rows = await self._pool.fetch(
            "SELECT id, user_id, content, metadata, created_at FROM agentforge_memories "
            "WHERE app_name = $1 AND user_id = $2 ORDER BY created_at DESC LIMIT $3",
            app_name,
            user_id,
            limit,
        )
        return [self._record(r) for r in rows]

    async def delete(self, *, app_name: str, user_id: str, memory_id: str) -> bool:
        try:
            uid = uuid.UUID(memory_id)
        except ValueError:
            return False
        row = await self._pool.fetchrow(
            "DELETE FROM agentforge_memories WHERE id = $1 AND app_name = $2 AND user_id = $3 RETURNING id",
            uid,
            app_name,
            user_id,
        )
        return row is not None

    async def forget_user(self, *, app_name: str, user_id: str) -> int:
        result = await self._pool.execute(
            "DELETE FROM agentforge_memories WHERE app_name = $1 AND user_id = $2", app_name, user_id
        )
        return int(result.split()[-1])
