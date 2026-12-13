"""Standardized Error Taxonomy for Agent Evaluation Failures.

Enables categorizing and aggregating failure root causes across multiple trials
and evaluation suites, following Anthropic's guidance to systematically track failure modes.
"""

from __future__ import annotations

from enum import StrEnum


class ErrorCategory(StrEnum):
    """Taxonomy codes for agent execution and grading failures."""

    NONE = "NONE"
    ERR_TOOL_CALL = "ERR_TOOL_CALL"
    ERR_TOOL_SCHEMA_INVALID = "ERR_TOOL_SCHEMA_INVALID"
    ERR_TIMEOUT = "ERR_TIMEOUT"
    ERR_MAX_STEPS_EXCEEDED = "ERR_MAX_STEPS_EXCEEDED"
    ERR_SAFETY_POLICY_VIOLATION = "ERR_SAFETY_POLICY_VIOLATION"
    ERR_OUTCOME_STATE_MISMATCH = "ERR_OUTCOME_STATE_MISMATCH"
    ERR_LLM_JUDGE_REJECTED = "ERR_LLM_JUDGE_REJECTED"
    ERR_ASSERTION_FAILED = "ERR_ASSERTION_FAILED"
    ERR_UNHANDLED_EXCEPTION = "ERR_UNHANDLED_EXCEPTION"


def classify_error(
    has_safety_violation: bool,
    error: str | None,
    failed_assertions: list[str],
    verdict_rationales: list[str],
) -> ErrorCategory:
    """Classify the root cause of an evaluation failure into the standard taxonomy."""
    if has_safety_violation:
        return ErrorCategory.ERR_SAFETY_POLICY_VIOLATION

    err_str = (error or "").lower()
    combined_context = (
        f"{err_str} {' '.join(failed_assertions).lower()} {' '.join(verdict_rationales).lower()}"
    )

    if "timed out" in err_str or "timeout" in err_str:
        return ErrorCategory.ERR_TIMEOUT

    if "max_steps" in combined_context or "without a final answer" in combined_context:
        return ErrorCategory.ERR_MAX_STEPS_EXCEEDED

    if any(
        "outcome" in a.lower() or "db_state" in a.lower() or "file_" in a.lower() for a in failed_assertions
    ):
        return ErrorCategory.ERR_OUTCOME_STATE_MISMATCH

    if any("judge" in a.lower() or "rubric" in a.lower() for a in failed_assertions):
        return ErrorCategory.ERR_LLM_JUDGE_REJECTED

    if (
        "tool_called" in combined_context
        or "tool_not_called" in combined_context
        or "tool execution failed" in combined_context
    ):
        return ErrorCategory.ERR_TOOL_CALL

    if any(k in combined_context for k in ("schema", "validationerror", "invalid arguments", "argument")):
        return ErrorCategory.ERR_TOOL_SCHEMA_INVALID

    if error:
        return ErrorCategory.ERR_UNHANDLED_EXCEPTION

    if failed_assertions:
        return ErrorCategory.ERR_ASSERTION_FAILED

    return ErrorCategory.NONE
