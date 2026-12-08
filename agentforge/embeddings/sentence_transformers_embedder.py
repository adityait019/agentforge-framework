"""HuggingFace models, run locally through the `sentence-transformers` package."""

import asyncio
from collections.abc import Callable
from typing import Any

from agentforge.embeddings.base import BaseEmbedder
from agentforge.errors import ConfigurationError, EmbeddingError


class SentenceTransformerEmbedder(BaseEmbedder):
    """e.g. model="BAAI/bge-small-en-v1.5" or "sentence-transformers/all-MiniLM-L6-v2".

    The model is downloaded from the Hugging Face hub on first use, then cached. Encoding is
    CPU/GPU-bound, so it runs in a worker thread and never blocks the event loop.
    """

    def __init__(
        self,
        model: str,
        *,
        device: str | None = None,
        dimensions: int | None = None,
        loader: Callable[[str, str | None], Any] | None = None,
    ) -> None:
        self.model_name = model
        self._device = device
        self._dimensions = dimensions
        self._loader = loader
        self._model: Any = None
        self._lock = asyncio.Lock()

    def _load(self) -> Any:
        if self._loader is not None:
            return self._loader(self.model_name, self._device)
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise ConfigurationError(
                "The 'sentence-transformers' package is required: pip install sentence-transformers"
            ) from exc
        return SentenceTransformer(self.model_name, device=self._device)

    async def _get_model(self) -> Any:
        async with self._lock:
            if self._model is None:
                try:
                    self._model = await asyncio.to_thread(self._load)
                except ConfigurationError:
                    raise
                except Exception as exc:
                    raise EmbeddingError(f"could not load {self.model_name!r}: {exc}") from exc
            return self._model

    async def dimensions(self) -> int:
        if self._dimensions is None:
            model = await self._get_model()
            self._dimensions = int(model.get_sentence_embedding_dimension())
        return self._dimensions

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        model = await self._get_model()
        try:
            vectors = await asyncio.to_thread(model.encode, texts, show_progress_bar=False)
        except Exception as exc:
            raise EmbeddingError(f"{self.model_name}: {exc}") from exc
        return [[float(x) for x in v] for v in vectors]
