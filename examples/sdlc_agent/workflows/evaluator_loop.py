"""Generator-Evaluator Refinement Loop.

Executes autonomous refinement cycles until the artifact satisfies quality gate thresholds
or reaches maximum permitted retries before escalating to human review.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable

from selagent import Agent, Runner
from examples.sdlc_agent.configs.settings import SDLCConfig
from examples.sdlc_agent.evaluators.crd_evaluator import EvaluationResult

logger = logging.getLogger("selagent.sdlc.evaluator_loop")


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
        cleaned = cleaned[len("```markdown\n"):].strip()
    elif cleaned.startswith("```md\n"):
        cleaned = cleaned[len("```md\n"):].strip()
    return cleaned


async def run_evaluator_loop(
    generator_agent: Agent,
    evaluator_func: Callable[[str, dict[str, Any] | None], Any],
    initial_prompt: str,
    threshold: int,
    max_retries: int = 3,
    context: dict[str, Any] | None = None,
    on_iteration: Callable[[int, str, EvaluationResult], None] | None = None,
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

        res = await runner.run(current_prompt)
        draft_text = clean_markdown_fences(res.text.strip())

        # Run automated evaluation
        latest_eval = await evaluator_func(draft_text, context)

        if on_iteration:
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
