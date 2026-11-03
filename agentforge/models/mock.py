"""MockLlm: scripted responses for tests and offline demos (no network, no API key)."""
from collections.abc import Callable, Iterable
from typing import Any

from agentforge._ids import new_id
from agentforge.errors import LlmError
from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse, Message, ToolCall, Usage

type MockReply = str | Message | LlmResponse | Callable[[LlmRequest], str | Message | LlmResponse]


def tool_call(name: str, /, **arguments: Any) -> Message:
    """Build an assistant message that calls one tool: `tool_call("add", a=1, b=2)`.

    `name` is positional-only, so a tool argument may itself be called `name`.
    """
    return Message.assistant(tool_calls=[ToolCall(id=new_id("call_"), name=name, arguments=arguments)])


def tool_calls(*calls: tuple[str, dict[str, Any]]) -> Message:
    """Several tool calls in one assistant turn: `tool_calls(("a", {...}), ("b", {...}))`."""
    return Message.assistant(
        tool_calls=[ToolCall(id=new_id("call_"), name=n, arguments=a) for n, a in calls]
    )


class MockLlm(BaseLlm):
    """Returns the scripted replies in order. Every request it receives is kept in `.requests`."""

    def __init__(self, replies: Iterable[MockReply], *, model_name: str = "mock") -> None:
        self._replies = list(replies)
        self._index = 0
        self.model_name = model_name
        self.requests: list[LlmRequest] = []

    async def generate(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        if self._index >= len(self._replies):
            raise LlmError("MockLlm ran out of scripted replies.")
        reply = self._replies[self._index]
        self._index += 1
        if callable(reply):
            reply = reply(request)
        if isinstance(reply, str):
            reply = Message.assistant(reply)
        if isinstance(reply, Message):
            usage = Usage(prompt_tokens=1, completion_tokens=1, total_tokens=2)
            reply = LlmResponse(message=reply, usage=usage)
        return reply
