"""Native environment-backed settings for agentforge's direct LLM providers.

This module intentionally contains framework LLM settings only. Application-specific paths,
state databases, and service settings belong to the application using agentforge.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from agentforge.models.config import LlmConfig

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from agentforge.errors import ConfigurationError


class LlmSettings(BaseSettings):
    """Load and validate Azure OpenAI or Gemini configuration from environment / ``.env``.

    Environment variables are case-insensitive and use these names:
    ``LLM_PROVIDER``, ``AZURE_OPENAI_ENDPOINT``, ``AZURE_OPENAI_API_KEY``,
    ``AZURE_OPENAI_DEPLOYMENT``, ``AZURE_OPENAI_API_VERSION``, ``GEMINI_API_KEY``,
    and ``GEMINI_MODEL``.

    Credentials are represented as ``SecretStr`` and are never copied into ``LlmConfig``.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    llm_provider: Literal["azure", "gemini"] = "azure"

    # Gemini configuration
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash-lite"
    gemini_api_base: str | None = None

    # Azure OpenAI configuration
    azure_openai_endpoint: str | None = None
    azure_openai_api_key: SecretStr | None = None
    azure_openai_deployment: str | None = None
    azure_openai_eval_deployment: str | None = None
    azure_openai_api_version: str | None = None

    # Common model settings
    temperature: float = 0.2
    max_tokens: int | None = None
    timeout_sec: float = 60.0

    @model_validator(mode="after")
    def validate_selected_provider(self) -> "LlmSettings":
        if self.llm_provider == "gemini":
            if not self._secret_value(self.gemini_api_key):
                raise ValueError("GEMINI_API_KEY is required when LLM_PROVIDER=gemini")
            if not self.gemini_model.strip():
                raise ValueError("GEMINI_MODEL must not be empty")
        else:
            missing: list[str] = []
            if not self.azure_openai_endpoint:
                missing.append("AZURE_OPENAI_ENDPOINT")
            if not self._secret_value(self.azure_openai_api_key):
                missing.append("AZURE_OPENAI_API_KEY")
            if not self.azure_openai_deployment:
                missing.append("AZURE_OPENAI_DEPLOYMENT")
            if not self.azure_openai_api_version:
                missing.append("AZURE_OPENAI_API_VERSION")
            if missing:
                raise ValueError(
                    "Azure OpenAI configuration missing for LLM_PROVIDER=azure: "
                    + ", ".join(missing)
                )
        return self

    @staticmethod
    def _secret_value(value: SecretStr | None) -> str | None:
        return value.get_secret_value() if value is not None else None

    def to_llm_config(self, *, purpose: Literal["chat", "eval"] = "chat") -> LlmConfig:
        """Register the direct providers and return an ``LlmConfig`` for this selection."""
        # Local import avoids a module cycle: the adapter registers its factories against LlmConfig.
        from agentforge.models.config import LlmConfig
        from agentforge.models.custom_adapter import register_custom_providers

        register_custom_providers()
        if self.llm_provider == "azure":
            deployment = (
                self.azure_openai_eval_deployment
                if purpose == "eval" and self.azure_openai_eval_deployment
                else self.azure_openai_deployment
            )
            return LlmConfig(
                provider="custom_azure",
                model=deployment or "",
                api_key_env="AZURE_OPENAI_API_KEY",
                api_base=(self.azure_openai_endpoint or "").rstrip("/"),
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                timeout_sec=self.timeout_sec,
                extra={"api_version": self.azure_openai_api_version},
            )
        return LlmConfig(
            provider="custom_gemini",
            model=self.gemini_model,
            api_key_env="GEMINI_API_KEY",
            api_base=self.gemini_api_base,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            timeout_sec=self.timeout_sec,
        )

    def masked_dict(self) -> dict[str, object]:
        """Return settings suitable for diagnostics, with secrets redacted."""
        data = self.model_dump(mode="python")
        for key in ("azure_openai_api_key", "gemini_api_key"):
            if data.get(key) is not None:
                data[key] = "***REDACTED***"
        return data

    def __repr__(self) -> str:
        # BaseSettings/Pydantic SecretStr already masks secrets; keep the repr explicit too.
        return super().__repr__()


def load_llm_config(*, purpose: Literal["chat", "eval"] = "chat") -> LlmConfig:
    """Convenience entry point: load ``.env`` / environment and return a provider config."""
    try:
        return LlmSettings().to_llm_config(purpose=purpose)
    except (ValueError, OSError) as exc:
        raise ConfigurationError(f"Invalid LLM settings: {exc}") from exc
