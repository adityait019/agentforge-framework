"""Deterministic single-case runner for offline evaluation.

Executes an individual EvalCase against a target agent using agentforge's Runner,
capturing full execution traces via TraceRecorder without requiring live API keys.
"""

from __future__ import annotations

import asyncio
from typing import Any

from agentforge.evals.adapters.agent_adapter import build_target_agent
from agentforge.evals.runner.recorder import TraceRecorder
from agentforge.evals.schemas.case import EvalCase
from agentforge.evals.schemas.trace import ExecutionTrace
from agentforge.runner import Runner
from agentforge.tracing import (
    SpanKind,
    agentforge_EVAL_CASE_ID,
    agentforge_EVAL_TRIAL,
    agentforge_SESSION_ID,
    trace,
)


class CaseExecutionRunner:
    """Executes a single evaluation case and captures its trace."""

    def __init__(self, default_timeout_s: float = 30.0) -> None:
        self.default_timeout_s = default_timeout_s

    async def run_case(
        self,
        case: EvalCase,
        timeout_override_s: float | None = None,
        target_agent: Any = None,
        trial_index: int | None = None,
    ) -> ExecutionTrace:
        """Execute a case using Runner.run_stream and record all events into a trace."""
        recorder = TraceRecorder(case_id=case.id, session_id=case.input.session_id)
        timeout_s = (
            timeout_override_s
            or (case.expectations.max_latency_sec if case.expectations else None)
            or self.default_timeout_s
        )

        try:
            agent = target_agent if target_agent is not None else build_target_agent(case)
            runner = Runner(agent=agent, validate_config=False)

            session_id = recorder.session_id
            user_id = case.input.user_id

            async def _execute() -> None:
                # One span per case run: the agent / llm / tool spans nest under it, and its
                # trace id is stored on the ExecutionTrace so a result links to its span tree.
                with trace(
                    "eval.case",
                    kind=SpanKind.INTERNAL,
                    attributes={
                        agentforge_EVAL_CASE_ID: case.id,
                        agentforge_EVAL_TRIAL: trial_index if trial_index is not None else 0,
                        agentforge_SESSION_ID: session_id,
                    },
                ) as case_span:
                    recorder.tracer_trace_id = case_span.trace_id
                    async for evt in runner.run_stream(
                        message=case.input.prompt,
                        session_id=session_id,
                        user_id=user_id,
                    ):
                        recorder.record_event(evt)

            await asyncio.wait_for(_execute(), timeout=float(timeout_s))
            return recorder.build_trace(error=None)

        except TimeoutError:
            err_msg = f"Case execution timed out after {timeout_s}s"
            return recorder.build_trace(error=err_msg)
        except Exception as exc:
            err_msg = f"Case execution failed: {type(exc).__name__}: {str(exc)}"
            return recorder.build_trace(error=err_msg)
        finally:
            if case.teardown_hook:
                try:
                    from agentforge.evals.adapters.agent_adapter import import_symbol

                    hook_fn = import_symbol(case.teardown_hook)
                    if callable(hook_fn):
                        import inspect

                        if inspect.iscoroutinefunction(hook_fn):
                            await hook_fn()
                        else:
                            hook_fn()
                except Exception:
                    pass
