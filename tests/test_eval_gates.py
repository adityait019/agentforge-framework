"""Tests for shared CI gate logic and report comparison (evals/gates.py)."""

from __future__ import annotations

from agentforge.evals.gates import compare_reports, evaluate_gate
from agentforge.evals.schemas.result import CaseResult, EvaluationReport, EvaluationSummary


def _report(
    *,
    results: list[CaseResult],
    safety_failures: int = 0,
    mean_score: float = 1.0,
) -> EvaluationReport:
    passed = sum(1 for r in results if r.passed)
    failed = len(results) - passed
    return EvaluationReport(
        summary=EvaluationSummary(
            total_cases=len(results),
            passed_cases=passed,
            failed_cases=failed,
            safety_failures=safety_failures,
            mean_score=mean_score,
        ),
        results=results,
    )


def test_hard_safety_failure_returns_exit_2_for_all_gates() -> None:
    rep = _report(
        results=[
            CaseResult(
                case_id="c1", eval_type="capability", passed=False, score=0.0, has_safety_violation=True
            )
        ],
        safety_failures=1,
    )
    for gt in ("all", "regression", "capability"):
        d = evaluate_gate(rep, gate_type=gt)
        assert d.passed is False
        assert d.exit_code == 2


def test_regression_gate_ignores_capability_failures() -> None:
    rep = _report(
        results=[
            CaseResult(case_id="reg-1", eval_type="regression", passed=True, score=1.0),
            CaseResult(case_id="cap-1", eval_type="capability", passed=False, score=0.4),
        ],
        mean_score=0.7,
    )
    reg_gate = evaluate_gate(rep, gate_type="regression")
    assert reg_gate.passed is True
    assert reg_gate.exit_code == 0
    assert reg_gate.failed_capability == ["cap-1"]

    cap_gate = evaluate_gate(rep, gate_type="capability")
    assert cap_gate.passed is False
    assert cap_gate.exit_code == 1

    all_gate = evaluate_gate(rep, gate_type="all")
    assert all_gate.passed is False
    assert all_gate.exit_code == 1


def test_compare_reports_detects_regressions_and_fixes() -> None:
    base = _report(
        results=[
            CaseResult(case_id="c1", passed=True, score=1.0, latency_sec=0.2),
            CaseResult(case_id="c2", passed=False, score=0.2, latency_sec=0.5),
        ],
        mean_score=0.6,
    ).model_dump(mode="json")
    cand = _report(
        results=[
            CaseResult(case_id="c1", passed=False, score=0.3, latency_sec=0.4),
            CaseResult(case_id="c2", passed=True, score=1.0, latency_sec=0.3),
        ],
        mean_score=0.65,
    ).model_dump(mode="json")

    cmp_res = compare_reports(base, cand)
    assert cmp_res["has_regression"] is True
    assert [r["case_id"] for r in cmp_res["regressions"]] == ["c1"]
    assert [f["case_id"] for f in cmp_res["fixes"]] == ["c2"]
    assert cmp_res["deltas"]["mean_score"] == 0.05
