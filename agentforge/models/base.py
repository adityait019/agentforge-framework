"""Provider-neutral message types and the BaseLlm interface."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["system", "user", "assistant", "tool"]


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    thought_signature: str | None = None


class Message(BaseModel):
    role: Role
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None  # set on role="tool" messages
    name: str | None = None  # tool name on role="tool" messages
    thinking_content: str | None = None
    """Captured reasoning/chain-of-thought tokens. NEVER re-sent to the model."""

    @classmethod
    def system(cls, text: str) -> "Message":
        return cls(role="system", content=text)

    @classmethod
    def user(cls, text: str) -> "Message":
        return cls(role="user", content=text)

    @classmethod
    def assistant(
        cls,
        text: str | None = None,
        tool_calls: Sequence[ToolCall] = (),
        thinking_content: str | None = None,
    ) -> "Message":
        return cls(
            role="assistant",
            content=text,
            tool_calls=list(tool_calls),
            thinking_content=thinking_content,
        )

    @classmethod
    def tool_result(cls, call: ToolCall, content: str) -> "Message":
        return cls(role="tool", content=content, tool_call_id=call.id, name=call.name)


class ToolSpec(BaseModel):
    """What the model is told about a tool: name, description, JSON schema of arguments."""

    name: str
    description: str
    parameters: dict[str, Any]


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
        )


class LlmRequest(BaseModel):
    messages: list[Message]
    tools: list[ToolSpec] = Field(default_factory=list)


class LlmResponse(BaseModel):
    message: Message
    usage: Usage = Field(default_factory=Usage)
    finish_reason: str | None = None


class BaseLlm(ABC):
    """Implement this to add a new model provider."""

    model_name: str = "unknown"

    @abstractmethod
    async def generate(self, request: LlmRequest) -> LlmResponse:
        """Return one assistant message (text and/or tool calls). Raise LlmError on failure."""
