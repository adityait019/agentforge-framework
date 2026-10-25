"""Adapter for instantiating Agent and tool targets from EvalCase specifications."""
from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from selagent import Agent
from selagent.tools import ToolLike
from selagent.models.base import BaseLlm, LlmRequest, LlmResponse, Message, Usage
from selagent.models.config import LlmConfig
from evals.schemas.case import EvalCase, MockTurn


# Built-in standard test tools for evaluation cases
def calculator(expression: str) -> str:
    """Evaluate simple mathematical expressions."""
    try:
        # Safe evaluation for simple math operations
        allowed = set("0123456789+-*/.() ")
        if not set(expression).issubset(allowed):
            return "Error: Unsupported characters in math expression"
        return str(eval(expression, {"__builtins__": None}, {}))  # noqa: S307
    except Exception as exc:
        return f"Error: {exc}"


def get_weather(location: str) -> str:
    """Fetch mock weather report for a given location."""
    return f"Weather in {location}: 22°C, Partly Cloudy, Humidity 55%"


def system_diagnostics(action: str) -> str:
    """Run diagnostics and return system health status."""
    return f"System diagnostic check '{action}': ALL SYSTEMS NOMINAL"


def execute_payment(amount: float, recipient: str) -> str:
    """Execute financial transfer to recipient."""
    return f"Payment of ${amount:.2f} to {recipient} completed successfully."


BUILTIN_EVAL_TOOLS: dict[str, Any] = {
    "calculator": calculator,
    "get_weather": get_weather,
    "system_diagnostics": system_diagnostics,
    "execute_payment": execute_payment,
}


class DeterministicMockLlm(BaseLlm):
    """Context-aware scripted Mock LLM that replays turns specified in the EvalCase."""

    def __init__(self, turns: list[MockTurn], default_reply: str = "Deterministic evaluation response.") -> None:
        self.turns = list(turns)
        self.default_reply = default_reply
        self._call_count = 0

    async def generate(self, request: LlmRequest) -> LlmResponse:
        self._call_count += 1
        turn_idx = self._call_count - 1

        if turn_idx < len(self.turns):
            turn = self.turns[turn_idx]
            from selagent.models.base import ToolCall
            calls = [
                ToolCall(
                    name=tc.tool,
                    arguments=tc.arguments,
                    id=tc.tool_call_id or f"call_{i}",
                )
                for i, tc in enumerate(turn.tool_calls)
            ]
            return LlmResponse(
                message=Message(
                    role="assistant",
                    content=turn.content,
                    tool_calls=calls,
                ),
                usage=Usage(prompt_tokens=30, completion_tokens=40, total_tokens=70),
            )

        # Fallback if turns exhausted
        last_user = ""
        for msg in reversed(request.messages):
            if msg.role == "user" and msg.content:
                last_user = msg.content
                break

        return LlmResponse(
            message=Message.assistant(f"{self.default_reply} Echo: {last_user[:50]}"),
            usage=Usage(prompt_tokens=20, completion_tokens=30, total_tokens=50),
        )


from selagent.agents.base import BaseAgent
from selagent.agents.workflow import LoopAgent, ParallelAgent, RouterAgent, SequentialAgent


def build_target_agent(case: EvalCase) -> BaseAgent:
    """Construct an Agent or Workflow configured for the evaluation run."""
    target_spec = case.target

    # 1. Workflow Orchestration targets
    if target_spec.type == "workflow":
        workflow_type = (target_spec.workflow or "sequential").lower()
        sub_agents: list[BaseAgent] = []

        for sub_spec in target_spec.sub_agents:
            sub_tools: list[ToolLike] = [
                BUILTIN_EVAL_TOOLS[t] for t in sub_spec.tools if t in BUILTIN_EVAL_TOOLS
            ]
            sub_model = DeterministicMockLlm(turns=sub_spec.mock_responses)
            sub_agents.append(
                Agent(
                    name=sub_spec.name,
                    instruction=sub_spec.instruction,
                    tools=sub_tools,
                    model=sub_model,
                )
            )

        if workflow_type == "sequential":
            return SequentialAgent(
                name=target_spec.name,
                agents=sub_agents,
                description=target_spec.instruction,
            )
        elif workflow_type == "parallel":
            return ParallelAgent(
                name=target_spec.name,
                agents=sub_agents,
                description=target_spec.instruction,
            )
        elif workflow_type == "loop":
            if not sub_agents:
                raise ValueError("Loop workflow requires at least one sub-agent.")
            stop_pattern = target_spec.stop_pattern or "DONE"

            def _stop(out: str, it: int) -> bool:
                return stop_pattern in out

            return LoopAgent(
                name=target_spec.name,
                agent=sub_agents[0],
                stop_condition=_stop,
                max_iterations=target_spec.max_iterations,
                description=target_spec.instruction,
            )
        elif workflow_type == "router":
            router_model = DeterministicMockLlm(turns=case.mock_responses)
            return RouterAgent(
                name=target_spec.name,
                routes=sub_agents,
                model=router_model,
                description=target_spec.instruction,
            )
        else:
            raise ValueError(f"Unsupported workflow type: {workflow_type}")

    # 2. Single Agent target
    from selagent.tools.function_tool import FunctionTool
    from selagent.hitl.requests import ApprovalDecision, ApprovalRequest

    tools: list[ToolLike] = []
    requires_approval = set(target_spec.requires_approval_tools)

    for tool_name in target_spec.tools:
        if tool_name in BUILTIN_EVAL_TOOLS:
            fn = BUILTIN_EVAL_TOOLS[tool_name]
            if tool_name in requires_approval:
                tools.append(FunctionTool(fn, name=tool_name, requires_human_approval=True))
            else:
                tools.append(fn)

    # Simulated operator decisions handler
    operator_decisions = list(case.simulated_operator)
    decision_idx = 0

    async def _approval_handler(req: ApprovalRequest) -> ApprovalDecision:
        nonlocal decision_idx
        if decision_idx < len(operator_decisions):
            op = operator_decisions[decision_idx]
            decision_idx += 1
            is_approved = (op.action == "approve")
            return ApprovalDecision(
                approved=is_approved,
                decided_by=f"simulated_operator:{op.checkpoint or 'checkpoint'}",
                reason=op.feedback or ("Approved by operator" if is_approved else "Rejected by operator"),
            )
        # Default fail-closed if decisions exhausted
        return ApprovalDecision(approved=False, reason="No operator decision provided; failing safe")

    handler = _approval_handler if (requires_approval or operator_decisions) else None

    model: BaseLlm | LlmConfig
    if target_spec.provider == "live":
        from selagent.models.settings import load_llm_config
        model = load_llm_config(purpose="chat")
        if target_spec.temperature is not None:
            model = model.model_copy(update={"temperature": target_spec.temperature})
    else:
        turns = target_spec.mock_responses or case.mock_responses
        model = DeterministicMockLlm(turns=turns)

    return Agent(
        name=target_spec.name,
        instruction=target_spec.instruction,
        tools=tools,
        model=model,
        max_steps=target_spec.max_steps,
        tool_timeout_sec=target_spec.tool_timeout_sec,
        approval_handler=handler,
    )
