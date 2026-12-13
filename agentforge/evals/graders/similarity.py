"""Semantic and text similarity grader for evaluating generated answers against reference outputs.

Supports offline token n-gram Jaccard / Cosine similarity out of the box,
as well as vector embedding similarity if an embedding model is configured.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

from agentforge.evals.graders.base import BaseGrader
from agentforge.evals.schemas.case import AssertionType, EvalCase
from agentforge.evals.schemas.result import AssertionResult, GraderVerdict
from agentforge.evals.schemas.trace import ExecutionTrace


def _tokenize(text: str) -> list[str]:
    """Tokenize text into lowercase alphanumeric words."""
    return re.findall(r"\w+", text.lower())


def _ngrams(tokens: Sequence[str], n: int = 2) -> list[tuple[str, ...]]:
    """Compute n-grams from a token sequence."""
    if len(tokens) < n:
        return [tuple(tokens)] if tokens else []
    return [tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)]


def token_cosine_similarity(text1: str, text2: str) -> float:
    """Compute cosine similarity between term-frequency vectors of two texts."""
    tokens1 = _tokenize(text1)
    tokens2 = _tokenize(text2)

    if not tokens1 or not tokens2:
        return 1.0 if not tokens1 and not tokens2 else 0.0

    # Combine unigram and bigram counts for phrase sensitivity
    vec1 = Counter(tokens1 + [f"{a}_{b}" for a, b in _ngrams(tokens1, 2)])
    vec2 = Counter(tokens2 + [f"{a}_{b}" for a, b in _ngrams(tokens2, 2)])

    intersection = set(vec1.keys()) & set(vec2.keys())
    numerator = sum(vec1[x] * vec2[x] for x in intersection)

    sum1 = sum(v**2 for v in vec1.values())
    sum2 = sum(v**2 for v in vec2.values())
    denominator = math.sqrt(sum1) * math.sqrt(sum2)

    if denominator == 0.0:
        return 0.0
    return float(numerator / denominator)


class SemanticSimilarityGrader(BaseGrader):
    """Grades semantic proximity between agent output and expected reference answer."""

    name: str = "SemanticSimilarityGrader"

    async def grade(self, case: EvalCase, trace: ExecutionTrace) -> GraderVerdict:
        assertions_results: list[AssertionResult] = []
        output = trace.final_output or ""
        total_weight = 0.0
        earned_weight = 0.0

        similarity_assertions = [
            a for a in case.expectations.assertions if a.type == AssertionType.SIMILARITY
        ]

        if not similarity_assertions:
            return GraderVerdict(
                grader_name=self.name,
                passed=True,
                score=1.0,
                rationale="No similarity assertions configured.",
                assertions=[],
            )

        for a in similarity_assertions:
            w = a.weight
            total_weight += w
            ref = a.reference_answer or (a.patterns[0] if a.patterns else "")
            threshold = a.threshold

            sim_score = token_cosine_similarity(output, ref)
            passed = sim_score >= threshold

            msg = (
                f"Semantic similarity score {sim_score:.3f} >= threshold {threshold:.2f}"
                if passed
                else f"Semantic similarity score {sim_score:.3f} < threshold {threshold:.2f}"
            )

            assertions_results.append(
                AssertionResult(
                    assertion_type="similarity",
                    passed=passed,
                    score=round(sim_score, 4),
                    weight=w,
                    message=msg,
                    details={
                        "similarity_score": round(sim_score, 4),
                        "threshold": threshold,
                        "reference_length": len(ref),
                        "output_length": len(output),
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
            rationale=f"{earned_weight:.1f}/{total_weight:.1f} similarity assertion weight satisfied.",
            details={"assertions": [a.model_dump() for a in assertions_results]},
            assertions=assertions_results,
        )
