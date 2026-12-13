"""Direct HTTP adapters for Azure OpenAI and Gemini; no LiteLLM dependency."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import httpx

from agentforge._ids import new_id
from agentforge.errors import ConfigurationError, LlmError
from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse, Message, ToolCall, Usage
from agentforge.models.config import LlmConfig, is_reasoning_model, register_provider

_DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def _get(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value or "{}")
            if isinstance(parsed, dict):
                return parsed
        except (ValueError, TypeError):
            pass
    # Keep malformed arguments visible to the existing tool-validation/retry flow.
    return {"_raw_arguments": str(value)}


def _from_openai_response(raw: Any) -> LlmResponse:
    choices = _get(raw, "choices") or []
    if not choices:
        raise LlmError("Model returned no choices.")
    choice = choices[0]
    message = _get(choice, "message")
    if message is None:
        raise LlmError("Model response has no message.")

    thinking_content = _get(message, "reasoning_content")
    content = _get(message, "content")
    if thinking_content is None and content:
        import re

        m = re.match(r"\s*<think>(.*?)</think>\s*(.*)", content, re.DOTALL)
        if m:
            thinking_content = m.group(1).strip()
            content = m.group(2).strip() or None

    calls: list[ToolCall] = []
    for item in _get(message, "tool_calls") or []:
        function = _get(item, "function")
        name = _get(function, "name")
        if not name:
            raise LlmError("Model returned a tool call without a function name.")
        calls.append(
            ToolCall(
                id=_get(item, "id") or new_id("call_"),
                name=name,
                arguments=_json_object(_get(function, "arguments") or "{}"),
            )
        )
    usage_raw = _get(raw, "usage") or {}
    prompt = int(_get(usage_raw, "prompt_tokens", 0) or 0)
    completion = int(_get(usage_raw, "completion_tokens", 0) or 0)
    return LlmResponse(
        message=Message.assistant(content, calls, thinking_content=thinking_content),
        usage=Usage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=int(_get(usage_raw, "total_tokens", prompt + completion) or 0),
        ),
        finish_reason=_get(choice, "finish_reason"),
    )


def _openai_messages(messages: list[Message]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "assistant":
            item: dict[str, Any] = {"role": "assistant", "content": message.content}
            if message.tool_calls:
                item["tool_calls"] = [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(call.arguments, ensure_ascii=False),
                        },
                    }
                    for call in message.tool_calls
                ]
            result.append(item)
        elif message.role == "tool":
            result.append(
                {
                    "role": "tool",
                    "tool_call_id": message.tool_call_id,
                    "content": message.content or "",
                }
            )
        else:
            result.append({"role": message.role, "content": message.content or ""})
    return result


def _gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert JSON Schema type names to Gemini's uppercase schema type names."""
    result = dict(schema)
    if isinstance(result.get("type"), str):
        result["type"] = result["type"].upper()
    if isinstance(result.get("properties"), dict):
        result["properties"] = {
            key: _gemini_schema(value)
            for key, value in result["properties"].items()
            if isinstance(value, dict)
        }
    if isinstance(result.get("items"), dict):
        result["items"] = _gemini_schema(result["items"])
    # Gemini does not accept JSON Schema's title/default/definitions keywords in all API versions.
    for key in ("title", "default", "$schema", "$defs", "definitions", "additionalProperties"):
        result.pop(key, None)
    return result


