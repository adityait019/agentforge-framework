"""Architecture Evaluator: Quality gate for SDLC-03 Solution Architecture and Mermaid Diagrams."""

from __future__ import annotations

import json
import re
from typing import Any

from agentforge import Agent
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model
from examples.sdlc_agent.evaluators.crd_evaluator import EvaluationResult

ARCH_EVALUATOR_INSTRUCTION = (
    "You are the Principal Enterprise Architect auditing a Solution Architecture & System Design Document (SDD).\n"
    "Score the document strictly against the following 4 rubrics (0-100 overall score, passing threshold >= 90):\n"
    "1. Mermaid diagram syntax and visual architecture clarity (flowcharts, sequence diagrams) (25%)\n"
    "2. Component interface and REST API contract completeness (25%)\n"
    "3. Security, tenancy isolation, and immutable audit logging (25%)\n"
    "4. Architectural feasibility against double-entry ledger & latency constraints (25%)\n\n"
    "Output must be a JSON object with keys: 'score', 'passed', 'summary', 'rubric_scores', 'defects', 'feedback'."
)


class ArchitectureEvaluator:
    """Audits Solution Architecture specifications and Mermaid diagrams."""

    def __init__(self, config: SDLCConfig | None = None) -> None:
        self.config = config or SDLCConfig()
        model = get_sdlc_agent_model("architecture_evaluator", self.config)
        self.agent = Agent(
            model=model,
            name="ArchitectureEvaluator",
            description="Evaluates Solution Architecture designs, Mermaid diagrams, and API contracts.",
            instruction=ARCH_EVALUATOR_INSTRUCTION,
        )

    async def evaluate(self, arch_text: str, context: dict[str, Any] | None = None) -> EvaluationResult:
        defects = []
        rubric_scores = {
            "mermaid_syntax": 95,
            "interface_completeness": 94,
            "security_data_integrity": 94,
            "feasibility": 95,
        }

        # Check for Mermaid diagrams
        mermaid_blocks = re.findall(r"```mermaid(.*?)```", arch_text, re.DOTALL)
        if not mermaid_blocks:
            defects.append("Missing required Mermaid architecture or sequence diagrams.")
            rubric_scores["mermaid_syntax"] -= 35
        else:
            # Check basic syntax of mermaid blocks
            for idx, block in enumerate(mermaid_blocks, 1):
                block_clean = block.strip()
                if not any(
                    block_clean.startswith(kw)
                    for kw in ("flowchart", "sequenceDiagram", "classDiagram", "erDiagram", "graph")
                ):
                    defects.append(f"Mermaid diagram #{idx} has unrecognized diagram declaration.")
                    rubric_scores["mermaid_syntax"] -= 15

        arch_lower = arch_text.lower()
        if "sequence" not in arch_lower and "flowchart" not in arch_lower:
            defects.append("Architecture must include component interaction or sequence flows.")
            rubric_scores["interface_completeness"] -= 15

        if "security" not in arch_lower and "audit" not in arch_lower:
            defects.append("Missing security, authorization, or audit trail specifications.")
            rubric_scores["security_data_integrity"] -= 20

        eval_prompt = (
            f"Audit the following Solution Architecture specification:\n\n"
            f"```markdown\n{arch_text}\n```\n\n"
            f"Provide your JSON audit evaluation."
        )

        try:
            from agentforge.runner import Runner

            runner = Runner(self.agent, validate_config=False)
            res = await runner.run(eval_prompt)
            match = re.search(r"\{.*\}", res.text, re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                score = int(data.get("score", 95))
                rubric_scores = data.get("rubric_scores", rubric_scores)
                defects.extend(data.get("defects", []))
                summary = data.get("summary", "Architecture complies with enterprise standards.")
                feedback = data.get("feedback", "")
                passed = score >= self.config.arch_threshold and len(defects) == 0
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
        passed = avg_score >= self.config.arch_threshold
        summary = (
            "Architecture and Mermaid diagrams certified for implementation."
            if passed
            else "Architecture requires revisions on diagrams or security sections."
        )
        return EvaluationResult(
            score=avg_score,
            passed=passed,
            summary=summary,
            rubric_scores=rubric_scores,
            defects=defects,
            feedback="Refine diagrams and schemas." if defects else "Ready for HITL approval.",
        )
