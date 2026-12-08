"""EmbeddingConfig: declarative embedding settings, like LlmConfig. Holds env-var NAMES only."""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from agentforge.embeddings.base import BaseEmbedder
from agentforge.errors import ConfigurationError
from agentforge.secret_sources import get_secret, is_valid_name, lookup_hint


class EmbeddingConfig(BaseModel):
    """
    Local, no account needed:
        EmbeddingConfig(provider="ollama", model="nomic-embed-text")
        EmbeddingConfig(provider="sentence-transformers", model="BAAI/bge-small-en-v1.5")
    Cloud:
        EmbeddingConfig(provider="litellm", model="openai/text-embedding-3-small",
                        api_key_env="OPENAI_API_KEY")
    Offline demo/tests (not semantic):
        EmbeddingConfig(provider="hash", model="hash", dimensions=256)
    """

    provider: str = "ollama"
    model: str = Field(min_length=1)
    dimensions: int | None = Field(default=None, gt=0, description="Expected vector size; probed if omitted.")
    api_base: str | None = None
    api_key_env: str | None = Field(default=None, description="NAME of the env var holding the key.")
    timeout_sec: float = Field(default=60.0, gt=0)
    batch_size: int = Field(default=32, gt=0)
    normalize: bool = True
    query_prefix: str = ""
    document_prefix: str = ""
    device: str | None = Field(default=None, description="sentence-transformers: 'cpu', 'cuda', ...")
    extra: dict[str, Any] = Field(default_factory=dict)

    def resolve_api_key(self) -> str | None:
        if self.api_key_env is None:
            return None
        if not is_valid_name(self.api_key_env):
            raise ConfigurationError("api_key_env must be a variable NAME, not the key itself.")
        key = get_secret(self.api_key_env)
        if not key:
            raise ConfigurationError(
                f"API key {self.api_key_env!r} (api_key_env) not found: looked in "
                f"{lookup_hint(self.api_key_env)}."
            )
        return key

    def build(self) -> BaseEmbedder:
        factory = _PROVIDERS.get(self.provider)
        if factory is None:
            raise ConfigurationError(
                f"Unknown embedding provider {self.provider!r}. Known: {', '.join(sorted(_PROVIDERS))}"
            )
        embedder = factory(self)
        embedder.batch_size = self.batch_size
        embedder.normalize = self.normalize
        embedder.query_prefix = self.query_prefix
        embedder.document_prefix = self.document_prefix
        return embedder


type EmbedderFactory = Callable[[EmbeddingConfig], BaseEmbedder]
_PROVIDERS: dict[str, EmbedderFactory] = {}


def register_embedder(*names: str) -> Callable[[EmbedderFactory], EmbedderFactory]:
    """Decorator: make `EmbeddingConfig(provider=name)` build your BaseEmbedder subclass."""

    def deco(factory: EmbedderFactory) -> EmbedderFactory:
        for n in names:
            _PROVIDERS[n] = factory
        return factory

    return deco


@register_embedder("ollama")
def _ollama(cfg: EmbeddingConfig) -> BaseEmbedder:
    from agentforge.embeddings.ollama import OllamaEmbedder

    return OllamaEmbedder(
        cfg.model, api_base=cfg.api_base, timeout_sec=cfg.timeout_sec, dimensions=cfg.dimensions
    )


@register_embedder("sentence-transformers", "huggingface")
def _sentence_transformers(cfg: EmbeddingConfig) -> BaseEmbedder:
    from agentforge.embeddings.sentence_transformers_embedder import SentenceTransformerEmbedder

    return SentenceTransformerEmbedder(cfg.model, device=cfg.device, dimensions=cfg.dimensions)


@register_embedder("litellm")
def _litellm(cfg: EmbeddingConfig) -> BaseEmbedder:
    from agentforge.embeddings.litellm_embedder import LiteLlmEmbedder

    return LiteLlmEmbedder(
        cfg.model,
        api_key=cfg.resolve_api_key(),
        api_base=cfg.api_base,
        timeout_sec=cfg.timeout_sec,
        dimensions=cfg.dimensions,
        extra=cfg.extra,
    )


@register_embedder("hash")
def _hash(cfg: EmbeddingConfig) -> BaseEmbedder:
    from agentforge.embeddings.hash_embedder import HashEmbedder

    return HashEmbedder(cfg.dimensions or 256)