def _gemini_contents(messages: list[Message]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    system_parts: list[dict[str, str]] = []
    contents: list[dict[str, Any]] = []
    for message in messages:
        text = message.content or ""
        if message.role == "system":
            if text:
                system_parts.append({"text": text})
        elif message.role == "user":
            contents.append({"role": "user", "parts": ([{"text": text}] if text else [])})
        elif message.role == "assistant":
            parts: list[dict[str, Any]] = []
            if text:
                parts.append({"text": text})
            for call in message.tool_calls:
                part: dict[str, Any] = {"functionCall": {"name": call.name, "args": call.arguments}}
                if call.thought_signature:
                    part["thoughtSignature"] = call.thought_signature
                parts.append(part)
            contents.append({"role": "model", "parts": parts})
        elif message.role == "tool":
            # Gemini represents tool results as functionResponse parts in a user content turn.
            try:
                response_value = json.loads(text) if text else None
            except (ValueError, TypeError):
                response_value = {"result": text}
            if not isinstance(response_value, dict):
                response_value = {"result": response_value}
            contents.append(
                {
                    "role": "user",
                    "parts": [
                        {"functionResponse": {"name": message.name or "tool", "response": response_value}}
                    ],
                }
            )
    system_instruction = {"parts": system_parts} if system_parts else None
    return system_instruction, contents


def _from_gemini_response(raw: Any) -> LlmResponse:
    candidates = _get(raw, "candidates") or []
    if not candidates:
        prompt_feedback = _get(raw, "promptFeedback") or {}
        reason = _get(prompt_feedback, "blockReason")
        suffix = f" (blocked: {reason})" if reason else ""
        raise LlmError(f"Gemini returned no candidates{suffix}.")
    candidate = candidates[0]
    content = _get(candidate, "content") or {}
    text_parts: list[str] = []
    thinking_parts: list[str] = []
    calls: list[ToolCall] = []
    for part in _get(content, "parts") or []:
        text = _get(part, "text")
        thought = _get(part, "thought", False)
        if thought:
            if text:
                thinking_parts.append(str(text))
        else:
            if text:
                text_parts.append(str(text))
        function_call = _get(part, "functionCall")
        if function_call:
            name = _get(function_call, "name")
            if not name:
                raise LlmError("Gemini returned a function call without a name.")
            thought_signature = _get(part, "thoughtSignature")
            calls.append(
                ToolCall(
                    id=new_id("call_"),
                    name=name,
                    arguments=_json_object(_get(function_call, "args") or {}),
                    thought_signature=str(thought_signature) if thought_signature else None,
                )
            )
    usage_raw = _get(raw, "usageMetadata") or {}
    prompt = int(_get(usage_raw, "promptTokenCount", 0) or 0)
    completion = int(_get(usage_raw, "candidatesTokenCount", 0) or 0)
    thinking_content = "\n".join(thinking_parts) if thinking_parts else None
    final_text = "\n".join(text_parts) if text_parts else None
    return LlmResponse(
        message=Message.assistant(final_text, calls, thinking_content=thinking_content),
        usage=Usage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=int(_get(usage_raw, "totalTokenCount", prompt + completion) or 0),
        ),
        finish_reason=_get(candidate, "finishReason"),
    )


class CustomLlm(BaseLlm):
    """Provider-neutral direct REST adapter for Azure OpenAI Chat Completions, Gemini, or OpenAI."""

    def __init__(
        self,
        config: LlmConfig,
        *,
        backend: str = "azure",
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        completion_fn: Any = None,
    ) -> None:
        normalized_backend = backend.removeprefix("custom_")
        if normalized_backend not in {"azure", "gemini", "openai"}:
            raise ConfigurationError(f"Unsupported custom LLM backend: {backend!r}")
        if not api_key and completion_fn is None:
            # Only warn or allow if a completion_fn is provided for testing
            pass
        self.config = config
        self.model_name = config.model
        self.backend = normalized_backend
        self._api_key = api_key or ""
        self._transport = transport
        self._completion_fn = completion_fn

    async def generate(self, request: LlmRequest) -> LlmResponse:
        if self._completion_fn is not None:
            import inspect

            try:
                payload = self._azure_payload(request)
                payload["model"] = self.model_name
                payload["api_key"] = self._api_key
                payload["timeout"] = self.config.timeout_sec
                res = self._completion_fn(**payload)
                if inspect.isawaitable(res):
                    res = await res
                if isinstance(res, LlmResponse):
                    return res
                return _from_openai_response(res)
            except TypeError:
                res = self._completion_fn(request)
                if inspect.isawaitable(res):
                    res = await res
                return res if isinstance(res, LlmResponse) else _from_openai_response(res)

        if not self._api_key:
            raise ConfigurationError(f"An API key is required for the {self.backend} provider.")

        try:
            async with httpx.AsyncClient(
                timeout=self.config.timeout_sec or 60.0,
                transport=self._transport,
            ) as client:
                if self.backend == "azure":
                    response = await client.post(
                        self._azure_url(),
                        headers={"api-key": self._api_key, "Content-Type": "application/json"},
                        json=self._azure_payload(request),
                    )
                    response.raise_for_status()
                    return _from_openai_response(response.json())
                elif self.backend == "openai":
                    response = await client.post(
                        self._openai_url(),
                        headers={
                            "Authorization": f"Bearer {self._api_key}",
                            "Content-Type": "application/json",
                        },
                        json=self._openai_payload(request),
                    )
                    response.raise_for_status()
                    return _from_openai_response(response.json())
                response = await client.post(
                    self._gemini_url(),
                    headers={"x-goog-api-key": self._api_key, "Content-Type": "application/json"},
                    json=self._gemini_payload(request),
                )
                response.raise_for_status()
                return _from_gemini_response(response.json())
        except (LlmError, ConfigurationError):
            raise
        except httpx.HTTPStatusError as exc:
            # Do not include request URLs: Gemini keys must never appear in URLs/logs.
            status = exc.response.status_code
            detail = exc.response.text[:1000]
            raise LlmError(f"{self.backend} API returned HTTP {status}: {detail}") from exc
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise LlmError(f"{type(exc).__name__} calling {self.backend} model {self.model_name}.") from exc
        except (ValueError, TypeError, KeyError) as exc:
            raise LlmError(f"Invalid response from {self.backend} model {self.model_name}: {exc}") from exc
        except Exception as exc:
            raise LlmError(
                f"{type(exc).__name__} calling {self.backend} model {self.model_name}: {exc}"
            ) from exc

    def _azure_url(self) -> str:
        endpoint = (self.config.api_base or "").rstrip("/")
        if not endpoint:
            raise ConfigurationError("api_base (Azure OpenAI endpoint) is required for custom_azure.")
        api_version = self.config.extra.get("api_version")
        if not api_version:
            raise ConfigurationError("extra['api_version'] is required for custom_azure.")
        deployment_name = self.config.model.removeprefix("azure/")
        deployment = quote(deployment_name, safe="")
        ver = quote(str(api_version), safe="")
        return f"{endpoint}/openai/deployments/{deployment}/chat/completions?api-version={ver}"

    def _azure_payload(self, request: LlmRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {"messages": _openai_messages(request.messages)}
        is_reasoning = is_reasoning_model(self.config.model) or self.config.reasoning_effort is not None
        if is_reasoning:
            payload["temperature"] = 1
            if self.config.max_tokens is not None:
                payload["max_completion_tokens"] = self.config.max_tokens
            if self.config.reasoning_effort:
                payload["reasoning_effort"] = self.config.reasoning_effort
        else:
            if self.config.temperature is not None:
                payload["temperature"] = self.config.temperature
            if self.config.max_tokens is not None:
                payload["max_tokens"] = self.config.max_tokens
        for key, value in self.config.extra.items():
            if key not in {"api_version", "backend"}:
                payload[key] = value
        if request.tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ]
        return payload

    def _openai_url(self) -> str:
        base = (self.config.api_base or "https://api.openai.com/v1").rstrip("/")
        return f"{base}/chat/completions"

    def _openai_payload(self, request: LlmRequest) -> dict[str, Any]:
        payload = self._azure_payload(request)
        model_name = self.config.model.removeprefix("openai/")
        payload["model"] = model_name
        return payload

    def _gemini_url(self) -> str:
        base = (self.config.api_base or _DEFAULT_GEMINI_BASE).rstrip("/")
        model_name = self.config.model.removeprefix("gemini/")
        return f"{base}/models/{quote(model_name, safe='')}:generateContent"

    def _gemini_payload(self, request: LlmRequest) -> dict[str, Any]:
        system_instruction, contents = _gemini_contents(request.messages)
        payload: dict[str, Any] = {"contents": contents}
        if system_instruction:
            payload["systemInstruction"] = system_instruction
        generation: dict[str, Any] = {}
        if self.config.temperature is not None:
            generation["temperature"] = self.config.temperature
        if self.config.max_tokens is not None:
            generation["maxOutputTokens"] = self.config.max_tokens
        for key, value in self.config.extra.items():
            if key not in {"api_version", "backend"}:
                generation[key] = value
        if self.config.thinking_budget_tokens is not None:
            generation["thinkingConfig"] = {"thinkingBudget": self.config.thinking_budget_tokens}
        if generation:
            payload["generationConfig"] = generation
        if request.tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": _gemini_schema(tool.parameters),
                        }
                        for tool in request.tools
                    ]
                }
            ]
        return payload


