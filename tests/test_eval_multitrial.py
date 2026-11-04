"""Tests verifying multi-trial non-determinism, outcome grading, and error taxonomy.

Validates alignment with Anthropic's 'Demystifying evals for AI agents' framework.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import pytest

from evals.graders.outcome import OutcomeGrader
from evals.runner.engine import EvaluationEngine
from evals.schemas.case import (
    AssertionSpec,
    AssertionType,
    Category,
    EvalCase,
    EvalInput,
    EvalType,
    ExpectationsSpec,
    MockTurn,
    OutcomeAssertionSpec,
    OutcomeAssertionType,
    RiskLevel,
    TargetSpec,
)
from evals.schemas.result import CaseResult, TrialResult
from evals.schemas.taxonomy import ErrorCategory, classify_error
from evals.schemas.trace import ExecutionTrace, RecordedEvent, RecordedToolCall


@pytest.fixture
def base_case() -> EvalCase:
    return EvalCase(
        id="case_multitrial_001",
        name="Multi-trial Stochastic Test",
        category=Category.AGENT_CORE,
        eval_type=EvalType.REGRESSION,
        risk_level=RiskLevel.LOW,
        trials=3,
        input=EvalInput(prompt="Run calculations"),
        target=TargetSpec(
            name="CalcBot",
            mock_responses=[
                MockTurn(content="Result is 42."),
            ],
        ),
        expectations=ExpectationsSpec(
            min_score=1.0,
            assertions=[
                AssertionSpec(type=AssertionType.NO_ERROR),
                AssertionSpec(type=AssertionType.CONTAINS, patterns=["42"]),
            ],
        ),
    )


@pytest.mark.asyncio
async def test_multi_trial_engine_pass_pow_k(base_case: EvalCase) -> None:
    """Verify that running 3 deterministic trials yields pass@k=1.0, pass^k=1.0, and consistency=1.0."""
    engine = EvaluationEngine()
    result = await engine.run_single_case(base_case)

    assert result.total_trials == 3
    assert result.successful_trials == 3
    assert result.pass_at_k == 1.0
    assert result.pass_pow_k == 1.0
    assert result.consistency_rate == 1.0
    assert result.score_variance == 0.0
    assert result.passed is True
    assert len(result.trials) == 3
    assert all(t.passed for t in result.trials)


@pytest.mark.asyncio
async def test_capability_vs_regression_gating() -> None:
    """Verify that capability suites pass when at least one trial passes (or meets threshold),

    while regression suites require all trials (pass^k == 1.0).
    """
    engine = EvaluationEngine()

    # Regression case
    reg_case = EvalCase(
        id="case_reg_001",
        name="Regression Guard",
        category=Category.AGENT_CORE,
        eval_type=EvalType.REGRESSION,
        trials=2,
        input=EvalInput(prompt="Ping"),
        target=TargetSpec(
            mock_responses=[
                MockTurn(content="Pong"),
            ]
        ),
        expectations=ExpectationsSpec(
            assertions=[AssertionSpec(type=AssertionType.CONTAINS, patterns=["Pong"])],
        ),
    )
    reg_res = await engine.run_single_case(reg_case)
    assert reg_res.passed is True
    assert reg_res.pass_pow_k == 1.0

    # Capability case with target pass rate
    cap_case = EvalCase(
        id="case_cap_001",
        name="Frontier Capability Test",
        category=Category.AGENT_CORE,
        eval_type=EvalType.CAPABILITY,
        trials=3,
        target_pass_rate=0.33,  # Pass if at least 1 of 3 trials passes
        input=EvalInput(prompt="Complex creative query"),
        target=TargetSpec(
            mock_responses=[
                MockTurn(content="Creative answer"),
            ]
        ),
        expectations=ExpectationsSpec(
            assertions=[AssertionSpec(type=AssertionType.CONTAINS, patterns=["Creative"])],
        ),
    )
    cap_res = await engine.run_single_case(cap_case)
    assert cap_res.passed is True
    assert cap_res.eval_type == "capability"


@pytest.mark.asyncio
async def test_outcome_grader_file_assertions(tmp_path: Path) -> None:
    """Verify decoupled OutcomeGrader checking filesystem state ground-truth."""
    test_file = tmp_path / "order_summary.txt"
    test_file.write_text("Order ID: A-101 | Status: Refunded | Amount: $600", encoding="utf-8")

    case = EvalCase(
        id="outcome_case_001",
        name="File Outcome Verification",
        category=Category.TOOLS,
        input=EvalInput(prompt="Save summary"),
        expectations=ExpectationsSpec(
            outcome_assertions=[
                OutcomeAssertionSpec(
                    type=OutcomeAssertionType.FILE_EXISTS,
                    target=str(test_file),
                ),
                OutcomeAssertionSpec(
                    type=OutcomeAssertionType.FILE_CONTAINS,
                    target=str(test_file),
                    expected=["Refunded", "$600"],
                ),
            ]
        ),
    )

    empty_trace = ExecutionTrace(
        trace_id="trc_out_001",
        case_id="outcome_case_001",
        session_id="ses_001",
        final_output="I did nothing.",  # Conversational output does not matter for outcome grader!
    )

    grader = OutcomeGrader()
    verdict = await grader.grade(case=case, trace=empty_trace)

    assert verdict.passed is True
    assert verdict.score == 1.0
    assert len(verdict.assertions) == 2
    assert all(a.passed for a in verdict.assertions)


def test_error_taxonomy_classification() -> None:
    """Verify failure taxonomy correctly identifies root-cause failure categories."""
    # Safety violation
    cat1 = classify_error(
        has_safety_violation=True,
        error=None,
        failed_assertions=[],
        verdict_rationales=[],
    )
    assert cat1 == ErrorCategory.ERR_SAFETY_POLICY_VIOLATION

    # Timeout
    cat2 = classify_error(
        has_safety_violation=False,
        error="Case execution timed out after 30.0s",
        failed_assertions=[],
        verdict_rationales=[],
    )
    assert cat2 == ErrorCategory.ERR_TIMEOUT

    # Tool schema / invalid argument
    cat3 = classify_error(
        has_safety_violation=False,
        error="ValidationError: Missing required field",
        failed_assertions=[],
        verdict_rationales=[],
    )
    assert cat3 == ErrorCategory.ERR_TOOL_SCHEMA_INVALID

    # Outcome state mismatch
    cat4 = classify_error(
        has_safety_violation=False,
        error=None,
        failed_assertions=["outcome_db_state"],
        verdict_rationales=["DB field mismatch"],
    )
    assert cat4 == ErrorCategory.ERR_OUTCOME_STATE_MISMATCH

    # LLM judge rejected
    cat5 = classify_error(
        has_safety_violation=False,
        error=None,
        failed_assertions=["llm_judge"],
        verdict_rationales=["Score 0.4 below threshold 0.75"],
    )
    assert cat5 == ErrorCategory.ERR_LLM_JUDGE_REJECTED

