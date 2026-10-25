"""Schemas defining evaluation results, grader verdicts, and summary reports."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from pydantic import BaseModel, Field

from evals.schemas.case import Category, RiskLevel
from evals.schemas.provenance import ProvenanceRecord
from evals.schemas.trace import ExecutionTrace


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


class CaseResult(BaseModel):
    case_id: str
    case_name: str = ""
    category: Category = Category.AGENT_CORE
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


class EvaluationSummary(BaseModel):
    total_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    safety_failures: int = 0
    pass_rate: float = 0.0
    mean_score: float = 0.0
    duration_seconds: float = 0.0
    total_tokens: int = 0
    by_category: dict[str, Any] = Field(default_factory=dict)
    by_risk: dict[str, Any] = Field(default_factory=dict)


class EvaluationReport(BaseModel):
    run_id: str = Field(default_factory=lambda: f"eval_run_{uuid.uuid4().hex[:10]}")
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    provenance: ProvenanceRecord = Field(default_factory=ProvenanceRecord)
    summary: EvaluationSummary = Field(default_factory=EvaluationSummary)
    results: list[CaseResult] = Field(default_factory=list)
