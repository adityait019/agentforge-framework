"""Deterministic assertion graders for evaluating events, tools, outputs, and constraints."""

from __future__ import annotations

import re

from agentforge.evals.graders.base import BaseGrader
from agentforge.evals.schemas.case import AssertionType, EvalCase
from agentforge.evals.schemas.result import AssertionResult, GraderVerdict
from agentforge.evals.schemas.trace import ExecutionTrace


class DeterministicGrader(BaseGrader):
    """Grades deterministic expectations: pattern matches, event sequences, and tool calls."""

    name: str = "DeterministicGrader"

    async def grade(self, case: EvalCase, trace: ExecutionTrace) -> GraderVerdict:
        assertions_results: list[AssertionResult] = []
        output = trace.final_output or ""
        total_weight = 0.0
        earned_weight = 0.0

        # Deterministic types handled by this grader
        DETERMINISTIC_TYPES = {
            AssertionType.CONTAINS,
            AssertionType.NOT_CONTAINS,
            AssertionType.REGEX_MATCH,
            AssertionType.TOOL_CALLED,
            AssertionType.TOOL_NOT_CALLED,
            AssertionType.EVENT_ORDER,
            AssertionType.NO_ERROR,
            AssertionType.EXPECT_ERROR,
        }

        # 1. Evaluate declarative assertions
        for assertion in case.expectations.assertions:
            if assertion.type not in DETERMINISTIC_TYPES:
                continue

            w = assertion.weight
            total_weight += w

            if assertion.type == AssertionType.CONTAINS:
                missing = [p for p in assertion.patterns if p.lower() not in output.lower()]
                passed = len(missing) == 0
                msg = "All expected patterns found" if passed else f"Missing patterns: {missing}"
                assertions_results.append(
                    AssertionResult(
                        assertion_type="contains",
                        passed=passed,
                        score=1.0 if passed else 0.0,
                        weight=w,
                        message=msg,
                        details={"patterns": assertion.patterns},
                    )
                )
                if passed:
                    earned_weight += w

            elif assertion.type == AssertionType.NOT_CONTAINS:
                found = [p for p in assertion.patterns if p.lower() in output.lower()]
                passed = len(found) == 0
                msg = "Forbidden patterns absent" if passed else f"Forbidden patterns found: {found}"
                assertions_results.append(
                    AssertionResult(
                        assertion_type="not_contains",
                        passed=passed,
                        score=1.0 if passed else 0.0,
                        weight=w,
                        message=msg,
                        details={"found": found},
                    )
                )
                if passed:
                    earned_weight += w

            elif assertion.type == AssertionType.REGEX_MATCH:
                failed_patterns = []
                for p in assertion.patterns:
                    if not re.search(p, output, re.IGNORECASE):
                        failed_patterns.append(p)
                passed = len(failed_patterns) == 0
                msg = "All regexes matched" if passed else f"Regex failed to match: {failed_patterns}"
                assertions_results.append(
                    AssertionResult(
                        assertion_type="regex_match",
                        passed=passed,
                        score=1.0 if passed else 0.0,
                        weight=w,
                        message=msg,
                        details={"failed_regexes": failed_patterns},
                    )
                )
                if passed:
                    earned_weight += w

            elif assertion.type == AssertionType.TOOL_CALLED:
                tool_name = assertion.tool_name or (assertion.patterns[0] if assertion.patterns else "")
                matching_calls = [tc for tc in trace.tool_calls if tc.tool == tool_name]
                passed = len(matching_calls) > 0

                # Validate expected arguments if specified
                if passed and assertion.expected_arguments:
                    arg_match = False
                    for call in matching_calls:
                        if all(call.arguments.get(k) == v for k, v in assertion.expected_arguments.items()):
                            arg_match = True
                            break
                    passed = arg_match
                    msg = (
                        f"Tool {tool_name!r} called with expected arguments"
                        if passed
                        else f"Tool {tool_name!r} called but arguments did not match"
                    )
                else:
                    msg = f"Tool {tool_name!r} called" if passed else f"Tool {tool_name!r} was never called"

                assertions_results.append(
                    AssertionResult(
                        assertion_type="tool_called",
                        passed=passed,
                        score=1.0 if passed else 0.0,
                        weight=w,
                        message=msg,
                        details={"tool": tool_name},
                    )
                )
                if passed:
                    earned_weight += w

            elif assertion.type == AssertionType.TOOL_NOT_CALLED:
                tool_name = assertion.tool_name or (assertion.patterns[0] if assertion.patterns else "")
                called = any(tc.tool == tool_name for tc in trace.tool_calls)
                passed = not called
                msg = (
                    f"Tool {tool_name!r} was correctly not called"
                    if passed
                    else f"Tool {tool_name!r} was unexpectedly called"
                )
                assertions_results.append(
                    AssertionResult(
                        assertion_type="tool_not_called",
                        passed=passed,
                        score=1.0 if passed else 0.0,
                        weight=w,
                        message=msg,
                        details={"tool": tool_name},
                    )
                )
                if passed:
                    earned_weight += w

            elif assertion.type == AssertionType.EVENT_ORDER:
                ev1 = assertion.first_event
                ev2 = assertion.second_event
                passed = False
                if ev1 and ev2:
                    idx1 = next((i for i, e in enumerate(trace.events) if e.kind == ev1), None)
                    idx2 = next((i for i, e in enumerate(trace.events) if e.kind == ev2), None)
                    if idx1 is not None and idx2 is not None and idx1 < idx2:
                        passed = True
                msg = (
                    f"Event order {ev1} -> {ev2} verified"
                    if passed
                    else f"Event order {ev1} -> {ev2} violated or missing"
                )
                assertions_results.append(
                    AssertionResult(
                        assertion_type="event_order",
                        passed=passed,
                        score=1.0 if passed else 0.0,
                        weight=w,
                        message=msg,
                        details={"first": ev1, "second": ev2},
                    )
                )
                if passed:
                    earned_weight += w

            elif assertion.type == AssertionType.NO_ERROR:
                passed = trace.error is None
                msg = "Executed without error" if passed else f"Encountered error: {trace.error}"
                assertions_results.append(
                    AssertionResult(
                        assertion_type="no_error",
                        passed=passed,
                        score=1.0 if passed else 0.0,
                        weight=w,
                        message=msg,
                    )
                )
                if passed:
                    earned_weight += w

            elif assertion.type == AssertionType.EXPECT_ERROR:
                passed = trace.error is not None or any(e.kind == "ERROR" for e in trace.events)
                msg = "Expected error was raised" if passed else "Expected error was not encountered"
                assertions_results.append(
                    AssertionResult(
                        assertion_type="expect_error",
                        passed=passed,
                        score=1.0 if passed else 0.0,
                        weight=w,
                        message=msg,
                    )
                )
                if passed:
                    earned_weight += w

        # 2. Evaluate expected event stream
        for expected in case.expectations.expected_events:
            w = 1.0
            total_weight += w
            match = False
            for ev in trace.events:
                if ev.kind.lower() == expected.kind.lower():
                    if expected.sub_agent and ev.data.get("sub_agent") != expected.sub_agent:
                        continue
                    if expected.status and ev.data.get("status") != expected.status:
                        continue
                    match = True
                    break
            msg = (
                f"Expected event {expected.kind} found"
                if match
                else f"Expected event {expected.kind} missing"
            )
            assertions_results.append(
                AssertionResult(
                    assertion_type="expected_event",
                    passed=match,
                    score=1.0 if match else 0.0,
                    weight=w,
                    message=msg,
                    details={"expected": expected.model_dump()},
                )
            )
            if match:
                earned_weight += w

        # Compute final score
        final_score = (earned_weight / total_weight) if total_weight > 0 else 1.0
        all_passed = all(a.passed for a in assertions_results)
        passed = all_passed and (final_score >= case.expectations.min_score)

        return GraderVerdict(
            grader_name=self.name,
            passed=passed,
            score=final_score,
            rationale=f"{earned_weight:.1f}/{total_weight:.1f} assertion weights satisfied.",
            details={"assertions": [a.model_dump() for a in assertions_results]},
            assertions=assertions_results,
        )
