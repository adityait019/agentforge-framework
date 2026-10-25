"""Native environment-backed settings for SELAgent's direct LLM providers.

This module intentionally contains framework LLM settings only. Application-specific paths,
state databases, and service settings belong to the application using SELAgent.
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from selagent.models.config import LlmConfig

from dotenv import load_dotenv
from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from selagent.errors import ConfigurationError

load_dotenv(override=False)


class LlmSettings(BaseSettings):
    """Load and validate Azure OpenAI or Gemini configuration from environment / ``.env``.

    Environment variables are case-insensitive and support both standard SELAgent names:
    ``AZURE_API_BASE``, ``AZURE_API_KEY``, ``DEPLOYMENT_NAME``, ``AZURE_API_VERSION``
    as well as prefix-qualified names:
    ``AZURE_OPENAI_ENDPOINT``, ``AZURE_OPENAI_API_KEY``, ``AZURE_OPENAI_DEPLOYMENT``,
    ``AZURE_OPENAI_API_VERSION``, ``GEMINI_API_KEY``, and ``GEMINI_MODEL``.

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

    # Azure OpenAI configuration (supports both AZURE_API_* and AZURE_OPENAI_* naming)
    azure_openai_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_OPENAI_ENDPOINT", "AZURE_API_BASE"),
    )
    azure_openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_OPENAI_API_KEY", "AZURE_API_KEY"),
    )
    azure_openai_deployment: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_OPENAI_DEPLOYMENT", "DEPLOYMENT_NAME"),
    )
    azure_openai_eval_deployment: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_OPENAI_EVAL_DEPLOYMENT", "EVAL_DEPLOYMENT_NAME"),
    )
    azure_openai_api_version: str | None = Field(
        default="2024-08-01-preview",
        validation_alias=AliasChoices("AZURE_OPENAI_API_VERSION", "AZURE_API_VERSION"),
    )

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
                missing.append("AZURE_OPENAI_ENDPOINT / AZURE_API_BASE")
            if not self._secret_value(self.azure_openai_api_key):
                missing.append("AZURE_OPENAI_API_KEY / AZURE_API_KEY")
            if not self.azure_openai_deployment:
                missing.append("AZURE_OPENAI_DEPLOYMENT / DEPLOYMENT_NAME")
            if not self.azure_openai_api_version:
                missing.append("AZURE_OPENAI_API_VERSION / AZURE_API_VERSION")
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
        from selagent.models.config import LlmConfig
        from selagent.models.custom_adapter import register_custom_providers

        register_custom_providers()
        if self.llm_provider == "azure":
            deployment = (
                self.azure_openai_eval_deployment
                if purpose == "eval" and self.azure_openai_eval_deployment
                else self.azure_openai_deployment
            )
            # Use whichever variable is set in the environment for resolving the secret
            api_key_env = "AZURE_API_KEY" if os.getenv("AZURE_API_KEY") else "AZURE_OPENAI_API_KEY"
            model_name = deployment or ""
            if not model_name.startswith("azure/"):
                model_name = f"azure/{model_name}"

            return LlmConfig(
                provider="custom_azure",
                model=model_name,
                api_key_env=api_key_env,
                api_base=(self.azure_openai_endpoint or "").rstrip("/"),
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                timeout_sec=self.timeout_sec,
                extra={"api_version": self.azure_openai_api_version or "2024-08-01-preview"},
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
