from typing import Any

from agentforge._ids import new_id
from agentforge.embeddings.base import BaseEmbedder
from agentforge.memory.base import BaseMemory, MemoryRecord, check_content, cosine


class InMemoryMemory(BaseMemory):
    """Process-local memory with exact cosine search. For tests and small demos."""

    def __init__(self, embedder: BaseEmbedder, *, dedupe_threshold: float = 0.97) -> None:
        self.embedder = embedder
        self.dedupe_threshold = dedupe_threshold
        self._rows: dict[tuple[str, str], list[tuple[MemoryRecord, list[float]]]] = {}

    async def add(
        self, *, app_name: str, user_id: str, content: str, metadata: dict[str, Any] | None = None
    ) -> MemoryRecord:
        text = check_content(content)
        (vec,) = await self.embedder.embed_documents([text])
        rows = self._rows.setdefault((app_name, user_id), [])
        for rec, other in rows:
            if cosine(vec, other) >= self.dedupe_threshold:
                return rec.model_copy(update={"duplicate": True})
        rec = MemoryRecord(id=new_id("mem_"), user_id=user_id, content=text, metadata=metadata or {})
        rows.append((rec, vec))
        return rec

    async def search(
        self, *, app_name: str, user_id: str, query: str, limit: int = 5, min_score: float = 0.0
    ) -> list[MemoryRecord]:
        rows = self._rows.get((app_name, user_id), [])
        if not rows:
            return []
        q = await self.embedder.embed_query(query)
        scored = [(cosine(q, v), r) for r, v in rows]
        scored.sort(key=lambda t: t[0], reverse=True)
        return [r.model_copy(update={"score": s}) for s, r in scored[:limit] if s >= min_score]

    async def list(self, *, app_name: str, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        rows = self._rows.get((app_name, user_id), [])
        return [r for r, _ in sorted(rows, key=lambda t: t[0].created_at, reverse=True)[:limit]]

    async def delete(self, *, app_name: str, user_id: str, memory_id: str) -> bool:
        rows = self._rows.get((app_name, user_id), [])
        keep = [(r, v) for r, v in rows if r.id != memory_id]
        self._rows[(app_name, user_id)] = keep
        return len(keep) != len(rows)

    async def forget_user(self, *, app_name: str, user_id: str) -> int:
        return len(self._rows.pop((app_name, user_id), []))
