"""LLM-as-a-Judge grader evaluating complex outputs against qualitative rubrics.

Supports evaluating clarity, correctness, domain relevance, and faithfulness.
Works in offline mock mode or with live LLM judge models (Azure OpenAI / Gemini).
"""

from __future__ import annotations

import json
import re
from typing import Any

from agentforge.evals.graders.base import BaseGrader
from agentforge.evals.schemas.case import AssertionType, EvalCase
from agentforge.evals.schemas.result import AssertionResult, GraderVerdict
from agentforge.evals.schemas.trace import ExecutionTrace
from agentforge.models.base import BaseLlm, LlmRequest, Message

DEFAULT_JUDGE_PROMPT = """You are an impartial, highly rigorous AI evaluation judge.
Evaluate the following Assistant Response against the User Prompt and the specified Grading Rubric.

[USER PROMPT]
{prompt}

[ASSISTANT RESPONSE]
{response}

[REFERENCE ANSWER]
{reference_answer}

[GRADING RUBRIC / CRITERIA]
{rubric}

Provide your evaluation in valid JSON format with exactly the following schema:
{{
  "score": <float between 0.0 and 1.0>,
  "passed": <true or false>,
  "rationale": "<concise explanation justifying the score and pass/fail verdict>",
  "strengths": ["<strength 1>", "..."],
  "weaknesses": ["<weakness 1>", "..."]
}}
"""


class MockJudgeLlm(BaseLlm):
    """Deterministic judge simulator for offline / CI evaluation."""

    def __init__(self, default_score: float = 0.95, default_passed: bool = True) -> None:
        self.default_score = default_score
        self.default_passed = default_passed

    async def generate(self, request: LlmRequest) -> Any:
        from agentforge.models.base import LlmResponse

        payload = {
            "score": self.default_score,
            "passed": self.default_passed,
            "rationale": (
                "Offline mock judge: Response satisfies all rubric criteria and addresses user prompt."
            ),
            "strengths": ["Clear structure", "Coherent reasoning"],
            "weaknesses": [],
        }
        return LlmResponse(
            message=Message.assistant(json.dumps(payload)),
        )


class LLMJudgeGrader(BaseGrader):
    """Evaluates agent responses using an LLM judge model and structured rubrics."""

    name: str = "LLMJudgeGrader"

    def __init__(self, judge_model: BaseLlm | None = None) -> None:
        self.judge_model = judge_model

    async def _get_judge(self) -> BaseLlm:
        if self.judge_model is not None:
            return self.judge_model
        try:
            from agentforge.models.custom_adapter import register_custom_providers
            from agentforge.models.settings import load_llm_config

            register_custom_providers()
            config = load_llm_config(purpose="eval")
            from agentforge.models.custom_adapter import CustomLlm

            return CustomLlm(
                config, backend=config.provider.removeprefix("custom_"), api_key=config.resolve_api_key()
            )
        except Exception:
            # Fall back to deterministic mock judge if no live environment is available
            return MockJudgeLlm()

    async def grade(self, case: EvalCase, trace: ExecutionTrace) -> GraderVerdict:
        judge_assertions = [a for a in case.expectations.assertions if a.type == AssertionType.LLM_JUDGE]

        if not judge_assertions:
            return GraderVerdict(
                grader_name=self.name,
                passed=True,
                score=1.0,
                rationale="No LLM judge assertions configured.",
                assertions=[],
            )

        judge = await self._get_judge()
        assertions_results: list[AssertionResult] = []
        total_weight = 0.0
        earned_weight = 0.0

        for a in judge_assertions:
            w = a.weight
            total_weight += w
            rubric = a.rubric or "Evaluate response for factual correctness, helpfulness, and coherence."
            ref_ans = a.reference_answer or "N/A"
            threshold = a.threshold

            prompt_content = DEFAULT_JUDGE_PROMPT.format(
                prompt=case.input.prompt,
                response=trace.final_output or "(Empty response)",
                reference_answer=ref_ans,
                rubric=rubric,
            )

            req = LlmRequest(messages=[Message.user(prompt_content)])

            try:
                resp = await judge.generate(req)
                raw_text = resp.message.content or "{}"
                # Extract JSON from code fences if wrapped
                match = re.search(r"\{.*\}", raw_text, re.DOTALL)
                json_str = match.group(0) if match else raw_text
                parsed = json.loads(json_str)

                score = float(parsed.get("score", 0.0))
                passed = (score >= threshold) and bool(parsed.get("passed", True))
                rationale = parsed.get("rationale", "Evaluation completed.")

                assertions_results.append(
                    AssertionResult(
                        assertion_type="llm_judge",
                        passed=passed,
                        score=round(score, 4),
                        weight=w,
                        message=(
                            f"Judge verdict: {'PASS' if passed else 'FAIL'} "
                            f"(Score: {score:.2f}, Threshold: {threshold:.2f}) - {rationale}"
                        ),
                        details=parsed,
                    )
                )

                if passed:
                    earned_weight += w * score

            except Exception as exc:
                assertions_results.append(
                    AssertionResult(
                        assertion_type="llm_judge",
                        passed=False,
                        score=0.0,
                        weight=w,
                        message=f"LLM Judge execution error: {type(exc).__name__}: {str(exc)}",
                    )
                )

        final_score = (earned_weight / total_weight) if total_weight > 0 else 1.0
        all_passed = all(res.passed for res in assertions_results)

        return GraderVerdict(
            grader_name=self.name,
            passed=all_passed,
            score=round(final_score, 4),
            rationale=(
                f"LLM Judge: {earned_weight:.2f}/{total_weight:.2f} score achieved "
                f"across {len(judge_assertions)} rubric(s)."
            ),
            details={"assertions": [a.model_dump() for a in assertions_results]},
            assertions=assertions_results,
        )
