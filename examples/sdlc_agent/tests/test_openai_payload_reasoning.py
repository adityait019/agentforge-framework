from agentforge.models.base import LlmRequest, Message
from agentforge.models.config import LlmConfig
from agentforge.models.custom_adapter import CustomLlm


def _build_request() -> LlmRequest:
    return LlmRequest(messages=[Message.user("Hello")])


def test_o3mini_uses_max_completion_tokens():
    cfg = LlmConfig(model="o3-mini", max_tokens=2048, temperature=0.0)
    llm = CustomLlm(cfg, backend="openai", api_key="sk-fake")
    payload = llm._openai_payload(_build_request())

    assert "max_completion_tokens" in payload
    assert payload["max_completion_tokens"] == 2048
    assert "max_tokens" not in payload


def test_o3mini_temperature_is_1():
    cfg = LlmConfig(model="o3-mini", temperature=0.0)
    llm = CustomLlm(cfg, backend="openai", api_key="sk-fake")
    payload = llm._openai_payload(_build_request())

    assert payload["temperature"] == 1


def test_o3mini_reasoning_effort_in_payload():
    cfg = LlmConfig(model="o3-mini", reasoning_effort="high")
    llm = CustomLlm(cfg, backend="openai", api_key="sk-fake")
    payload = llm._openai_payload(_build_request())

    assert payload["reasoning_effort"] == "high"


def test_gpt4o_uses_max_tokens():
    cfg = LlmConfig(model="gpt-4o", max_tokens=1024, temperature=0.2)
    llm = CustomLlm(cfg, backend="openai", api_key="sk-fake")
    payload = llm._openai_payload(_build_request())

    assert "max_tokens" in payload
    assert payload["max_tokens"] == 1024
    assert "max_completion_tokens" not in payload


def test_gpt4o_temperature_unchanged():
    cfg = LlmConfig(model="gpt-4o", temperature=0.2)
    llm = CustomLlm(cfg, backend="openai", api_key="sk-fake")
    payload = llm._openai_payload(_build_request())

    assert payload["temperature"] == 0.2
    assert "reasoning_effort" not in payload
