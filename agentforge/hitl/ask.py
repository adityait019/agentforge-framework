"""ask_human: lets the model ask the person a question in the middle of a run."""

from typing import Any

from pydantic import BaseModel, Field

from agentforge.models.base import ToolSpec
from agentforge.tools.base import BaseTool, ToolContext


class AskHumanArgs(BaseModel):
    question: str = Field(min_length=1)
    options: list[str] | None = None


class AskHumanTool(BaseTool):
    """Added automatically when an Agent has an `input_handler`. The agent, not this class,
    carries out the request, because it may pause the run."""

    name = "ask_human"
    description = (
        "Ask the human a question when you need information, a decision or a clarification that "
        "you cannot determine yourself. Do not guess missing details; ask. Returns their answer."
    )

    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=self.description,
            parameters={
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "A single, specific question."},
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional suggested answers.",
                    },
                },
                "required": ["question"],
            },
        )

    def validate_arguments(self, arguments: dict[str, Any]) -> AskHumanArgs:
        return AskHumanArgs.model_validate(arguments)

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> Any:
        raise RuntimeError("ask_human is carried out by the Agent")
