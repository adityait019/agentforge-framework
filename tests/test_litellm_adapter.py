import json
from types import SimpleNamespace as NS

import pytest

from agentforge import Agent, LlmConfig, LlmError, Message, tool
from agentforge.models.base import LlmRequest, ToolCall, ToolSpec
from agentforge.models.litellm_adapter import LiteLlm, from_openai_response, to_openai_messages


def fake_response(content=None, tool_calls=None, usage=(3, 4)):
    return NS(
        choices=[NS(message=NS(content=content, tool_calls=tool_calls), finish_reason="stop")],
        usage=NS(prompt_tokens=usage[0], completion_tokens=usage[1], total_tokens=sum(usage)),
    )


def test_to_openai_messages():
    msgs = [
        Message.system("sys"),
        Message.user("hi"),
        Message.assistant(tool_calls=[ToolCall(id="c1", name="add", arguments={"a": 1})]),
        Message.tool_result(ToolCall(id="c1", name="add"), "1"),
        Message.assistant("done"),
    ]
    out = to_openai_messages(msgs)
    assert out[0] == {"role": "system", "content": "sys"}
    assert out[2]["tool_calls"][0]["function"] == {"name": "add", "arguments": '{"a": 1}'}
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": "1"}
    assert out[4] == {"role": "assistant", "content": "done"}


def test_from_openai_response_text_and_tools():
    r = from_openai_response(fake_response("hello"))
    assert r.message.content == "hello" and r.usage.total_tokens == 7 and r.finish_reason == "stop"

    tc = NS(id="c9", function=NS(name="add", arguments='{"a": 1, "b": 2}'))
    r = from_openai_response(fake_response(None, [tc]))
    assert r.message.tool_calls == [ToolCall(id="c9", name="add", arguments={"a": 1, "b": 2})]


def test_malformed_tool_arguments_are_preserved_for_retry():
    tc = NS(id=None, function=NS(name="add", arguments="{oops"))
    call = from_openai_response(fake_response(None, [tc])).message.tool_calls[0]
    assert call.arguments == {"_raw_arguments": "{oops"}
    assert call.id.startswith("call_")  # generated when provider omits it


def test_dict_style_responses_and_empty_choices():
    raw = {"choices": [{"message": {"content": "x"}, "finish_reason": "stop"}]}
    assert from_openai_response(raw).message.content == "x"
    with pytest.raises(LlmError):
        from_openai_response({"choices": []})


async def test_generate_builds_kwargs_and_wraps_errors():
    seen = {}

    async def fake_completion(**kw):
        seen.update(kw)
        return fake_response("ok")

    cfg = LlmConfig(model="openai/gpt-4o-mini", temperature=0.1, max_tokens=50, extra={"top_p": 0.9})
    llm = LiteLlm(cfg, api_key="sk-test", completion_fn=fake_completion)
    tools = [ToolSpec(name="t", description="d", parameters={"type": "object", "properties": {}})]
    await llm.generate(LlmRequest(messages=[Message.user("hi")], tools=tools))
    assert seen["model"] == "openai/gpt-4o-mini" and seen["temperature"] == 0.1
    assert seen["max_tokens"] == 50 and seen["top_p"] == 0.9 and seen["api_key"] == "sk-test"
    assert seen["tools"][0]["function"]["name"] == "t"
    assert seen["timeout"] == 60.0

    async def failing(**kw):
        raise TimeoutError("slow")

    with pytest.raises(LlmError, match="TimeoutError"):
        await LiteLlm(cfg, completion_fn=failing).generate(LlmRequest(messages=[]))


async def test_agent_end_to_end_through_adapter():
    """Full loop: Agent -> LiteLlm adapter -> (fake) provider, with a real tool call."""
    calls = iter(
        [
            fake_response(
                None,
                [NS(id="c1", function=NS(name="add", arguments=json.dumps({"a": 2, "b": 3})))],
            ),
            fake_response("It is 5."),
        ]
    )

    async def fake_completion(**kw):
        return next(calls)

    @tool
    def add(a: int, b: int) -> int:
        """Add."""
        return a + b

    llm = LiteLlm(LlmConfig(model="x/y"), completion_fn=fake_completion)
    result = await Agent(model=llm, name="a", tools=[add]).run("2+3")
    assert result.text == "It is 5."
