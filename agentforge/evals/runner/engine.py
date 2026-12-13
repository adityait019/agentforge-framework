"""Evaluation engine orchestrating multi-case execution, grading, and aggregation.

Handles concurrent execution with bounded semaphores, multi-trial non-determinism
metrics (pass@k, pass^k, consistency rate), environmental outcome grading,
error taxonomy classification, hard safety overrides, and EvaluationReport generation.
Following Anthropic's 'Demystifying evals for AI agents' framework.
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from agentforge.evals.graders.base import BaseGrader
from agentforge.evals.graders.deterministic import DeterministicGrader
from agentforge.evals.graders.faithfulness import FaithfulnessGrader
from agentforge.evals.graders.judge import LLMJudgeGrader
from agentforge.evals.graders.outcome import OutcomeGrader
from agentforge.evals.graders.safety import SafetyGrader
from agentforge.evals.graders.similarity import SemanticSimilarityGrader
from agentforge.evals.runner.deterministic import CaseExecutionRunner
from agentforge.evals.schemas.case import EvalCase, EvalType
from agentforge.evals.schemas.provenance import ProvenanceRecord
from agentforge.evals.schemas.result import (
    CaseResult,
    EvaluationReport,
    EvaluationSummary,
    GraderVerdict,
    TrialResult,
)
from agentforge.evals.schemas.taxonomy import ErrorCategory, classify_error


class EvaluationEngine:
    """Orchestrates case discovery, execution, grading, and reporting."""

    def __init__(
        self,
        concurrency: int = 4,
        graders: Sequence[BaseGrader] | None = None,
        timeout_seconds: float = 30.0,
        trials_override: int | None = None,
    ) -> None:
        self.concurrency = max(1, concurrency)
        self.trials_override = trials_override
        self.runner = CaseExecutionRunner(default_timeout_s=timeout_seconds)
        self.graders: list[BaseGrader] = (
            list(graders)
            if graders is not None
            else [
                DeterministicGrader(),
                OutcomeGrader(),
                SafetyGrader(),
                SemanticSimilarityGrader(),
                LLMJudgeGrader(),
                FaithfulnessGrader(),
            ]
        )

    @staticmethod
    def load_case_from_file(file_path: Path | str) -> list[EvalCase]:
        """Load one or more EvalCase objects from a YAML file."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Evaluation dataset file not found: {path}")

        with open(path, encoding="utf-8") as f:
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
        eval_types: Sequence[str] | None = None,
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
                    if eval_types and case.eval_type.value not in eval_types:
                        continue
                    collected.append(case)
            except Exception as exc:
                print(f"[evals warning] Failed to parse {yf}: {exc}", file=sys.stderr)

        return collected

    async def _execute_single_trial(
        self,
        case: EvalCase,
        trial_index: int,
        target_agent: Any = None,
    ) -> TrialResult:
        """Execute and grade an individual trial of an evaluation case."""
        trace = await self.runner.run_case(case, target_agent=target_agent, trial_index=trial_index)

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

        # Average score across graders that ran evaluations
        evaluated_verdicts = [v for v in verdicts if v.assertions or v.is_hard_safety_failure]
        if evaluated_verdicts:
            avg_score = sum(v.score for v in evaluated_verdicts) / len(evaluated_verdicts)
        elif verdicts:
            avg_score = sum(v.score for v in verdicts) / len(verdicts)
        else:
            avg_score = 1.0

        if has_hard_safety_failure:
            trial_score = 0.0
            trial_passed = False
        else:
            trial_score = round(avg_score, 4)
            trial_passed = all_passed

        # Classify failure taxonomy
        failed_assertions = [a.assertion_type for a in all_assertions if not a.passed]
        verdict_rationales = [v.rationale for v in verdicts if not v.passed]
        err_cat = (
            classify_error(
                has_safety_violation=has_hard_safety_failure,
                error=trace.error,
                failed_assertions=failed_assertions,
                verdict_rationales=verdict_rationales,
            )
            if not trial_passed
            else ErrorCategory.NONE
        )

        return TrialResult(
            trial_index=trial_index,
            passed=trial_passed,
            score=trial_score,
            latency_sec=round(trace.latency_sec, 3),
            trace_id=trace.trace_id,
            verdicts=verdicts,
            assertion_results=all_assertions,
            has_safety_violation=has_hard_safety_failure,
            error=trace.error,
            error_category=err_cat.value,
            trace=trace,
        )

    async def run_single_case(
        self,
        case: EvalCase,
        target_agent: Any = None,
        trials_override: int | None = None,
    ) -> CaseResult:
        """Run a case across k trials, computing pass@k, pass^k, and consistency metrics."""
        num_trials = max(1, trials_override or self.trials_override or case.trials or 1)
        trials_results: list[TrialResult] = []

        for i in range(num_trials):
            trial_res = await self._execute_single_trial(
                case=case,
                trial_index=i + 1,
                target_agent=target_agent,
            )
            trials_results.append(trial_res)

        total_trials = len(trials_results)
        successful_trials = sum(1 for t in trials_results if t.passed)
        has_safety_violation = any(t.has_safety_violation for t in trials_results)

        # Multi-trial non-determinism metrics (Anthropic playbook)
        pass_at_k = 1.0 if successful_trials > 0 else 0.0
        pass_pow_k = 1.0 if successful_trials == total_trials else 0.0
        consistency_rate = round(successful_trials / total_trials, 4) if total_trials > 0 else 0.0

        scores = [t.score for t in trials_results]
        mean_score = sum(scores) / total_trials if total_trials > 0 else 0.0
        score_variance = (
            round(sum((s - mean_score) ** 2 for s in scores) / total_trials, 4) if total_trials > 1 else 0.0
        )

        # Determine overall case pass/fail based on eval_type and safety
        if has_safety_violation:
            final_passed = False
            final_score = 0.0
        else:
            final_score = round(mean_score, 4)
            if case.eval_type == EvalType.CAPABILITY:
                # Capability evals: pass if at least 1 trial succeeded or met custom target rate
                threshold = (
                    case.target_pass_rate if case.target_pass_rate is not None else (1.0 / total_trials)
                )
                final_passed = consistency_rate >= threshold
            else:
                # Regression evals: strict by default (all trials must succeed unless custom rate set)
                threshold = case.target_pass_rate if case.target_pass_rate is not None else 1.0
                final_passed = consistency_rate >= threshold

        # Pick representative trial for top-level display (prefer failing trial for forensics)
        rep_trial = next((t for t in trials_results if not t.passed), trials_results[0])

        return CaseResult(
            case_id=case.id,
            case_name=case.name,
            category=case.category,
            eval_type=case.eval_type.value,
            risk_level=case.risk_level,
            passed=final_passed,
            score=final_score,
            latency_sec=rep_trial.latency_sec,
            trace_id=rep_trial.trace_id,
            verdicts=rep_trial.verdicts,
            assertion_results=rep_trial.assertion_results,
            has_safety_violation=has_safety_violation,
            error=rep_trial.error,
            trace=rep_trial.trace,
            trials=trials_results,
            total_trials=total_trials,
            successful_trials=successful_trials,
            pass_at_k=pass_at_k,
            pass_pow_k=pass_pow_k,
            consistency_rate=consistency_rate,
            score_variance=score_variance,
            primary_error_category=rep_trial.error_category,
        )

    async def run_cases(
        self,
        cases: Sequence[EvalCase],
        progress_cb: Callable[[CaseResult, int, int], None] | None = None,
        target_agent: Any = None,
        trials_override: int | None = None,
    ) -> EvaluationReport:
        """Execute a collection of cases concurrently with bounded parallelism."""
        start_time = time.time()
        sem = asyncio.Semaphore(self.concurrency)
        total_cases = len(cases)
        completed_count = 0

        async def _worker(case: EvalCase) -> CaseResult:
            nonlocal completed_count
            async with sem:
                res = await self.run_single_case(
                    case,
                    target_agent=target_agent,
                    trials_override=trials_override,
                )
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
        mean_score = sum(r.score for r in case_results) / total_cases if total_cases > 0 else 0.0
        total_tokens = sum(sum(t.trace.total_tokens for t in r.trials if t.trace) for r in case_results)

        total_trials_all = sum(r.total_trials for r in case_results)
        successful_trials_all = sum(r.successful_trials for r in case_results)
        mean_pass_at_k = (
            round(sum(r.pass_at_k for r in case_results) / total_cases, 4) if total_cases > 0 else 0.0
        )
        mean_pass_pow_k = (
            round(sum(r.pass_pow_k for r in case_results) / total_cases, 4) if total_cases > 0 else 0.0
        )
        mean_consistency = (
            round(sum(r.consistency_rate for r in case_results) / total_cases, 4) if total_cases > 0 else 0.0
        )

        by_cat: dict[str, dict[str, Any]] = {}
        by_risk: dict[str, dict[str, Any]] = {}
        by_eval_type: dict[str, dict[str, Any]] = {
            "regression": {
                "total": 0,
                "passed": 0,
                "failed": 0,
                "mean_consistency": 0.0,
                "consistencies": [],
            },
            "capability": {
                "total": 0,
                "passed": 0,
                "failed": 0,
                "mean_consistency": 0.0,
                "consistencies": [],
            },
        }
        error_taxonomy_counts: dict[str, int] = {}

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

            # Eval type breakdown
            et_name = r.eval_type
            if et_name not in by_eval_type:
                by_eval_type[et_name] = {
                    "total": 0,
                    "passed": 0,
                    "failed": 0,
                    "mean_consistency": 0.0,
                    "consistencies": [],
                }
            by_eval_type[et_name]["total"] += 1
            if r.passed:
                by_eval_type[et_name]["passed"] += 1
            else:
                by_eval_type[et_name]["failed"] += 1
            by_eval_type[et_name]["consistencies"].append(r.consistency_rate)

            # Aggregate trial error taxonomy
            for t in r.trials:
                if not t.passed:
                    error_taxonomy_counts[t.error_category] = (
                        error_taxonomy_counts.get(t.error_category, 0) + 1
                    )

        for cat_data in by_cat.values():
            scores = cat_data.pop("scores")
            cat_data["mean_score"] = round(sum(scores) / len(scores), 4) if scores else 0.0

        for risk_data in by_risk.values():
            scores = risk_data.pop("scores")
            risk_data["mean_score"] = round(sum(scores) / len(scores), 4) if scores else 0.0

        for et_data in by_eval_type.values():
            c_list = et_data.pop("consistencies")
            et_data["mean_consistency"] = round(sum(c_list) / len(c_list), 4) if c_list else 0.0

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
            total_trials=total_trials_all,
            successful_trials=successful_trials_all,
            mean_pass_at_k=mean_pass_at_k,
            mean_pass_pow_k=mean_pass_pow_k,
            mean_consistency_rate=mean_consistency,
            by_category=by_cat,
            by_risk=by_risk,
            by_eval_type=by_eval_type,
            error_taxonomy_counts=error_taxonomy_counts,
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
        trials_override: int | None = None,
    ) -> EvaluationReport:
        """Evaluate a pre-built Agent instance against a dataset (file path, dir path, or cases)."""
        if isinstance(dataset, (str, Path)):
            p = Path(dataset)
            is_file = await asyncio.to_thread(p.is_file)
            cases = self.load_case_from_file(p) if is_file else self.load_cases_from_directory(p)
        else:
            cases = list(dataset)
        return await self.run_cases(
            cases=cases,
            progress_cb=progress_cb,
            target_agent=agent,
            trials_override=trials_override,
        )
