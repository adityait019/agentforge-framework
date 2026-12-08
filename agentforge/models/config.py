"""LlmConfig: declarative model settings. Holds env-var *names*, never secret values."""

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field

from agentforge.errors import ConfigurationError
from agentforge.models.base import BaseLlm
from agentforge.secret_sources import get_secret, is_valid_name, lookup_hint

REASONING_MODEL_PREFIXES = (
    "o1",
    "o3",
    "o4",  # OpenAI reasoning family
    "deepseek-r1",  # DeepSeek-R1
    "gemini-2.0-flash-thinking",  # Gemini thinking
    "gemini-2.5",  # Gemini 2.5 (has thinking)
)


def is_reasoning_model(model_name: str) -> bool:
    """Heuristic: returns True if the model natively supports reasoning tokens."""
    if not model_name:
        return False
    name = model_name.lower().split("/")[-1]  # strip provider prefix
    return any(name.startswith(prefix) for prefix in REASONING_MODEL_PREFIXES)


class LlmConfig(BaseModel):
    """
    Example:
        LlmConfig(model="openai/gpt-4o-mini", api_key_env="OPENAI_API_KEY", temperature=0.2)

    `model` uses LiteLLM naming ("provider/model") for the default `litellm` provider.
    """

    model: str = Field(min_length=1)
    provider: str = "custom_azure"
    api_key_env: str | None = Field(
        default=None, description="NAME of the env var holding the API key (not the key)."
    )
    api_base: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_sec: float | None = Field(default=60.0, gt=0)
    extra: dict[str, Any] = Field(default_factory=dict, description="Passed through to provider.")

    # --- Reasoning model fields ---
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    """OpenAI o-series: controls how many reasoning tokens to use."""

    thinking_budget_tokens: int | None = Field(default=None, gt=0)
    """Anthropic extended thinking / Gemini: max reasoning tokens allocated."""

    emit_thinking_events: bool = True
    """Whether to emit EventKind.THINKING events for this agent."""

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

    def build(self) -> BaseLlm:
        # Ensure native custom providers are registered
        if self.provider not in _PROVIDERS:
            try:
                from agentforge.models.custom_adapter import register_custom_providers

                register_custom_providers()
            except ImportError:
                pass
        factory = _PROVIDERS.get(self.provider)
        if factory is None:
            known = ", ".join(sorted(_PROVIDERS)) or "(none)"
            raise ConfigurationError(f"Unknown LLM provider {self.provider!r}. Known: {known}")
        return factory(self)


type ProviderFactory = Callable[[LlmConfig], BaseLlm]
_PROVIDERS: dict[str, ProviderFactory] = {}


def register_provider(name: str) -> Callable[[ProviderFactory], ProviderFactory]:
    """Decorator: make `LlmConfig(provider=name)` build your BaseLlm subclass."""

    def deco(factory: ProviderFactory) -> ProviderFactory:
        _PROVIDERS[name] = factory
        return factory

    return deco
