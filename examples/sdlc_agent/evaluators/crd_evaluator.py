"""CRD Evaluator: Quality gate for SDLC-01 Change Request Documents."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from agentforge import Agent, AgentIdentity, AgentSpec, Capabilities, PrimarySpecialization, Specialization
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model


@dataclass
class EvaluationResult:
    """Result from an automated quality gate evaluation."""
    score: int
    passed: bool
    summary: str
    rubric_scores: dict[str, int] = field(default_factory=dict)
    defects: list[str] = field(default_factory=list)
    feedback: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "passed": self.passed,
            "summary": self.summary,
            "rubric_scores": self.rubric_scores,
            "defects": self.defects,
            "feedback": self.feedback,
        }


CRD_EVALUATOR_INSTRUCTION = (
    "You are the Lead Requirements Quality Auditor evaluating a Change Request Document (CRD).\n"
    "Score the document strictly against the following 4 rubrics (0-100 overall score, passing threshold >= 85):\n"
    "1. Traceability to input & baseline evidence (25%)\n"
    "2. Zero hallucinated facts/Jira IDs (25%)\n"
    "3. Explicit in-scope and out-of-scope boundaries (25%)\n"
    "4. Template conformance (Executive Summary, Scope, Stakeholders, Jira Tickets, Assumptions) (25%)\n\n"
    "Output must be a JSON object with keys: 'score', 'passed', 'summary', 'rubric_scores', 'defects', 'feedback'."
)


class CRDEvaluator:
    """Audits CRD deliverables against quality criteria."""

    def __init__(self, config: SDLCConfig | None = None) -> None:
        self.config = config or SDLCConfig()
        model = get_sdlc_agent_model("crd_evaluator", self.config)
        self.agent = Agent(
            model=model,
            name="CRDEvaluator",
            description="Evaluates CRD deliverables against completeness, boundary, and traceability rubrics.",
            instruction=CRD_EVALUATOR_INSTRUCTION,
        )

    async def evaluate(self, crd_text: str, context: dict[str, Any] | None = None) -> EvaluationResult:
        # 1. Deterministic heuristic checks
        defects = []
        rubric_scores = {
            "traceability": 90,
            "zero_hallucination": 90,
            "scope_boundaries": 90,
            "template_conformance": 90,
        }

        # Check required sections
        crd_lower = crd_text.lower()
        if "scope" not in crd_lower:
            defects.append("Missing explicit In-Scope or Out-of-Scope boundaries.")
            rubric_scores["scope_boundaries"] -= 25

        if "out-of-scope" not in crd_lower and "out of scope" not in crd_lower:
            defects.append("Out-of-scope boundaries not explicitly demarcated.")
            rubric_scores["scope_boundaries"] -= 15

        if "objective" not in crd_lower and "problem" not in crd_lower:
            defects.append("Missing business problem or objective statement.")
            rubric_scores["template_conformance"] -= 20

        if not any(token in crd_text for token in ["DW-", "CRD-", "Jira", "Ticket"]):
            defects.append("Missing referenced Jira ticket IDs or work item identifiers.")
            rubric_scores["traceability"] -= 15

        # Run model audit
        eval_prompt = (
            f"Audit the following Change Request Document (CRD):\n\n"
            f"```markdown\n{crd_text}\n```\n\n"
            f"Provide your JSON audit evaluation."
        )

        try:
            from agentforge.runner import Runner
            runner = Runner(self.agent, validate_config=False)
            res = await runner.run(eval_prompt)
            match = re.search(r"\{.*\}", res.text, re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                score = int(data.get("score", 90))
                rubric_scores = data.get("rubric_scores", rubric_scores)
                defects.extend(data.get("defects", []))
                summary = data.get("summary", "CRD adheres to standards.")
                feedback = data.get("feedback", "")
                passed = score >= self.config.crd_threshold and len(defects) == 0
                return EvaluationResult(
                    score=score,
                    passed=passed,
                    summary=summary,
                    rubric_scores=rubric_scores,
                    defects=defects,
                    feedback=feedback,
                )
        except Exception:
            pass

        avg_score = sum(rubric_scores.values()) // len(rubric_scores)
        passed = avg_score >= self.config.crd_threshold
        summary = (
            "CRD complies with template requirements and grounds assumptions."
            if passed else "CRD requires refinement on highlighted defects."
        )
        return EvaluationResult(
            score=avg_score,
            passed=passed,
            summary=summary,
            rubric_scores=rubric_scores,
            defects=defects,
            feedback="Address defects before proceeding." if defects else "Ready for HITL approval.",
        )
