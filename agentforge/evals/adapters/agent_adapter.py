"""Adapter for instantiating Agent and tool targets from EvalCase specifications."""

from __future__ import annotations

from typing import Any

from agentforge import Agent
from agentforge.agents.base import BaseAgent
from agentforge.agents.workflow import LoopAgent, ParallelAgent, RouterAgent, SequentialAgent
from agentforge.evals.schemas.case import EvalCase, MockTurn
from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse, Message, Usage
from agentforge.models.config import LlmConfig
from agentforge.tools import ToolLike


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


def import_symbol(path: str) -> Any:
    """Import any object or callable by module path ('pkg.module:symbol' or 'pkg.module.symbol')."""
    import importlib

    if ":" in path:
        mod_name, attr_name = path.split(":", 1)
    elif "." in path:
        mod_name, attr_name = path.rsplit(".", 1)
    else:
        raise ValueError(f"Invalid import path '{path}'. Expected 'module:symbol' or 'module.symbol'.")
    mod = importlib.import_module(mod_name)
    return getattr(mod, attr_name)


def resolve_eval_tool(tool_name: str) -> Any:
    """Resolve a tool by name (from built-in test tools) or by Python import path."""
    if tool_name in BUILTIN_EVAL_TOOLS:
        return BUILTIN_EVAL_TOOLS[tool_name]

    # Try explicit module import (e.g. 'my_pkg.tools:my_tool' or 'my_pkg.tools.my_tool')
    if ":" in tool_name or "." in tool_name:
        try:
            return import_symbol(tool_name)
        except Exception as exc:
            raise ValueError(f"Failed to resolve tool '{tool_name}': {exc}") from exc

    return None


class DeterministicMockLlm(BaseLlm):
    """Context-aware scripted Mock LLM that replays turns specified in the EvalCase."""

    def __init__(
        self, turns: list[MockTurn], default_reply: str = "Deterministic evaluation response."
    ) -> None:
        self.turns = list(turns)
        self.default_reply = default_reply
        self._call_count = 0

    async def generate(self, request: LlmRequest) -> LlmResponse:
        self._call_count += 1
        turn_idx = self._call_count - 1

        if turn_idx < len(self.turns):
            turn = self.turns[turn_idx]
            from agentforge.models.base import ToolCall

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


def build_target_agent(case: EvalCase) -> BaseAgent:
    """Construct an Agent or Workflow configured for the evaluation run."""
    target_spec = case.target

    # 1. Workflow Orchestration targets
    # Execute setup hook if defined on the case
    if case.setup_hook:
        hook_fn = import_symbol(case.setup_hook)
        if callable(hook_fn):
            import inspect

            if inspect.iscoroutinefunction(hook_fn):
                import asyncio

                asyncio.run(hook_fn())
            else:
                hook_fn()

    # 1. Entrypoint Agent target (developer points directly to their Agent or factory)
    if target_spec.entrypoint:
        model: BaseLlm | LlmConfig
        if target_spec.provider == "live":
            from agentforge.models.settings import load_llm_config

            model = load_llm_config(purpose="chat")
            if target_spec.temperature is not None:
                model = model.model_copy(update={"temperature": target_spec.temperature})
        else:
            turns = target_spec.mock_responses or case.mock_responses
            model = DeterministicMockLlm(turns=turns)

        factory_or_agent = import_symbol(target_spec.entrypoint)
        if callable(factory_or_agent) and not isinstance(factory_or_agent, type):
            import inspect

            sig = inspect.signature(factory_or_agent)
            kwargs: dict[str, Any] = {}
            if "llm" in sig.parameters:
                kwargs["llm"] = model
            if "mode" in sig.parameters:
                kwargs["mode"] = "pause"
            res = factory_or_agent(**kwargs)
            # If the factory returns a wrapper or container with .agent attribute
            if hasattr(res, "agent"):
                agent = res.agent
                if isinstance(agent, BaseAgent):
                    return agent
            if isinstance(res, BaseAgent):
                return res
            raise TypeError(f"Target entrypoint '{target_spec.entrypoint}' must return an Agent instance.")
        if isinstance(factory_or_agent, BaseAgent):
            return factory_or_agent
        raise TypeError(
            f"Target entrypoint '{target_spec.entrypoint}' is not an Agent or callable returning an Agent."
        )

    # 2. Workflow Orchestration targets
    if target_spec.type == "workflow":
        workflow_type = (target_spec.workflow or "sequential").lower()
        sub_agents: list[BaseAgent] = []

        for sub_spec in target_spec.sub_agents:
            sub_tools: list[ToolLike] = [
                resolve_eval_tool(t) for t in sub_spec.tools if resolve_eval_tool(t) is not None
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
            router_model: BaseLlm | LlmConfig
            if target_spec.provider == "live":
                from agentforge.models.settings import load_llm_config

                router_model = load_llm_config(purpose="chat")
                if target_spec.temperature is not None:
                    router_model = router_model.model_copy(update={"temperature": target_spec.temperature})
            else:
                router_turns = target_spec.mock_responses or case.mock_responses
                router_model = DeterministicMockLlm(turns=router_turns)
            return RouterAgent(
                name=target_spec.name,
                agents=sub_agents,
                model=router_model,
                description=target_spec.instruction,
            )
        else:
            raise ValueError(f"Unsupported workflow type: {workflow_type}")

    # 3. Single Agent target
    from agentforge.hitl.requests import ApprovalDecision, ApprovalRequest
    from agentforge.tools.function_tool import FunctionTool

    tools: list[ToolLike] = []
    requires_approval = set(target_spec.requires_approval_tools)

    for tool_name in target_spec.tools:
        fn = resolve_eval_tool(tool_name)
        if fn is not None:
            if tool_name in requires_approval:
                from agentforge.tools.base import BaseTool

                if isinstance(fn, BaseTool):
                    fn.requires_human_approval = True
                    tools.append(fn)
                else:
                    tools.append(
                        FunctionTool(getattr(fn, "func", fn), name=tool_name, requires_human_approval=True)
                    )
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
            is_approved = op.action == "approve"
            return ApprovalDecision(
                approved=is_approved,
                decided_by=f"simulated_operator:{op.checkpoint or 'checkpoint'}",
                reason=op.feedback or ("Approved by operator" if is_approved else "Rejected by operator"),
            )
        # Default fail-closed if decisions exhausted
        return ApprovalDecision(approved=False, reason="No operator decision provided; failing safe")

    handler = _approval_handler if (requires_approval or operator_decisions) else None

    # Load custom approval policy if specified via Python module path
    custom_approval_policy = None
    if target_spec.approval_policy:
        custom_approval_policy = import_symbol(target_spec.approval_policy)

    agent_model: BaseLlm | LlmConfig
    if target_spec.provider == "live":
        from agentforge.models.settings import load_llm_config

        agent_model = load_llm_config(purpose="chat")
        if target_spec.temperature is not None:
            agent_model = agent_model.model_copy(update={"temperature": target_spec.temperature})
    else:
        turns = target_spec.mock_responses or case.mock_responses
        agent_model = DeterministicMockLlm(turns=turns)

    return Agent(
        name=target_spec.name,
        instruction=target_spec.instruction,
        tools=tools,
        model=agent_model,
        max_steps=target_spec.max_steps,
        tool_timeout_sec=target_spec.tool_timeout_sec,
        approval_handler=handler,
        approval_policy=custom_approval_policy,
    )
