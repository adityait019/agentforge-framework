"""Long-term memory: facts about a user that outlive a single conversation."""

import math
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from agentforge.errors import agentforgeError

MAX_MEMORY_CHARS = 2000


class MemoryError_(agentforgeError):
    """Invalid memory request (empty or oversized text)."""


class MemoryRecord(BaseModel):
    id: str
    user_id: str
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    score: float | None = None  # cosine similarity (search results only), 1.0 = identical direction
    duplicate: bool = False  # `add` found a near-identical memory and returned it instead of adding


def check_content(content: str) -> str:
    text = content.strip()
    if not text:
        raise MemoryError_("memory text is empty")
    if len(text) > MAX_MEMORY_CHARS:
        raise MemoryError_(f"memory text is {len(text)} characters; the limit is {MAX_MEMORY_CHARS}")
    return text


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return 0.0 if na == 0 or nb == 0 else dot / (na * nb)


class BaseMemory(ABC):
    """Every method is scoped to (app_name, user_id): one user can never read another's memories."""

    @abstractmethod
    async def add(
        self, *, app_name: str, user_id: str, content: str, metadata: dict[str, Any] | None = None
    ) -> MemoryRecord: ...

    @abstractmethod
    async def search(
        self, *, app_name: str, user_id: str, query: str, limit: int = 5, min_score: float = 0.0
    ) -> list[MemoryRecord]: ...

    @abstractmethod
    async def list(self, *, app_name: str, user_id: str, limit: int = 50) -> list[MemoryRecord]: ...

    @abstractmethod
    async def delete(self, *, app_name: str, user_id: str, memory_id: str) -> bool: ...

    @abstractmethod
    async def forget_user(self, *, app_name: str, user_id: str) -> int:
        """Erase everything remembered about a user (right to erasure). Returns how many."""
