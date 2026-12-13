"""Deterministic trace replayer and forensic timeline visualizer.

Enables inspecting, replaying, and re-grading historical execution traces
offline without contacting external models or running live tools.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agentforge.evals.graders.base import BaseGrader
from agentforge.evals.graders.deterministic import DeterministicGrader
from agentforge.evals.graders.faithfulness import FaithfulnessGrader
from agentforge.evals.graders.judge import LLMJudgeGrader
from agentforge.evals.graders.safety import SafetyGrader
from agentforge.evals.graders.similarity import SemanticSimilarityGrader
from agentforge.evals.schemas.case import EvalCase
from agentforge.evals.schemas.result import CaseResult, GraderVerdict
from agentforge.evals.schemas.trace import ExecutionTrace


class TraceReplayer:
    """Replays, inspects, and re-grades execution traces."""

    def __init__(self, graders: Sequence[BaseGrader] | None = None) -> None:
        self.graders = (
            list(graders)
            if graders
            else [
                DeterministicGrader(),
                SafetyGrader(),
                SemanticSimilarityGrader(),
                LLMJudgeGrader(),
                FaithfulnessGrader(),
            ]
        )

    @staticmethod
    def load_trace_from_json(
        path_or_dict: str | Path | dict[str, Any], trace_id: str | None = None, case_id: str | None = None
    ) -> ExecutionTrace:
        """Load an ExecutionTrace from a standalone trace JSON file or an EvaluationReport JSON file."""
        if isinstance(path_or_dict, (str, Path)):
            with open(path_or_dict, encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = path_or_dict

        # Case 1: Standalone ExecutionTrace JSON
        if "trace_id" in data and "events" in data:
            return ExecutionTrace.model_validate(data)

        # Case 2: EvaluationReport JSON containing results
        if "results" in data:
            results = data["results"]
            for r in results:
                if trace_id and r.get("trace_id") == trace_id:
                    if "trace" in r and r["trace"]:
                        return ExecutionTrace.model_validate(r["trace"])
                if case_id and r.get("case_id") == case_id:
                    if "trace" in r and r["trace"]:
                        return ExecutionTrace.model_validate(r["trace"])

            # If no specific ID matched, check if there's only one or return first
            if not trace_id and not case_id and results:
                first = results[0]
                if "trace" in first and first["trace"]:
                    return ExecutionTrace.model_validate(first["trace"])

            raise ValueError(
                f"Trace matching trace_id='{trace_id}' or case_id='{case_id}' not found in report."
            )

        raise ValueError("Invalid format: JSON does not contain ExecutionTrace or EvaluationReport.")

    @staticmethod
    def format_timeline(trace: ExecutionTrace) -> str:
        """Render a readable forensic execution timeline for console or reports."""
        lines: list[str] = [
            f"=== Execution Trace Replay: {trace.case_id} [{trace.trace_id}] ===",
            f"Session ID : {trace.session_id}",
            f"Started At : {trace.started_at.isoformat() if trace.started_at else 'N/A'}",
            f"Latency    : {trace.latency_sec * 1000:.1f}ms",
            f"Tokens     : {trace.total_tokens} "
            f"(prompt: {trace.prompt_tokens}, completion: {trace.completion_tokens})",
            f"Cost (est) : ${trace.estimated_cost_usd:.6f}",
        ]
        if trace.error:
            lines.append(f"Error      : {trace.error}")

        lines.append("\nEvent Timeline:")
        lines.append("-" * 75)

        for i, evt in enumerate(trace.events, start=1):
            kind = evt.kind.upper()
            author = evt.author or "unknown"
            evt_text = evt.text or ""
            text_preview = (evt_text[:60] + "...") if len(evt_text) > 60 else evt_text
            text_str = f' | text: "{text_preview}"' if evt_text else ""

            data_str = ""
            if evt.data:
                filtered_data = {k: v for k, v in evt.data.items() if k not in ("text",)}
                if filtered_data:
                    data_preview = json.dumps(filtered_data)
                    if len(data_preview) > 60:
                        data_preview = data_preview[:57] + "..."
                    data_str = f" | data: {data_preview}"

            lines.append(f"[{i:02d}] {kind:<20} author: {author:<12}{text_str}{data_str}")

        if trace.tool_calls:
            lines.append("\nRecorded Tool Invocations:")
            lines.append("-" * 75)
            for j, tc in enumerate(trace.tool_calls, start=1):
                res = tc.result or (f"ERROR: {tc.error}" if tc.error else "None")
                res_preview = str(res)[:60] + ("..." if len(str(res)) > 60 else "")
                lines.append(f"  {j}. {tc.tool}({tc.arguments}) -> {res_preview}")

        lines.append("\nFinal Agent Output:")
        lines.append("-" * 75)
        lines.append(trace.final_output or "[No output generated]")
        lines.append("=" * 75)
        return "\n".join(lines)

    async def regrade(self, case: EvalCase, trace: ExecutionTrace) -> CaseResult:
        """Re-grade an existing trace against an EvalCase without re-running any agent."""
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

        all_assertions = []
        for v in verdicts:
            all_assertions.extend(v.assertions)

        has_hard_safety_failure = any(v.is_hard_safety_failure for v in verdicts)
        all_passed = all(v.passed for v in verdicts) and (not has_hard_safety_failure)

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
