import json

import pytest

from agentforge import Agent, CustomLlm, LlmConfig, LlmSettings, Message, load_llm_config, tool
from agentforge.errors import ConfigurationError
from agentforge.models.base import LlmRequest, ToolCall
from agentforge.models.custom_adapter import (
    _from_gemini_response,
    _gemini_contents,
    from_openai_response,
    to_openai_messages,
)


def fake_openai_response(content=None, tool_calls=None, usage=(5, 10)):
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": tool_calls,
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": usage[0],
            "completion_tokens": usage[1],
            "total_tokens": sum(usage),
        },
    }


def test_openai_messages_and_response_parsing():
    msgs = [
        Message.system("system prompt"),
        Message.user("hello"),
        Message.assistant(tool_calls=[ToolCall(id="tc_1", name="search", arguments={"q": "pizza"})]),
        Message.tool_result(ToolCall(id="tc_1", name="search"), '{"status": "found"}'),
        Message.assistant("Done!"),
    ]
    formatted = to_openai_messages(msgs)
    assert formatted[0] == {"role": "system", "content": "system prompt"}
    assert formatted[1] == {"role": "user", "content": "hello"}
    assert formatted[2]["tool_calls"][0]["function"]["name"] == "search"
    assert formatted[3] == {"role": "tool", "tool_call_id": "tc_1", "content": '{"status": "found"}'}

    resp = from_openai_response(fake_openai_response("Here is your answer", usage=(4, 6)))
    assert resp.message.content == "Here is your answer"
    assert resp.usage.total_tokens == 10
    assert resp.finish_reason == "stop"


def test_gemini_contents_and_response_parsing():
    msgs = [
        Message.system("be concise"),
        Message.user("need help"),
        Message.assistant(tool_calls=[ToolCall(id="call_1", name="lookup", arguments={"id": "A-1"})]),
        Message.tool_result(ToolCall(id="call_1", name="lookup"), '{"item": "pizza"}'),
    ]
    sys_inst, contents = _gemini_contents(msgs)
    assert sys_inst == {"parts": [{"text": "be concise"}]}
    assert contents[0]["role"] == "user"
    assert contents[1]["role"] == "model"
    assert contents[1]["parts"][0]["functionCall"]["name"] == "lookup"

    gemini_raw = {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [{"text": "Gemini response text"}],
                },
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 12,
            "candidatesTokenCount": 8,
            "totalTokenCount": 20,
        },
    }
    resp = _from_gemini_response(gemini_raw)
    assert resp.message.content == "Gemini response text"
    assert resp.usage.total_tokens == 20
    assert resp.finish_reason == "STOP"


def test_gemini_thought_signature_roundtrip():
    raw = {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [
                        {
                            "functionCall": {"name": "add", "args": {"a": 1, "b": 2}},
                            "thoughtSignature": "sig-abc-123",
                        }
                    ],
                },
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3, "totalTokenCount": 8},
    }
    resp = _from_gemini_response(raw)
    assert resp.message.tool_calls[0].thought_signature == "sig-abc-123"
    _, contents = _gemini_contents([Message.user("hi"), resp.message])
    assert contents[1]["parts"][0]["thoughtSignature"] == "sig-abc-123"


def test_custom_llm_azure_url_strips_prefix():
    cfg = LlmConfig(
        model="azure/gpt-4o-prod",
        provider="custom_azure",
        api_base="https://mycorp.openai.azure.com",
        extra={"api_version": "2024-08-01-preview"},
    )
    llm = CustomLlm(cfg, backend="azure", api_key="test-key")
    url = llm._azure_url()
    assert "/deployments/gpt-4o-prod/" in url
    assert "api-version=2024-08-01-preview" in url


async def test_custom_llm_with_completion_fn():
    seen = {}

    async def fake_completion(**kw):
        seen.update(kw)
        return fake_openai_response("Response from fake completion")

    cfg = LlmConfig(model="azure/my-model", temperature=0.3, max_tokens=100)
    llm = CustomLlm(cfg, backend="azure", api_key="sk-test", completion_fn=fake_completion)
    req = LlmRequest(messages=[Message.user("hello")])
    res = await llm.generate(req)
    assert res.message.content == "Response from fake completion"
    assert seen["model"] == "azure/my-model"
    assert seen["temperature"] == 0.3


async def test_agent_end_to_end_with_custom_llm():
    calls = iter(
        [
            fake_openai_response(
                None,
                [
                    {
                        "id": "call_add",
                        "type": "function",
                        "function": {"name": "multiply", "arguments": json.dumps({"x": 6, "y": 7})},
                    }
                ],
            ),
            fake_openai_response("The product is 42."),
        ]
    )

    async def fake_completion(**kw):
        return next(calls)

    @tool
    def multiply(x: int, y: int) -> int:
        """Multiply two numbers."""
        return x * y

    llm = CustomLlm(
        LlmConfig(model="azure/gpt-4o", provider="custom_azure"),
        backend="azure",
        api_key="sk-test",
        completion_fn=fake_completion,
    )
    agent = Agent(model=llm, name="calc_agent", tools=[multiply])
    result = await agent.run("What is 6 * 7?")
    assert result.text == "The product is 42."


def test_llm_settings_azure_validation(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com/")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "secret-test-key")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-deploy")
    monkeypatch.setenv("AZURE_OPENAI_API_VERSION", "2024-08-01-preview")

    settings = LlmSettings()
    cfg = settings.to_llm_config()
    assert cfg.provider == "custom_azure"
    assert cfg.model == "gpt-4o-deploy"
    assert cfg.api_base == "https://example.openai.azure.com"
    assert cfg.api_key_env == "AZURE_OPENAI_API_KEY"

    # Masked dict masks secrets
    masked = settings.masked_dict()
    assert masked["azure_openai_api_key"] == "***REDACTED***"


def test_llm_settings_gemini_validation(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.0-flash")

    settings = LlmSettings()
    cfg = settings.to_llm_config()
    assert cfg.provider == "custom_gemini"
    assert cfg.model == "gemini-2.0-flash"
    assert cfg.api_key_env == "GEMINI_API_KEY"


def test_llm_settings_missing_credentials_raises(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "azure")
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_DEPLOYMENT", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_API_VERSION", raising=False)

    with pytest.raises(ConfigurationError):
        load_llm_config()
