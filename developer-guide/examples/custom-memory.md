# Example: Custom Memory Backend

This example demonstrates how to implement a custom memory backend by subclassing `BaseMemory` and integrating it with an `Agent`.

---

## 1. Complete Code

Save this code as `custom_memory_demo.py`:

```python
"""custom_memory_demo.py: Custom in-memory key-value vector memory."""
import asyncio
from datetime import UTC, datetime
from typing import Any
from agentforge import Agent, MockLlm
from agentforge.embeddings import BaseEmbedder, EmbeddingConfig
from agentforge.memory.base import BaseMemory, MemoryRecord, check_content, cosine

class SimpleInMemoryMemory(BaseMemory):
    """Custom memory backend implementing user-scoped storage with vector search."""

    def __init__(self, embedder: BaseEmbedder) -> None:
        self.embedder = embedder
        # Map: (app_name, user_id) -> list of (MemoryRecord, embedding_vector)
        self._storage: dict[tuple[str, str], list[tuple[MemoryRecord, list[float]]]] = {}

    async def add(
        self,
        *,
        app_name: str,
        user_id: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> MemoryRecord:
        text = check_content(content)
        key = (app_name, user_id)
        records = self._storage.setdefault(key, [])

        # Generate embedding vector
        [vector] = await self.embedder.embed([text])

        # Check for near-duplicates (cosine similarity >= 0.95)
        for existing_record, existing_vec in records:
            if cosine(vector, existing_vec) >= 0.95:
                # Return existing record marked as duplicate
                return existing_record.model_copy(update={"duplicate": True})

        record = MemoryRecord(
            id=f"mem_{len(records) + 1}",
            user_id=user_id,
            content=text,
            metadata=metadata or {},
            created_at=datetime.now(UTC),
        )
        records.append((record, vector))
        return record

    async def search(
        self,
        *,
        app_name: str,
        user_id: str,
        query: str,
        limit: int = 5,
        min_score: float = 0.0,
    ) -> list[MemoryRecord]:
        key = (app_name, user_id)
        records = self._storage.get(key, [])
        if not records:
            return []

        [q_vec] = await self.embedder.embed([query], is_query=True)

        scored: list[tuple[float, MemoryRecord]] = []
        for rec, vec in records:
            score = cosine(q_vec, vec)
            if score >= min_score:
                scored.append((score, rec.model_copy(update={"score": round(score, 4)})))

        # Sort highest score first
        scored.sort(key=lambda item: item[0], reverse=True)
        return [rec for _, rec in scored[:limit]]

    async def list(self, *, app_name: str, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        key = (app_name, user_id)
        return [rec for rec, _ in self._storage.get(key, [])[:limit]]

    async def delete(self, *, app_name: str, user_id: str, memory_id: str) -> bool:
        key = (app_name, user_id)
        records = self._storage.get(key, [])
        before = len(records)
        self._storage[key] = [(r, v) for r, v in records if r.id != memory_id]
        return len(self._storage[key]) < before

    async def forget_user(self, *, app_name: str, user_id: str) -> int:
        key = (app_name, user_id)
        return len(self._storage.pop(key, []))

# Test the custom memory with an Agent
async def main():
    embedder = EmbeddingConfig(provider="hash").build()  # Fast offline hash embedder
    custom_memory = SimpleInMemoryMemory(embedder)

    # 1. Add memory directly
    await custom_memory.add(
        app_name="agentforge",
        user_id="alice",
        content="Alice prefers vegetarian meals and dislikes olives.",
    )

    # 2. Configure Agent with auto_recall
    mock_llm = MockLlm([
        "I remember you prefer vegetarian meals and dislike olives! I suggest a margherita pizza without olives.",
    ])

    agent = Agent(
        model=mock_llm,
        name="food_assistant",
        memory=custom_memory,
        auto_recall=1,
        memory_min_score=0.1,
    )

    result = await agent.run("What should I order for dinner?", user_id="alice")
    print("Agent Response with Auto-Recalled Memory:")
    print(result.text)

if __name__ == "__main__":
    asyncio.run(main())
```

---

## 2. Code Explanation

1. **Subclassing `BaseMemory`**: Every memory implementation must implement five methods: `add`, `search`, `list`, `delete`, and `forget_user`.
2. **User Isolation Key**: Notice that `self._storage` is keyed by `(app_name, user_id)`. Even in the same database or cache, records from User A are physically isolated from User B.
3. **`check_content()`**: Validates that memory text is non-empty and does not exceed the framework limit (`MAX_MEMORY_CHARS = 2000`).
4. **Auto-Recall Integration**: When `auto_recall > 0`, the `Agent` calls `search()` before the first model turn, injecting matching memories directly into the model's prompt.

---

## 3. Expected Output

```
Agent Response with Auto-Recalled Memory:
I remember you prefer vegetarian meals and dislike olives! I suggest a margherita pizza without olives.
```

---

## 4. Common Mistakes

- **Failing to Scope by User**: Never write a `search()` implementation that queries across multiple users. Cross-tenant data leakage in memory systems violates privacy compliance (GDPR, CCPA).
- **Hardcoding Embedding Dimensions**: In production stores (e.g. Pinecone, Milvus, Qdrant), vector index dimensions must match the embedding model output (e.g. 768 for `nomic-embed-text`, 1536 for OpenAI `text-embedding-3-small`). Changing embedding models requires re-embedding all existing records.

---

## 5. Production Recommendations

1. **Use `PgVectorMemory`**: If you already run PostgreSQL, use the built-in `PgVectorMemory` rather than writing a custom backend. It includes automated migrations and exact-scan optimizations.
2. **Implement Rate Limiting**: When saving memories dynamically via LLM tool calls (`save_memory`), limit the number of saves per user turn to prevent context stuffing attacks.
