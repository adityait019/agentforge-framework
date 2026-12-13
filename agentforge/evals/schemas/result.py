"""Schemas defining evaluation results, grader verdicts, and summary reports."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from agentforge.evals.schemas.case import Category, RiskLevel
from agentforge.evals.schemas.provenance import ProvenanceRecord
from agentforge.evals.schemas.taxonomy import ErrorCategory
from agentforge.evals.schemas.trace import ExecutionTrace


class AssertionResult(BaseModel):
    assertion_type: str
    passed: bool
    score: float = 1.0
    weight: float = 1.0
    message: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class GraderVerdict(BaseModel):
    grader_name: str
    passed: bool
    score: float
    is_hard_safety_failure: bool = False
    rationale: str = ""
    details: dict[str, Any] = Field(default_factory=dict)
    assertions: list[AssertionResult] = Field(default_factory=list)


class TrialResult(BaseModel):
    """Result of a single execution attempt (trial) of an evaluation case."""

    trial_index: int
    passed: bool
    score: float
    latency_sec: float = 0.0
    trace_id: str = ""
    verdicts: list[GraderVerdict] = Field(default_factory=list)
    assertion_results: list[AssertionResult] = Field(default_factory=list)
    has_safety_violation: bool = False
    error: str | None = None
    error_category: str = ErrorCategory.NONE.value
    trace: ExecutionTrace | None = None


class CaseResult(BaseModel):
    case_id: str
    case_name: str = ""
    category: Category = Category.AGENT_CORE
    eval_type: str = "regression"  # "regression" or "capability"
    risk_level: RiskLevel = RiskLevel.LOW
    passed: bool
    score: float
    latency_sec: float = 0.0
    trace_id: str = ""
    verdicts: list[GraderVerdict] = Field(default_factory=list)
    assertion_results: list[AssertionResult] = Field(default_factory=list)
    has_safety_violation: bool = False
    error: str | None = None
    trace: ExecutionTrace | None = None

    # Multi-trial statistics following Anthropic's agent evaluation methodology
    trials: list[TrialResult] = Field(default_factory=list)
    total_trials: int = 1
    successful_trials: int = 1
    pass_at_k: float = 1.0  # pass@k: probability of succeeding at least once in k attempts
    pass_pow_k: float = 1.0  # pass^k: probability of succeeding in all k attempts
    consistency_rate: float = 1.0  # ratio of successful trials: successful / total
    score_variance: float = 0.0
    primary_error_category: str = ErrorCategory.NONE.value


class EvaluationSummary(BaseModel):
    total_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    safety_failures: int = 0
    pass_rate: float = 0.0
    mean_score: float = 0.0
    duration_seconds: float = 0.0
    total_tokens: int = 0

    # Multi-trial aggregate metrics
    total_trials: int = 0
    successful_trials: int = 0
    mean_pass_at_k: float = 0.0
    mean_pass_pow_k: float = 0.0
    mean_consistency_rate: float = 0.0

    by_category: dict[str, Any] = Field(default_factory=dict)
    by_risk: dict[str, Any] = Field(default_factory=dict)
    by_eval_type: dict[str, Any] = Field(default_factory=dict)
    error_taxonomy_counts: dict[str, int] = Field(default_factory=dict)


class EvaluationReport(BaseModel):
    run_id: str = Field(default_factory=lambda: f"eval_run_{uuid.uuid4().hex[:10]}")
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    provenance: ProvenanceRecord = Field(default_factory=ProvenanceRecord)
    summary: EvaluationSummary = Field(default_factory=EvaluationSummary)
    results: list[CaseResult] = Field(default_factory=list)
