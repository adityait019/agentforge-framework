"""Generator-Evaluator Refinement Loop.

Executes autonomous refinement cycles using native LoopAgent or automated evaluator
loops until the artifact satisfies quality gate thresholds or reaches maximum retries.
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator, Callable
from typing import Any, override

from agentforge import Agent, Runner
from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.agents.workflow import LoopAgent, _last_user_message, _make_emit_event, _run_child
from agentforge.errors import SubAgentError
from agentforge.events import Event, EventKind
from agentforge.models.base import Message
from examples.sdlc_agent.evaluators.crd_evaluator import EvaluationResult

logger = logging.getLogger("agentforge.sdlc.evaluator_loop")


def clean_markdown_fences(text: str) -> str:
    """Remove outer ```markdown ... ``` or ```md ... ``` wrappers added by LLMs so it renders as HTML."""
    if not text:
        return ""
    cleaned = text.strip()
    pattern = re.compile(r"^```(?:markdown|md|text)?\s*\n(.*?)\n```$", re.DOTALL | re.IGNORECASE)
    match = pattern.match(cleaned)
    if match:
        cleaned = match.group(1).strip()
    elif cleaned.startswith("```markdown\n"):
        cleaned = cleaned[len("```markdown\n") :].strip()
    elif cleaned.startswith("```md\n"):
        cleaned = cleaned[len("```md\n") :].strip()
    return cleaned


class EvaluatorLoopAgent(LoopAgent):
    """Native LoopAgent subclass that evaluates deliverable quality at each iteration.

    Feeds defect feedback into subsequent iterations when the score is below threshold.
    """

    def __init__(
        self,
        *,
        name: str,
        generator_agent: BaseAgent,
        evaluator_func: Callable[[str, dict[str, Any] | None], Any],
        threshold: int,
        description: str = "",
        max_iterations: int = 4,
        eval_context: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            name=name,
            agent=generator_agent,
            description=description,
            max_iterations=max_iterations,
        )
        self.evaluator_func = evaluator_func
        self.threshold = threshold
        self.eval_context = eval_context
        self.last_evaluation: EvaluationResult | None = None
        self.iterations_taken: int = 0

    @override
    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        current_input = _last_user_message(ctx)
        output = ""

        for i in range(self._max_iter):
            self.iterations_taken = i + 1
            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_CALL,
                {
                    "sub_agent": self._agent.name,
                    "iteration": i,
                    "input": current_input[:200],
                },
            )
            try:
                output, _ = await _run_child(ctx, self._agent, current_input, i)
            except SubAgentError as exc:
                yield Event(author=self.name, kind=EventKind.ERROR, error=str(exc), is_final=True)
                return

            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_RESULT,
                {
                    "sub_agent": self._agent.name,
                    "iteration": i,
                    "status": "ok",
                },
            )

            cleaned_output = clean_markdown_fences(output)

            # Run evaluation
            eval_res = await self.evaluator_func(cleaned_output, self.eval_context)
            if hasattr(eval_res, "__await__"):
                eval_res = await eval_res
            self.last_evaluation = eval_res

            # Quality gate check
            if getattr(eval_res, "passed", False) or getattr(eval_res, "score", 0) >= self.threshold:
                logger.info(
                    "[%s] Passed quality gate on iteration %d with score %d/%d",
                    self.name,
                    i + 1,
                    eval_res.score,
                    self.threshold,
                )
                output = cleaned_output
                break

            # If retries remain, format targeted refinement prompt
            if i + 1 < self._max_iter:
                defects = getattr(eval_res, "defects", [])
                defect_text = "\n".join(f"- {d}" for d in defects) or "Score below passing threshold."
                feedback = getattr(eval_res, "feedback", "")
                current_input = (
                    f"Your previous deliverable scored {eval_res.score}/100 and failed the quality gate.\n\n"
                    f"Identified Defects:\n{defect_text}\n\n"
                    f"Auditor Feedback: {feedback}\n\n"
                    f"Previous Draft:\n```markdown\n{cleaned_output}\n```\n\n"
                    "Please produce a revised and enhanced deliverable resolving every defect listed above."
                )

        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(output),
            is_final=True,
        )


def create_evaluator_loop_agent(
    generator_agent: BaseAgent,
    evaluator_func: Callable[[str, dict[str, Any] | None], Any],
    threshold: int,
    max_retries: int = 3,
    context: dict[str, Any] | None = None,
) -> EvaluatorLoopAgent:
    """Factory creating an EvaluatorLoopAgent."""
    return EvaluatorLoopAgent(
        name=f"{generator_agent.name}EvaluatorLoop",
        generator_agent=generator_agent,
        evaluator_func=evaluator_func,
        threshold=threshold,
        max_iterations=max_retries + 1,
        eval_context=context,
    )


async def run_evaluator_loop(
    generator_agent: Agent,
    evaluator_func: Callable[[str, dict[str, Any] | None], Any],
    initial_prompt: str,
    threshold: int,
    max_retries: int = 3,
    context: dict[str, Any] | None = None,
    on_iteration: Callable[[int, str, EvaluationResult], None] | None = None,
    on_event: Callable[[Event], None] | None = None,
) -> tuple[str, EvaluationResult, int]:
    """Execute generator-evaluator loop until passing score or max retries.

    Returns:
        (final_draft_text, final_evaluation_result, retry_count)
    """
    runner = Runner(generator_agent, validate_config=False)
    current_prompt = initial_prompt
    iteration = 0
    draft_text = ""
    latest_eval: EvaluationResult | None = None

    while iteration <= max_retries:
        iteration += 1
        logger.info(f"[{generator_agent.name}] Running generation round {iteration}")

        # Stream events live so the UI can capture tool calls, skill loads, sub-agents, etc.
        last_text = ""
        async for evt in runner.run_stream(current_prompt):
            if on_event:
                on_event(evt)
            if evt.kind == EventKind.MESSAGE:
                last_text = evt.text or last_text

        draft_text = clean_markdown_fences(last_text.strip())

        # Run automated evaluation
        latest_eval = await evaluator_func(draft_text, context)
        if hasattr(latest_eval, "__await__"):
            latest_eval = await latest_eval

        if on_iteration and latest_eval is not None:
            on_iteration(iteration, draft_text, latest_eval)

        # Check quality threshold
        if latest_eval.passed or latest_eval.score >= threshold:
            logger.info(
                f"[{generator_agent.name}] Passed quality gate on round {iteration} "
                f"with score {latest_eval.score}/{threshold}"
            )
            break

        # If below threshold and retries remain, formulate targeted revision prompt
        if iteration <= max_retries:
            logger.warning(
                f"[{generator_agent.name}] Quality score {latest_eval.score} below threshold {threshold}. "
                f"Refining (round {iteration}/{max_retries})."
            )
            defect_summary = "\n".join(f"- {d}" for d in latest_eval.defects)
            current_prompt = (
                f"Your previous deliverable scored {latest_eval.score}/100 and failed the quality gate.\n\n"
                f"Identified Defects & Rubric Feedback:\n"
                f"{defect_summary}\n\n"
                f"Auditor Feedback: {latest_eval.feedback}\n\n"
                f"Previous Draft:\n"
                f"```markdown\n{draft_text}\n```\n\n"
                f"Please produce a revised and enhanced deliverable resolving every defect listed above."
            )

    return draft_text, latest_eval, iteration - 1
