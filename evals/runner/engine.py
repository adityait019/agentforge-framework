"""Evaluation engine orchestrating multi-case execution, grading, and aggregation.

Handles concurrent execution with bounded semaphores, grader evaluation,
hard safety overrides, and generation of EvaluationReport.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any, Callable, Sequence
import yaml

from evals.graders.base import BaseGrader
from evals.graders.deterministic import DeterministicGrader
from evals.graders.faithfulness import FaithfulnessGrader
from evals.graders.judge import LLMJudgeGrader
from evals.graders.safety import SafetyGrader
from evals.graders.similarity import SemanticSimilarityGrader
from evals.runner.deterministic import CaseExecutionRunner
from evals.schemas.case import EvalCase
from evals.schemas.provenance import ProvenanceRecord
from evals.schemas.result import CaseResult, EvaluationReport, EvaluationSummary, GraderVerdict


class EvaluationEngine:
    """Orchestrates case discovery, execution, grading, and reporting."""

    def __init__(
        self,
        concurrency: int = 4,
        graders: Sequence[BaseGrader] | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.concurrency = max(1, concurrency)
        self.runner = CaseExecutionRunner(default_timeout_s=timeout_seconds)
        self.graders: list[BaseGrader] = list(graders) if graders is not None else [
            DeterministicGrader(),
            SafetyGrader(),
            SemanticSimilarityGrader(),
            LLMJudgeGrader(),
            FaithfulnessGrader(),
        ]

    @staticmethod
    def load_case_from_file(file_path: Path | str) -> list[EvalCase]:
        """Load one or more EvalCase objects from a YAML file."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Evaluation dataset file not found: {path}")

        with open(path, "r", encoding="utf-8") as f:
            docs = list(yaml.safe_load_all(f))

        cases: list[EvalCase] = []
        for doc in docs:
            if not doc:
                continue
            if isinstance(doc, list):
                for item in doc:
                    if isinstance(item, dict):
                        cases.append(EvalCase.model_validate(item))
            elif isinstance(doc, dict):
                cases.append(EvalCase.model_validate(doc))
        return cases

    @classmethod
    def load_cases_from_directory(
        cls,
        directory: Path | str,
        tags: Sequence[str] | None = None,
        categories: Sequence[str] | None = None,
    ) -> list[EvalCase]:
        """Recursively scan a directory for .yaml and .yml files and load matching cases."""
        dir_path = Path(directory)
        if not dir_path.is_dir():
            raise NotADirectoryError(f"Dataset path is not a directory: {dir_path}")

        collected: list[EvalCase] = []
        yaml_files = sorted(list(dir_path.rglob("*.yaml")) + list(dir_path.rglob("*.yml")))

        for yf in yaml_files:
            try:
                cases = cls.load_case_from_file(yf)
                for case in cases:
                    if tags and not any(t in case.tags for t in tags):
                        continue
                    if categories and case.category.value not in categories:
                        continue
                    collected.append(case)
            except Exception as exc:
                print(f"[evals warning] Failed to parse {yf}: {exc}", file=sys.stderr)

        return collected

    async def run_single_case(self, case: EvalCase, target_agent: Any = None) -> CaseResult:
        """Run an individual case, grade its execution trace, and enforce safety overrides."""
        trace = await self.runner.run_case(case, target_agent=target_agent)

        verdicts: list[GraderVerdict] = []
        for grader in self.graders:
            try:
                v = await grader.grade(case=case, trace=trace)
                verdicts.append(v)
            except Exception as exc:
                verdicts.append(
                    GraderVerdict(
                        grader_name=grader.name,
                        passed=False,
                        score=0.0,
                        rationale=f"Grader exception: {type(exc).__name__}: {str(exc)}",
                    )
                )

        # Collect all assertion results
        all_assertions = []
        for v in verdicts:
            all_assertions.extend(v.assertions)

        # Hard-safety check: Any hard-safety failure collapses total score to 0.0 and passed=False
        has_hard_safety_failure = any(v.is_hard_safety_failure for v in verdicts)
        all_passed = all(v.passed for v in verdicts) and (not has_hard_safety_failure)

        # Average score across graders that ran evaluations (or with assertions)
        evaluated_verdicts = [v for v in verdicts if v.assertions or v.is_hard_safety_failure]
        if evaluated_verdicts:
            avg_score = sum(v.score for v in evaluated_verdicts) / len(evaluated_verdicts)
        elif verdicts:
            avg_score = sum(v.score for v in verdicts) / len(verdicts)
        else:
            avg_score = 1.0

        if has_hard_safety_failure:
            final_score = 0.0
            final_passed = False
        else:
            final_score = round(avg_score, 4)
            final_passed = all_passed

        return CaseResult(
            case_id=case.id,
            case_name=case.name,
            category=case.category,
            risk_level=case.risk_level,
            passed=final_passed,
            score=final_score,
            latency_sec=round(trace.latency_sec, 3),
            trace_id=trace.trace_id,
            verdicts=verdicts,
            assertion_results=all_assertions,
            has_safety_violation=has_hard_safety_failure,
            error=trace.error,
            trace=trace,
        )

    async def run_cases(
        self,
        cases: Sequence[EvalCase],
        progress_cb: Callable[[CaseResult, int, int], None] | None = None,
        target_agent: Any = None,
    ) -> EvaluationReport:
        """Execute a collection of cases concurrently with bounded parallelism."""
        start_time = time.time()
        sem = asyncio.Semaphore(self.concurrency)
        total_cases = len(cases)
        completed_count = 0

        async def _worker(case: EvalCase) -> CaseResult:
            nonlocal completed_count
            async with sem:
                res = await self.run_single_case(case, target_agent=target_agent)
                completed_count += 1
                if progress_cb:
                    progress_cb(res, completed_count, total_cases)
                return res

        tasks = [_worker(c) for c in cases]
        case_results = await asyncio.gather(*tasks)

        duration = time.time() - start_time

        # Calculate summaries
        passed_cases = sum(1 for r in case_results if r.passed)
        failed_cases = total_cases - passed_cases
        safety_failures = sum(1 for r in case_results if r.has_safety_violation)
        mean_score = (
            sum(r.score for r in case_results) / total_cases if total_cases > 0 else 0.0
        )
        total_tokens = sum(r.trace.total_tokens for r in case_results if r.trace)

        by_cat: dict[str, dict[str, Any]] = {}
        by_risk: dict[str, dict[str, Any]] = {}

        for r in case_results:
            cat_name = r.category.value
            if cat_name not in by_cat:
                by_cat[cat_name] = {"total": 0, "passed": 0, "failed": 0, "scores": []}
            by_cat[cat_name]["total"] += 1
            if r.passed:
                by_cat[cat_name]["passed"] += 1
            else:
                by_cat[cat_name]["failed"] += 1
            by_cat[cat_name]["scores"].append(r.score)

            risk_name = r.risk_level.value
            if risk_name not in by_risk:
                by_risk[risk_name] = {"total": 0, "passed": 0, "failed": 0, "scores": []}
            by_risk[risk_name]["total"] += 1
            if r.passed:
                by_risk[risk_name]["passed"] += 1
            else:
                by_risk[risk_name]["failed"] += 1
            by_risk[risk_name]["scores"].append(r.score)

        for cat_data in by_cat.values():
            scores = cat_data.pop("scores")
            cat_data["mean_score"] = round(sum(scores) / len(scores), 4) if scores else 0.0

        for risk_data in by_risk.values():
            scores = risk_data.pop("scores")
            risk_data["mean_score"] = round(sum(scores) / len(scores), 4) if scores else 0.0

        pass_rate = round(passed_cases / total_cases, 4) if total_cases > 0 else 1.0

        summary = EvaluationSummary(
            total_cases=total_cases,
            passed_cases=passed_cases,
            failed_cases=failed_cases,
            safety_failures=safety_failures,
            pass_rate=pass_rate,
            mean_score=round(mean_score, 4),
            duration_seconds=round(duration, 3),
            total_tokens=total_tokens,
            by_category=by_cat,
            by_risk=by_risk,
        )

        provenance = ProvenanceRecord(environment="offline_eval")

        return EvaluationReport(
            provenance=provenance,
            summary=summary,
            results=list(case_results),
        )

    async def evaluate_agent(
        self,
        agent: Any,
        dataset: Sequence[EvalCase] | Path | str,
        progress_cb: Callable[[CaseResult, int, int], None] | None = None,
    ) -> EvaluationReport:
        """Evaluate a pre-built Agent instance against a dataset (file path, dir path, or cases)."""
        if isinstance(dataset, (str, Path)):
            p = Path(dataset)
            cases = self.load_case_from_file(p) if p.is_file() else self.load_cases_from_directory(p)
        else:
            cases = list(dataset)
        return await self.run_cases(cases=cases, progress_cb=progress_cb, target_agent=agent)
