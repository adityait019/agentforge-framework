"""Ollama: run an embedding model locally (e.g. `ollama pull nomic-embed-text`)."""

from typing import Any

from agentforge.embeddings.base import BaseEmbedder
from agentforge.errors import ConfigurationError, EmbeddingError

DEFAULT_BASE = "http://localhost:11434"


class OllamaEmbedder(BaseEmbedder):
    """Talks to Ollama's `/api/embed` (Ollama 0.3 or newer)."""

    def __init__(
        self,
        model: str,
        *,
        api_base: str | None = None,
        timeout_sec: float = 60.0,
        dimensions: int | None = None,
        client: Any = None,
    ) -> None:
        self.model_name = model
        self._base = (api_base or DEFAULT_BASE).rstrip("/")
        self._timeout = timeout_sec
        self._dimensions = dimensions
        self._client = client

    def _http(self) -> Any:
        if self._client is None:
            try:
                import httpx
            except ImportError as exc:
                raise ConfigurationError(
                    "The 'httpx' package is required for Ollama embeddings: pip install httpx"
                ) from exc
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        try:
            resp = await self._http().post(
                f"{self._base}/api/embed", json={"model": self.model_name, "input": texts}
            )
        except Exception as exc:  # connection refused, timeout, ...
            raise EmbeddingError(
                f"cannot reach Ollama at {self._base} ({type(exc).__name__}). Is it running?"
            ) from exc
        if resp.status_code != 200:
            try:
                detail = resp.json().get("error", resp.text)
            except ValueError:
                detail = resp.text
            hint = (
                f" Run: ollama pull {self.model_name}"
                if resp.status_code == 404 and "not found" in str(detail).lower()
                else ""
            )
            raise EmbeddingError(f"Ollama returned {resp.status_code}: {detail}.{hint}")
        embeddings = resp.json().get("embeddings")
        if not isinstance(embeddings, list):
            raise EmbeddingError("Ollama's reply has no 'embeddings' (needs Ollama 0.3 or newer)")
        return [[float(x) for x in v] for v in embeddings]

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
