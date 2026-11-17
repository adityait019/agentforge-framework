"""LiteLLM adapter: one interface to OpenAI, Anthropic, Azure, Bedrock, Ollama, ..."""
import json
from collections.abc import Awaitable, Callable
from typing import Any

from agentforge._ids import new_id
from agentforge.errors import LlmError
from agentforge.models.base import (
    BaseLlm,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
    Usage,
)
from agentforge.models.config import LlmConfig, is_reasoning_model

type CompletionFn = Callable[..., Awaitable[Any]]


def to_openai_messages(messages: list[Message]) -> list[dict[str, Any]]:
    """Convert our Message objects to the OpenAI API format (LiteLLM uses this format for all providers)."""
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "assistant":
            item: dict[str, Any] = {"role": "assistant", "content": m.content}
            if m.tool_calls:
                item["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                    }
                    for tc in m.tool_calls
                ]
            out.append(item)
        elif m.role == "tool":
            out.append(
                {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content or ""}
            )
        else:
            out.append({"role": m.role, "content": m.content or ""})
    return out


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Read `key` from a dict or an object (LiteLLM returns objects, tests may use dicts)."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def from_openai_response(raw: Any) -> LlmResponse:
    """Convert a LiteLLM/OpenAI response to our LlmResponse format."""
    choices = _get(raw, "choices") or []
    if not choices:
        raise LlmError("Model returned no choices.")
    choice = choices[0]
    msg = _get(choice, "message")
    if msg is None:
        raise LlmError("Model response has no message.")

    thinking_content = _get(msg, "reasoning_content")
    content = _get(msg, "content")

    # DeepSeek-R1: thinking in <think>...</think> tags within content
    if thinking_content is None and content:
        import re
        m = re.match(r"\s*<think>(.*?)</think>\s*(.*)", content, re.DOTALL)
        if m:
            thinking_content = m.group(1).strip()
            content = m.group(2).strip() or None

    calls: list[ToolCall] = []
    for tc in _get(msg, "tool_calls") or []:
        fn = _get(tc, "function")
        raw_args = _get(fn, "arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
        except (ValueError, TypeError):
            # Let argument validation report this back to the model so it can retry.
            args = {"_raw_arguments": str(raw_args)}
        calls.append(
            ToolCall(id=_get(tc, "id") or new_id("call_"), name=_get(fn, "name"), arguments=args)
        )

    usage_raw = _get(raw, "usage")
    usage = Usage(
        prompt_tokens=_get(usage_raw, "prompt_tokens", 0) or 0,
        completion_tokens=_get(usage_raw, "completion_tokens", 0) or 0,
        total_tokens=_get(usage_raw, "total_tokens", 0) or 0,
    )
    return LlmResponse(
        message=Message.assistant(content, calls, thinking_content=thinking_content),
        usage=usage,
        finish_reason=_get(choice, "finish_reason"),
    )


class LiteLlm(BaseLlm):
    def __init__(
        self,
        config: LlmConfig,
        *,
        api_key: str | None = None,
        completion_fn: CompletionFn | None = None,
    ) -> None:
        self.config = config
        self.model_name = config.model
        self._api_key = api_key
        self._completion = completion_fn
        if completion_fn is None:
            from agentforge.models.custom_adapter import CustomLlm
            is_azure = "azure" in config.model.lower() or config.extra.get("api_version")
            backend = "azure" if is_azure else "openai"
            self._custom: CustomLlm | None = CustomLlm(config, backend=backend, api_key=api_key or "")
        else:
            self._custom = None

    async def generate(self, request: LlmRequest) -> LlmResponse:
        cfg = self.config
        is_reasoning = is_reasoning_model(cfg.model) or cfg.reasoning_effort is not None
        kwargs: dict[str, Any] = {
            "model": cfg.model,
            "messages": to_openai_messages(request.messages),
            "timeout": cfg.timeout_sec,
            **cfg.extra,
        }
        if is_reasoning:
            kwargs["temperature"] = 1
            if cfg.max_tokens is not None:
                kwargs["max_completion_tokens"] = cfg.max_tokens
            if cfg.reasoning_effort:
                kwargs["reasoning_effort"] = cfg.reasoning_effort
        else:
            if cfg.temperature is not None:
                kwargs["temperature"] = cfg.temperature
            if cfg.max_tokens is not None:
                kwargs["max_tokens"] = cfg.max_tokens
        if cfg.api_base:
            kwargs["api_base"] = cfg.api_base
        if self._api_key:
            kwargs["api_key"] = self._api_key
        if request.tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in request.tools
            ]
        if self._completion is None:
            assert self._custom is not None
            return await self._custom.generate(request)
        try:
            raw = await self._completion(**kwargs)
        except Exception as exc:
            raise LlmError(f"{type(exc).__name__} from {cfg.model}: {exc}") from exc
        return from_openai_response(raw)
