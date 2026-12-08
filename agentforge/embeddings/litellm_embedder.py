"""Cloud embeddings through LiteLLM: OpenAI, Azure OpenAI, Cohere, Voyage, Bedrock, Vertex, Mistral,
and Hugging Face inference endpoints, all behind one interface."""

from collections.abc import Awaitable, Callable
from typing import Any

from agentforge.embeddings.base import BaseEmbedder
from agentforge.errors import ConfigurationError, EmbeddingError

type EmbedFn = Callable[..., Awaitable[Any]]


def _get(obj: Any, key: str) -> Any:
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


class LiteLlmEmbedder(BaseEmbedder):
    """e.g. model="openai/text-embedding-3-small", "cohere/embed-english-v3.0",
    "voyage/voyage-3", "azure/<your-embedding-deployment>"."""

    def __init__(
        self,
        model: str,
        *,
        api_key: str | None = None,
        api_base: str | None = None,
        timeout_sec: float = 60.0,
        dimensions: int | None = None,
        extra: dict[str, Any] | None = None,
        embed_fn: EmbedFn | None = None,
    ) -> None:
        self.model_name = model
        self._api_key = api_key
        self._api_base = api_base
        self._timeout = timeout_sec
        self._dimensions = dimensions
        self._extra = extra or {}
        self._embed_fn = embed_fn

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        embed_fn = self._embed_fn
        if embed_fn is None:
            try:
                import litellm  # type: ignore[import-not-found]

                embed_fn = litellm.aembedding
            except ImportError as exc:
                raise ConfigurationError(
                    "The 'litellm' package is required: pip install 'agentforge[litellm]'"
                ) from exc
        kwargs: dict[str, Any] = {
            "model": self.model_name,
            "input": texts,
            "timeout": self._timeout,
            **self._extra,
        }
        if self._api_key:
            kwargs["api_key"] = self._api_key
        if self._api_base:
            kwargs["api_base"] = self._api_base
        try:
            resp = await embed_fn(**kwargs)
        except Exception as exc:
            raise EmbeddingError(f"{type(exc).__name__} from {self.model_name}: {exc}") from exc
        data = _get(resp, "data")
        if not data:
            raise EmbeddingError(f"{self.model_name} returned no embeddings")
        rows = sorted(data, key=lambda d: _get(d, "index") or 0)
        return [[float(x) for x in _get(r, "embedding")] for r in rows]
