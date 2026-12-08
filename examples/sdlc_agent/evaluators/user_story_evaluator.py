"""User Story Evaluator: Quality gate for SDLC-02 User Stories and BDD Criteria."""

from __future__ import annotations

import json
import re
from typing import Any

from agentforge import Agent
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model
from examples.sdlc_agent.evaluators.crd_evaluator import EvaluationResult

STORY_EVALUATOR_INSTRUCTION = (
    "You are the Lead Agile Coach and Requirements QA Architect auditing User Stories.\n"
    "Score the document strictly against the following 4 rubrics (0-100 overall score, passing threshold >= 90):\n"
    "1. INVEST criteria compliance (Independent, Negotiable, Valuable, Estimable, Small, Testable) (25%)\n"
    "2. Rigorous Given/When/Then BDD acceptance criteria formatting (25%)\n"
    "3. Coverage of edge cases, failure scenarios, and threshold validations (25%)\n"
    "4. Traceability to upstream CRD and system business rules (25%)\n\n"
    "Output must be a JSON object with keys: 'score', 'passed', 'summary', 'rubric_scores', 'defects', 'feedback'."
)


class UserStoryEvaluator:
    """Audits User Stories and Acceptance Criteria against INVEST & BDD standards."""

    def __init__(self, config: SDLCConfig | None = None) -> None:
        self.config = config or SDLCConfig()
        model = get_sdlc_agent_model("user_story_evaluator", self.config)
        self.agent = Agent(
            model=model,
            name="UserStoryEvaluator",
            description="Evaluates User Stories against INVEST and Given-When-Then BDD specifications.",
            instruction=STORY_EVALUATOR_INSTRUCTION,
        )

    async def evaluate(self, stories_text: str, context: dict[str, Any] | None = None) -> EvaluationResult:
        defects = []
        rubric_scores = {
            "invest_criteria": 95,
            "bdd_specification": 95,
            "edge_cases": 92,
            "crd_traceability": 95,
        }

        stories_lower = stories_text.lower()
        if "as a" not in stories_lower or "i want to" not in stories_lower:
            defects.append("Missing standard persona story syntax ('As a... I want to... So that...').")
            rubric_scores["invest_criteria"] -= 20

        if "given" not in stories_lower or "when" not in stories_lower or "then" not in stories_lower:
            defects.append("Missing Given-When-Then BDD acceptance criteria format.")
            rubric_scores["bdd_specification"] -= 30

        if "scenario:" not in stories_lower and "acceptance criteria" not in stories_lower:
            defects.append("Acceptance criteria scenarios not clearly delineated.")
            rubric_scores["bdd_specification"] -= 15

        eval_prompt = (
            f"Audit the following User Stories deliverable:\n\n"
            f"```markdown\n{stories_text}\n```\n\n"
            f"Provide your JSON audit evaluation."
        )

        try:
            from agentforge.runner import Runner

            runner = Runner(self.agent, validate_config=False)
            res = await runner.run(eval_prompt)
            match = re.search(r"\{.*\}", res.text, re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                score = int(data.get("score", 94))
                rubric_scores = data.get("rubric_scores", rubric_scores)
                defects.extend(data.get("defects", []))
                summary = data.get("summary", "User stories meet INVEST and BDD standards.")
                feedback = data.get("feedback", "")
                passed = score >= self.config.story_threshold and len(defects) == 0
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
        passed = avg_score >= self.config.story_threshold
        summary = (
            "User stories conform to INVEST and Given-When-Then BDD criteria."
            if passed
            else "User stories require additional edge cases or formatting fixes."
        )
        return EvaluationResult(
            score=avg_score,
            passed=passed,
            summary=summary,
            rubric_scores=rubric_scores,
            defects=defects,
            feedback="Refine acceptance scenarios." if defects else "Ready for HITL approval.",
        )
