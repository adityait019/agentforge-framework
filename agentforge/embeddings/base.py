"""BaseEmbedder: turn text into vectors, whatever provides the model."""

import math
from abc import ABC, abstractmethod

from agentforge.errors import EmbeddingError


def normalize_vector(v: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in v))
    return v if norm == 0 else [x / norm for x in v]


class BaseEmbedder(ABC):
    """Implement `_embed` to add a provider. Everything else (batching, prefixes, validation,
    normalisation) is handled here so that every provider behaves the same.

    Models differ in how they want text presented: e5 and nomic expect prefixes such as
    "query: " / "search_query: ". Set `query_prefix` / `document_prefix` for those.
    """

    model_name: str = "unknown"
    batch_size: int = 32
    normalize: bool = True
    query_prefix: str = ""
    document_prefix: str = ""
    _dimensions: int | None = None

    @abstractmethod
    async def _embed(self, texts: list[str]) -> list[list[float]]:
        """Embed one batch. Raise EmbeddingError on failure."""

    async def dimensions(self) -> int:
        """Vector length. Uses the configured value, otherwise asks the model once."""
        if self._dimensions is None:
            self._dimensions = len((await self._embed_checked(["dimension probe"]))[0])
        return self._dimensions

    async def _embed_checked(self, texts: list[str]) -> list[list[float]]:
        vectors = await self._embed(texts)
        if len(vectors) != len(texts):
            raise EmbeddingError(f"{self.model_name}: sent {len(texts)} texts, got {len(vectors)} vectors")
        for v in vectors:
            if self._dimensions is not None and len(v) != self._dimensions:
                raise EmbeddingError(
                    f"{self.model_name} returned {len(v)}-dimensional vectors but {self._dimensions} "
                    "were expected (check `dimensions` in the config)"
                )
            if not v or any(not math.isfinite(x) for x in v):
                raise EmbeddingError(f"{self.model_name} returned an empty or non-finite vector")
        return [normalize_vector(v) for v in vectors] if self.normalize else vectors

    async def _run(self, texts: list[str], prefix: str) -> list[list[float]]:
        for t in texts:
            if not t.strip():
                raise EmbeddingError("cannot embed empty text")
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = [prefix + t for t in texts[i : i + self.batch_size]]
            out.extend(await self._embed_checked(batch))
        if out and self._dimensions is None:
            self._dimensions = len(out[0])
        return out

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._run(texts, self.document_prefix) if texts else []

    async def embed_query(self, text: str) -> list[float]:
        return (await self._run([text], self.query_prefix))[0]
