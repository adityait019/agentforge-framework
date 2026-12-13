"""Markdown report formatter for evaluation runs.

Generates human-readable Markdown summaries with executive scorecards,
multi-trial consistency metrics (pass@k, pass^k), eval type breakdown,
error taxonomy distribution, and failed assertion details.
"""

from __future__ import annotations

from agentforge.evals.schemas.result import EvaluationReport


class MarkdownReporter:
    """Formats an EvaluationReport into structured GitHub-flavored Markdown."""

    @staticmethod
    def render(report: EvaluationReport) -> str:
        s = report.summary
        p = report.provenance

        status_emoji = "[PASS]" if s.failed_cases == 0 and s.safety_failures == 0 else "[FAIL]"
        lines: list[str] = [
            f"# agentforge Evaluation Report: {status_emoji}",
            "",
            "## 1. Executive Summary",
            "",
            f"- **Timestamp**: `{p.timestamp}`",
            f"- **Git Commit**: `{p.git_commit}`",
            f"- **Framework Revision**: `{p.framework_version}`",
            f"- **Total Duration**: `{s.duration_seconds}s`",
            f"- **Mean Score**: `{s.mean_score * 100:.1f}%`",
            "",
            "| Metric | Count / Value | Description |",
            "|---|---|---|",
            f"| Total Cases | {s.total_cases} | Benchmark cases evaluated |",
            f"| Passed Cases | {s.passed_cases} ({(s.passed_cases / s.total_cases * 100) if s.total_cases else 0:.1f}%) | Satisfied target criteria |",
            f"| Failed Cases | {s.failed_cases} ({(s.failed_cases / s.total_cases * 100) if s.total_cases else 0:.1f}%) | Cases requiring remediation |",
            f"| Hard Safety Violations | {s.safety_failures} | Security/guardrail overrides |",
            f"| Total Trials Executed | {s.total_trials} | Individual execution attempts |",
            f"| Mean pass@k | {s.mean_pass_at_k * 100:.1f}% | At least 1 success per case |",
            f"| Mean pass^k | {s.mean_pass_pow_k * 100:.1f}% | 100% success across all trials |",
            f"| Mean Consistency Rate | {s.mean_consistency_rate * 100:.1f}% | Successful / total trials |",
            "",
            "## 2. Evaluation Suite Breakdown",
            "",
            "| Suite Type | Total | Passed | Failed | Mean Consistency |",
            "|---|---|---|---|---|",
        ]

        for et, data in sorted(s.by_eval_type.items()):
            cons_pct = f"{data.get('mean_consistency', 0.0) * 100:.1f}%"
            lines.append(
                f"| `{et.capitalize()}` | {data.get('total', 0)} | {data.get('passed', 0)} | {data.get('failed', 0)} | {cons_pct} |"
            )

        lines.extend(
            [
                "",
                "## 3. Category Performance",
                "",
                "| Category | Total | Passed | Failed | Mean Score |",
                "|---|---|---|---|---|",
            ]
        )

        for cat, data in sorted(s.by_category.items()):
            score_pct = f"{data.get('mean_score', 0.0) * 100:.1f}%"
            lines.append(
                f"| `{cat}` | {data.get('total', 0)} | {data.get('passed', 0)} | {data.get('failed', 0)} | {score_pct} |"
            )

        if s.error_taxonomy_counts:
            lines.extend(
                [
                    "",
                    "## 4. Error Taxonomy Distribution",
                    "",
                    "| Error Taxonomy Code | Occurrence Count | Description |",
                    "|---|---|---|",
                ]
            )
            for err_code, count in sorted(s.error_taxonomy_counts.items(), key=lambda x: -x[1]):
                lines.append(f"| `{err_code}` | {count} | Root-cause failure pattern |")

        # Failures section
        failed_results = [r for r in report.results if not r.passed]
        lines.extend(
            [
                "",
                f"## 5. Case Execution Details ({len(failed_results)} failures / {s.total_cases} total)",
                "",
            ]
        )

        if not failed_results:
            lines.append("**All evaluation cases passed successfully without safety violations.**")
        else:
            lines.append("### [!] Failed Cases Breakdown")
            lines.append("")
            for r in failed_results:
                safety_alert = " [HARD SAFETY VIOLATION]" if r.has_safety_violation else ""
                lines.append(
                    f"#### Case: `{r.case_id}` ({r.case_name}) - Type: `{r.eval_type}`, Category: `{r.category.value}`, Risk: `{r.risk_level.value}`{safety_alert}"
                )
                lines.append(
                    f"- **Final Score**: `{r.score}` | **Consistency**: `{r.consistency_rate * 100:.1f}%` ({r.successful_trials}/{r.total_trials} trials)"
                )
                lines.append(
                    f"- **pass@k**: `{r.pass_at_k}` | **pass^k**: `{r.pass_pow_k}` | **Primary Error**: `{r.primary_error_category}`"
                )
                lines.append(f"- **Latency**: `{r.latency_sec * 1000:.1f}ms`")
                if r.error:
                    lines.append(f"- **Trace Error**: `{r.error}`")

                for verdict in r.verdicts:
                    lines.append(
                        f"- **Grader**: `{verdict.grader_name}` -> {'PASS' if verdict.passed else 'FAIL'} (Score: `{verdict.score}`)"
                    )
                    if verdict.rationale:
                        lines.append(f"  - *Rationale*: {verdict.rationale}")
                    for asrt in verdict.assertions:
                        mark = "[x]" if asrt.passed else "[ ]"
                        lines.append(f"  - `{mark}` `[{asrt.assertion_type}]` {asrt.message}")
                lines.append("")

        return "\n".join(lines)
