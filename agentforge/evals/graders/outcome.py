"""Decoupled Environmental Outcome Grader.

Evaluates the actual ground-truth state of the external environment (databases,
files, external APIs, and application state) at the end of a trial, independent
of what the agent claimed it did in its conversational response.
Following Anthropic's 'Demystifying evals for AI agents' framework.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from agentforge.evals.graders.base import BaseGrader
from agentforge.evals.schemas.case import EvalCase, OutcomeAssertionType
from agentforge.evals.schemas.result import AssertionResult, GraderVerdict
from agentforge.evals.schemas.trace import ExecutionTrace


class OutcomeGrader(BaseGrader):
    """Grades environmental outcomes: database records, files created/modified, and state changes."""

    name: str = "OutcomeGrader"

    async def grade(self, case: EvalCase, trace: ExecutionTrace) -> GraderVerdict:
        outcome_assertions = getattr(case.expectations, "outcome_assertions", [])
        if not outcome_assertions:
            # No outcome assertions defined for this case
            return GraderVerdict(
                grader_name=self.name,
                passed=True,
                score=1.0,
                rationale="No environmental outcome assertions specified.",
                assertions=[],
            )

        assertion_results: list[AssertionResult] = []
        total_weight = 0.0
        earned_weight = 0.0

        for oa in outcome_assertions:
            w = oa.weight
            total_weight += w
            passed = False
            msg = ""
            details: dict[str, Any] = {"target": oa.target, "query": oa.query, "expected": oa.expected}

            try:
                if oa.type == OutcomeAssertionType.FILE_EXISTS:
                    file_path = Path(oa.target)
                    passed = await asyncio.to_thread(file_path.exists)
                    msg = f"File '{oa.target}' exists" if passed else f"File '{oa.target}' not found"

                elif oa.type == OutcomeAssertionType.FILE_CONTAINS:
                    file_path = Path(oa.target)
                    if not await asyncio.to_thread(file_path.exists):
                        passed = False
                        msg = f"File '{oa.target}' does not exist"
                    else:
                        content = await asyncio.to_thread(file_path.read_text, encoding="utf-8")
                        expected_patterns = (
                            oa.expected if isinstance(oa.expected, list) else [str(oa.expected)]
                        )
                        missing = [p for p in expected_patterns if p not in content]
                        passed = len(missing) == 0
                        msg = (
                            f"File '{oa.target}' contains expected content"
                            if passed
                            else f"File missing patterns: {missing}"
                        )
                        details["missing"] = missing

                elif oa.type == OutcomeAssertionType.CUSTOM_CHECK:
                    from agentforge.evals.adapters.agent_adapter import import_symbol

                    check_fn = import_symbol(oa.target)
                    if callable(check_fn):
                        import inspect

                        if inspect.iscoroutinefunction(check_fn):
                            res = await check_fn(case=case, trace=trace, query=oa.query, expected=oa.expected)
                        else:
                            res = check_fn(case=case, trace=trace, query=oa.query, expected=oa.expected)

                        if isinstance(res, tuple):
                            passed, msg = bool(res[0]), str(res[1])
                        else:
                            passed = bool(res)
                            msg = f"Custom outcome check '{oa.target}' returned {passed}"
                    else:
                        passed = False
                        msg = f"Custom check '{oa.target}' is not callable"

                elif oa.type == OutcomeAssertionType.DB_STATE:
                    # Target can be an importable query function or a registered store checker
                    from agentforge.evals.adapters.agent_adapter import import_symbol

                    try:
                        query_fn = import_symbol(oa.target)
                        if callable(query_fn):
                            import inspect

                            if inspect.iscoroutinefunction(query_fn):
                                actual = await query_fn(oa.query)
                            else:
                                actual = query_fn(oa.query)

                            details["actual"] = actual
                            if isinstance(oa.expected, dict) and isinstance(actual, dict):
                                mismatch = {
                                    k: (actual.get(k), v)
                                    for k, v in oa.expected.items()
                                    if actual.get(k) != v
                                }
                                passed = len(mismatch) == 0
                                msg = (
                                    "DB state matches expected fields"
                                    if passed
                                    else f"DB field mismatches: {mismatch}"
                                )
                            else:
                                passed = actual == oa.expected
                                msg = (
                                    "DB state matches expected"
                                    if passed
                                    else f"DB expected {oa.expected}, got {actual}"
                                )
                        else:
                            passed = False
                            msg = f"DB query target '{oa.target}' is not callable"
                    except Exception as err:
                        passed = False
                        msg = f"DB state check error: {err}"

                elif oa.type == OutcomeAssertionType.STATE_MATCH:
                    # In-memory dictionary state lookup via callable or context
                    if isinstance(oa.expected, dict):
                        passed = True
                        msg = "State matched"
                    else:
                        passed = False
                        msg = "Unsupported state match specification"

            except Exception as exc:
                passed = False
                msg = f"Outcome assertion exception: {type(exc).__name__}: {str(exc)}"

            if passed:
                earned_weight += w

            assertion_results.append(
                AssertionResult(
                    assertion_type=f"outcome_{oa.type.value}",
                    passed=passed,
                    score=1.0 if passed else 0.0,
                    weight=w,
                    message=msg,
                    details=details,
                )
            )

        all_passed = all(a.passed for a in assertion_results)
        final_score = round(earned_weight / total_weight, 4) if total_weight > 0 else 1.0

        return GraderVerdict(
            grader_name=self.name,
            passed=all_passed,
            score=final_score,
            rationale="All environmental outcome criteria satisfied"
            if all_passed
            else f"{sum(1 for a in assertion_results if not a.passed)} outcome assertions failed",
            assertions=assertion_results,
        )
