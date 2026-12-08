"""Tests for opt-in content capture on spans and per-model cost."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentforge import Agent, Message, MockLlm, Runner, tool, tool_call
from agentforge.tracing import (
    GEN_AI_COMPLETION,
    GEN_AI_PROMPT,
    GEN_AI_USAGE_COST_USD,
    InMemorySpanExporter,
    SpanKind,
    agentforge_TOOL_RESULT,
    capture_messages,
    clear_model_prices,
    clip,
    configure_content_capture,
    content_capture_enabled,
    estimate_cost_usd,
    load_model_prices,
    model_price,
    register_model_price,
    reset_content_capture,
    tracer,
)
from agentforge.tracing.content import DEFAULT_MAX_CHARS, ENV_ENABLE, ENV_MAX_CHARS, content_max_chars


@pytest.fixture(autouse=True)
def _clean_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv(ENV_ENABLE, raising=False)
    monkeypatch.delenv(ENV_MAX_CHARS, raising=False)
    reset_content_capture()
    clear_model_prices()
    yield
    reset_content_capture()
    clear_model_prices()


@tool
def lookup(q: str, api_key: str = "") -> str:
    """Look something up."""
    return f"result for {q}"


async def _run(llm: MockLlm, message: str = "hi", *, tools=(lookup,), session_id: str = "ses_c") -> list:
    exporter = InMemorySpanExporter()
    tracer.add_exporter(exporter)
    try:
        agent = Agent(name="bot", model=llm, instruction="Be brief.", tools=list(tools))
        async for _ in Runner(agent=agent).run_stream(message, session_id=session_id):
            pass
        return exporter.get_finished_spans()
    finally:
        tracer.remove_exporter(exporter)


def _by_kind(spans, kind: SpanKind):
    return [s for s in spans if s.kind == kind]


# ---- content capture ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_content_is_not_captured_by_default():
    spans = await _run(MockLlm([tool_call("lookup", q="x"), "done"]))
    for s in _by_kind(spans, SpanKind.LLM):
        assert GEN_AI_PROMPT not in s.attributes and GEN_AI_COMPLETION not in s.attributes
    assert agentforge_TOOL_RESULT not in _by_kind(spans, SpanKind.TOOL)[0].attributes


@pytest.mark.asyncio
async def test_prompt_completion_and_tool_result_are_captured_when_enabled():
    configure_content_capture(enabled=True)
    spans = await _run(MockLlm([tool_call("lookup", q="x"), "all done"]), message="find x")

    first, second = _by_kind(spans, SpanKind.LLM)
    prompt = first.attributes[GEN_AI_PROMPT]
    assert [m["role"] for m in prompt] == ["system", "user"]
    assert prompt[0]["content"] == "Be brief."
    assert prompt[1]["content"] == "find x"
    assert first.attributes[GEN_AI_COMPLETION]["tool_calls"][0]["name"] == "lookup"

    # the second call sees the whole conversation so far, tool result included
    roles = [m["role"] for m in second.attributes[GEN_AI_PROMPT]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert second.attributes[GEN_AI_COMPLETION]["content"] == "all done"

    (tool_span,) = _by_kind(spans, SpanKind.TOOL)
    assert tool_span.attributes[agentforge_TOOL_RESULT] == "result for x"


@pytest.mark.asyncio
async def test_secrets_under_sensitive_keys_are_redacted_in_captured_prompts():
    configure_content_capture(enabled=True)
    spans = await _run(MockLlm([tool_call("lookup", q="x", api_key="sk-live-123456"), "ok"]))

    second = _by_kind(spans, SpanKind.LLM)[1]
    dumped = json.dumps(second.attributes[GEN_AI_PROMPT])
    assert "sk-live-123456" not in dumped
    assert "[REDACTED]" in dumped


@pytest.mark.asyncio
async def test_prompt_is_recorded_even_when_the_model_call_fails():
    configure_content_capture(enabled=True)
    spans = await _run(MockLlm([]), message="will fail")  # MockLlm raises: no scripted reply

    (llm_span,) = _by_kind(spans, SpanKind.LLM)
    assert llm_span.attributes[GEN_AI_PROMPT][-1]["content"] == "will fail"
    assert GEN_AI_COMPLETION not in llm_span.attributes


@pytest.mark.asyncio
async def test_long_tool_results_are_clipped():
    configure_content_capture(enabled=True, max_chars=10)

    @tool
    def big() -> str:
        """Return a lot of text."""
        return "x" * 100

    spans = await _run(MockLlm([tool_call("big"), "ok"]), tools=(big,))
    result = _by_kind(spans, SpanKind.TOOL)[0].attributes[agentforge_TOOL_RESULT]
    assert result.startswith("x" * 10) and result.endswith("[+90 chars]")


def test_settings_precedence_env_then_explicit(monkeypatch: pytest.MonkeyPatch):
    assert content_capture_enabled() is False and content_max_chars() == DEFAULT_MAX_CHARS
    monkeypatch.setenv(ENV_ENABLE, "true")
    monkeypatch.setenv(ENV_MAX_CHARS, "123")
    assert content_capture_enabled() is True and content_max_chars() == 123
    configure_content_capture(enabled=False, max_chars=5)  # explicit settings beat the environment
    assert content_capture_enabled() is False and content_max_chars() == 5
    reset_content_capture()
    assert content_capture_enabled() is True
    with pytest.raises(ValueError):
        configure_content_capture(max_chars=0)


def test_clip():
    assert clip(None) is None
    assert clip("short", 10) == "short"
    assert clip("abcdefghij", 4) == "abcd…[+6 chars]"


def test_capture_messages_keeps_system_prompt_and_latest_when_over_budget():
    configure_content_capture(max_chars=100)  # total budget = 800 chars
    msgs = [Message.system("SYSTEM")] + [Message.user(f"msg-{i:02d} " + "y" * 90) for i in range(40)]
    out = capture_messages(msgs)

    assert out[0]["content"] == "SYSTEM"
    assert out[1]["omitted"] > 0 and "omitted" in out[1]["content"]
    assert out[-1]["content"].startswith("msg-39")  # the latest message always survives
    assert len(out) < len(msgs)
    assert out[1]["omitted"] + (len(out) - 2) == 40  # nothing lost without being counted


def test_capture_messages_small_prompt_is_untouched():
    out = capture_messages([Message.system("s"), Message.user("u")])
    assert out == [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


# ---- cost ---------------------------------------------------------------------------------------


def test_no_built_in_prices():
    assert model_price("gpt-4o") is None
    assert estimate_cost_usd("gpt-4o", 1000, 1000) is None
    assert estimate_cost_usd(None, 1, 1) is None


def test_prices_match_by_longest_prefix_case_insensitively():
    register_model_price("big-model", prompt_per_m=1.0, completion_per_m=2.0)
    register_model_price("big-model-mini", prompt_per_m=0.1, completion_per_m=0.2)

    assert model_price("Big-Model-2025") == (1.0, 2.0)
    assert model_price("big-model-mini-v2") == (0.1, 0.2)
    assert model_price("other") is None
    assert estimate_cost_usd("big-model", 2_000_000, 1_000_000) == pytest.approx(4.0)


def test_negative_prices_are_rejected():
    with pytest.raises(ValueError):
        register_model_price("m", prompt_per_m=-1, completion_per_m=1)


def test_load_model_prices_from_json(tmp_path: Path):
    f = tmp_path / "prices.json"
    f.write_text(json.dumps({"m-a": [1, 2], "m-b": [3, 4]}))
    assert load_model_prices(f) == 2
    assert model_price("m-b-x") == (3.0, 4.0)


@pytest.mark.asyncio
async def test_llm_spans_get_a_cost_only_when_the_model_has_a_price():
    spans = await _run(MockLlm(["hello"]))
    assert GEN_AI_USAGE_COST_USD not in _by_kind(spans, SpanKind.LLM)[0].attributes

    # MockLlm reports 1 prompt + 1 completion token per call
    register_model_price("mock", prompt_per_m=1_000_000, completion_per_m=2_000_000)
    spans = await _run(MockLlm(["hello"]))
    assert _by_kind(spans, SpanKind.LLM)[0].attributes[GEN_AI_USAGE_COST_USD] == pytest.approx(3.0)
