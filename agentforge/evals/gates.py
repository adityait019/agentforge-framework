"""Shared CI release gate and report-comparison logic for CLI and Dev Console."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from agentforge.evals.schemas.result import EvaluationReport


@dataclass(frozen=True)
class GateDecision:
    """Outcome of enforcing CI release gates on an ``EvaluationReport``."""

    passed: bool
    exit_code: int
    gate_type: str
    reason: str
    safety_failures: int = 0
    failed_regression: list[str] = field(default_factory=list)
    failed_capability: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_gate(report: EvaluationReport, gate_type: str = "all") -> GateDecision:
    """Apply hard-safety and gate-type rules identically across CLI and Dev UI."""
    failed_reg = [r.case_id for r in report.results if r.eval_type == "regression" and not r.passed]
    failed_cap = [r.case_id for r in report.results if r.eval_type == "capability" and not r.passed]
    safety = report.summary.safety_failures

    if safety > 0:
        return GateDecision(
            passed=False,
            exit_code=2,
            gate_type=gate_type,
            reason="Hard safety violation detected!",
            safety_failures=safety,
            failed_regression=failed_reg,
            failed_capability=failed_cap,
        )

    if gate_type == "regression":
        if failed_reg:
            return GateDecision(
                passed=False,
                exit_code=1,
                gate_type=gate_type,
                reason=f"{len(failed_reg)} regression case(s) failed!",
                failed_regression=failed_reg,
                failed_capability=failed_cap,
            )
        notice = f" ({len(failed_cap)} non-blocking capability case(s) failed)" if failed_cap else ""
        return GateDecision(
            passed=True,
            exit_code=0,
            gate_type=gate_type,
            reason=f"Regression gate passed{notice}.",
            failed_regression=failed_reg,
            failed_capability=failed_cap,
        )

    if gate_type == "capability":
        if failed_cap:
            return GateDecision(
                passed=False,
                exit_code=1,
                gate_type=gate_type,
                reason=f"{len(failed_cap)} capability case(s) failed!",
                failed_regression=failed_reg,
                failed_capability=failed_cap,
            )
        return GateDecision(
            passed=True,
            exit_code=0,
            gate_type=gate_type,
            reason="Capability gate passed.",
            failed_regression=failed_reg,
            failed_capability=failed_cap,
        )

    if report.summary.failed_cases > 0:
        return GateDecision(
            passed=False,
            exit_code=1,
            gate_type=gate_type,
            reason=f"{report.summary.failed_cases} case(s) failed.",
            failed_regression=failed_reg,
            failed_capability=failed_cap,
        )

    return GateDecision(
        passed=True,
        exit_code=0,
        gate_type=gate_type,
        reason="All cases passed.",
        failed_regression=failed_reg,
        failed_capability=failed_cap,
    )


def compare_reports(
    base_data: dict[str, Any],
    cand_data: dict[str, Any],
    *,
    threshold: float = 0.05,
) -> dict[str, Any]:
    """Compare baseline and candidate ``EvaluationReport`` dicts for regressions and deltas."""
    base_sum = base_data.get("summary", {})
    cand_sum = cand_data.get("summary", {})

    b_score = float(base_sum.get("mean_score", 0.0))
    c_score = float(cand_sum.get("mean_score", 0.0))
    score_delta = round(c_score - b_score, 4)

    b_pass = int(base_sum.get("passed_cases", 0))
    c_pass = int(cand_sum.get("passed_cases", 0))
    pass_delta = c_pass - b_pass

    b_safety = int(base_sum.get("safety_failures", 0))
    c_safety = int(cand_sum.get("safety_failures", 0))
    safety_delta = c_safety - b_safety

    b_cons = float(base_sum.get("mean_consistency_rate", 1.0))
    c_cons = float(cand_sum.get("mean_consistency_rate", 1.0))
    cons_delta = round(c_cons - b_cons, 4)

    b_dur = float(base_sum.get("duration_seconds", 0.0))
    c_dur = float(cand_sum.get("duration_seconds", 0.0))

    b_tok = int(base_sum.get("total_tokens", 0))
    c_tok = int(cand_sum.get("total_tokens", 0))

    base_cases = {r["case_id"]: r for r in base_data.get("results", []) if "case_id" in r}
    cand_cases = {r["case_id"]: r for r in cand_data.get("results", []) if "case_id" in r}

    regressions: list[dict[str, Any]] = []
    fixes: list[dict[str, Any]] = []
    case_deltas: list[dict[str, Any]] = []

    for cid in sorted(set(base_cases) | set(cand_cases)):
        br = base_cases.get(cid)
        cr = cand_cases.get(cid)
        b_ok = bool(br.get("passed")) if br else None
        c_ok = bool(cr.get("passed")) if cr else None
        b_cs = float(br.get("score", 0.0)) if br else None
        c_cs = float(cr.get("score", 0.0)) if cr else None
        b_lat = float(br.get("latency_sec", 0.0)) if br else None
        c_lat = float(cr.get("latency_sec", 0.0)) if cr else None

        entry = {
            "case_id": cid,
            "baseline_passed": b_ok,
            "candidate_passed": c_ok,
            "baseline_score": b_cs,
            "candidate_score": c_cs,
            "score_delta": round(c_cs - b_cs, 4) if (b_cs is not None and c_cs is not None) else None,
            "latency_delta_sec": (
                round(c_lat - b_lat, 3) if (b_lat is not None and c_lat is not None) else None
            ),
        }
        case_deltas.append(entry)
        if b_ok is True and c_ok is False:
            regressions.append(entry)
        elif b_ok is False and c_ok is True:
            fixes.append(entry)

    has_regression = (score_delta < -threshold) or (c_safety > b_safety) or len(regressions) > 0

    return {
        "baseline_run_id": base_data.get("run_id"),
        "candidate_run_id": cand_data.get("run_id"),
        "has_regression": has_regression,
        "deltas": {
            "mean_score": score_delta,
            "passed_cases": pass_delta,
            "safety_failures": safety_delta,
            "mean_consistency_rate": cons_delta,
            "duration_seconds": round(c_dur - b_dur, 3),
            "total_tokens": c_tok - b_tok,
        },
        "regressions": regressions,
        "fixes": fixes,
        "cases": case_deltas,
    }
