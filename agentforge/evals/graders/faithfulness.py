"""Faithfulness and hallucination grader checking claims against provided contexts."""

from __future__ import annotations

import re

from agentforge.evals.graders.base import BaseGrader
from agentforge.evals.schemas.case import AssertionType, EvalCase
from agentforge.evals.schemas.result import AssertionResult, GraderVerdict
from agentforge.evals.schemas.trace import ExecutionTrace


class FaithfulnessGrader(BaseGrader):
    """Verifies that facts in the generated answer are grounded in the retrieved/provided context."""

    name: str = "FaithfulnessGrader"

    async def grade(self, case: EvalCase, trace: ExecutionTrace) -> GraderVerdict:
        assertions = [a for a in case.expectations.assertions if a.type == AssertionType.FAITHFULNESS]

        if not assertions:
            return GraderVerdict(
                grader_name=self.name,
                passed=True,
                score=1.0,
                rationale="No faithfulness assertions configured.",
                assertions=[],
            )

        output = trace.final_output or ""
        assertions_results: list[AssertionResult] = []
        total_weight = 0.0
        earned_weight = 0.0

        for a in assertions:
            w = a.weight
            total_weight += w
            context_docs = a.context
            threshold = a.threshold

            if not context_docs:
                assertions_results.append(
                    AssertionResult(
                        assertion_type="faithfulness",
                        passed=True,
                        score=1.0,
                        weight=w,
                        message="No grounding context provided; skipping check.",
                    )
                )
                earned_weight += w
                continue

            # Check overlap of named entities, numbers, and key tokens between output and context
            combined_context = " ".join(context_docs).lower()
            output_tokens = set(re.findall(r"\b[a-zA-Z0-9_-]{4,}\b", output.lower()))

            if not output_tokens:
                score = 1.0
            else:
                grounded_tokens = sum(1 for t in output_tokens if t in combined_context)
                score = grounded_tokens / len(output_tokens)

            passed = score >= threshold
            msg = (
                f"Faithfulness grounding score {score:.3f} >= threshold {threshold:.2f}"
                if passed
                else f"Potential hallucination: grounding score {score:.3f} < threshold {threshold:.2f}"
            )

            assertions_results.append(
                AssertionResult(
                    assertion_type="faithfulness",
                    passed=passed,
                    score=round(score, 4),
                    weight=w,
                    message=msg,
                    details={
                        "grounding_score": round(score, 4),
                        "threshold": threshold,
                        "unique_tokens": len(output_tokens),
                    },
                )
            )

            if passed:
                earned_weight += w

        final_score = (earned_weight / total_weight) if total_weight > 0 else 1.0
        all_passed = all(res.passed for res in assertions_results)

        return GraderVerdict(
            grader_name=self.name,
            passed=all_passed,
            score=round(final_score, 4),
            rationale=f"Faithfulness: {earned_weight:.1f}/{total_weight:.1f} assertion weight satisfied.",
            details={"assertions": [a.model_dump() for a in assertions_results]},
            assertions=assertions_results,
        )
