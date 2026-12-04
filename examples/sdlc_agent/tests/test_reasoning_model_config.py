from agentforge.models.config import LlmConfig, is_reasoning_model
from examples.sdlc_agent.configs.settings import get_sdlc_agent_model


def test_is_reasoning_model_o3mini():
    assert is_reasoning_model("o3-mini") is True
    assert is_reasoning_model("openai/o3-mini") is True
    assert is_reasoning_model("o1-preview") is True
    assert is_reasoning_model("o4-mini") is True


def test_is_reasoning_model_gpt4o():
    assert is_reasoning_model("gpt-4o") is False
    assert is_reasoning_model("openai/gpt-4o-mini") is False
    assert is_reasoning_model("claude-3-5-sonnet") is False


def test_is_reasoning_model_deepseek():
    assert is_reasoning_model("deepseek-r1") is True
    assert is_reasoning_model("deepseek/deepseek-r1-distill-llama-70b") is True


def test_is_reasoning_model_gemini_thinking():
    assert is_reasoning_model("gemini-2.0-flash-thinking-exp") is True
    assert is_reasoning_model("gemini-2.5-pro") is True
    assert is_reasoning_model("gemini-1.5-pro") is False


def test_llmconfig_reasoning_effort_default():
    cfg = LlmConfig(model="gpt-4o")
    assert cfg.reasoning_effort is None
    assert cfg.thinking_budget_tokens is None
    assert cfg.emit_thinking_events is True


def test_llmconfig_reasoning_effort_set():
    cfg = LlmConfig(model="o3-mini", reasoning_effort="high")
    assert cfg.reasoning_effort == "high"


def test_get_sdlc_agent_model_env_vars(monkeypatch):
    monkeypatch.setenv("agentforge_PROVIDER", "")
    monkeypatch.setenv("SDLC_MODEL_USER_STORIES", "o3-mini")
    monkeypatch.setenv("SDLC_MODEL_USER_STORY_REASONING_EFFORT", "high")
    monkeypatch.setenv("SDLC_MODEL_THINKING_BUDGET", "8000")

    cfg = get_sdlc_agent_model("user_stories")
    assert isinstance(cfg, LlmConfig)
    assert cfg.model == "o3-mini"
    assert cfg.reasoning_effort == "high"
    assert cfg.thinking_budget_tokens == 8000