# Public helpers
from_openai_response = _from_openai_response
to_openai_messages = _openai_messages


def register_custom_providers() -> None:
    """Register agentforge's native direct providers.

    Factories are stateless: credentials are resolved at build time through agentforge's
    ``api_key_env`` secret lookup. This keeps multiple settings/configurations isolated.
    """

    @register_provider("custom_azure")
    @register_provider("azure")
    def _azure_factory(config: LlmConfig) -> BaseLlm:
        return CustomLlm(config, backend="azure", api_key=config.resolve_api_key() or "")

    @register_provider("custom_gemini")
    @register_provider("gemini")
    def _gemini_factory(config: LlmConfig) -> BaseLlm:
        return CustomLlm(config, backend="gemini", api_key=config.resolve_api_key() or "")

    @register_provider("custom_openai")
    @register_provider("openai")
    def _openai_factory(config: LlmConfig) -> BaseLlm:
        return CustomLlm(config, backend="openai", api_key=config.resolve_api_key() or "")

    @register_provider("custom")
    @register_provider("custom_adapter")
    @register_provider("litellm")
    def _custom_factory(config: LlmConfig) -> BaseLlm:
        backend = config.extra.get("backend")
        if not backend:
            lower = config.model.lower()
            if (
                "azure" in lower
                or config.extra.get("api_version")
                or "openai.azure.com" in (config.api_base or "")
            ):
                backend = "azure"
            elif "gemini" in lower:
                backend = "gemini"
            elif "openai" in lower or "gpt" in lower:
                backend = "openai"
            else:
                backend = "azure"
        return CustomLlm(config, backend=backend, api_key=config.resolve_api_key() or "")


# Make provider names available as soon as this module is imported.
register_custom_providers()
