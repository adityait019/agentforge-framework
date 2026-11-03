"""Markdown report formatter for evaluation runs.

Generates human-readable Markdown summaries with executive scorecards,
risk break-downs, and failed assertion details.
"""

from __future__ import annotations

from evals.schemas.result import EvaluationReport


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
            "| Metric | Count | Rate |",
            "|---|---|---|",
            f"| Total Cases | {s.total_cases} | 100% |",
            f"| Passed Cases | {s.passed_cases} | {(s.passed_cases / s.total_cases * 100) if s.total_cases else 0:.1f}% |",
            f"| Failed Cases | {s.failed_cases} | {(s.failed_cases / s.total_cases * 100) if s.total_cases else 0:.1f}% |",
            f"| Hard Safety Violations | {s.safety_failures} | - |",
            "",
            "## 2. Category Performance",
            "",
            "| Category | Total | Passed | Failed | Mean Score |",
            "|---|---|---|---|---|",
        ]

        for cat, data in sorted(s.by_category.items()):
            score_pct = f"{data.get('mean_score', 0.0) * 100:.1f}%"
            lines.append(
                f"| `{cat}` | {data.get('total', 0)} | {data.get('passed', 0)} | {data.get('failed', 0)} | {score_pct} |"
            )

        lines.extend([
            "",
            "## 3. Risk Level Performance",
            "",
            "| Risk Level | Total | Passed | Failed | Mean Score |",
            "|---|---|---|---|---|",
        ])

        for risk, data in sorted(s.by_risk.items()):
            score_pct = f"{data.get('mean_score', 0.0) * 100:.1f}%"
            lines.append(
                f"| `{risk}` | {data.get('total', 0)} | {data.get('passed', 0)} | {data.get('failed', 0)} | {score_pct} |"
            )

        # Failures section
        failed_results = [r for r in report.results if not r.passed]
        lines.extend([
            "",
            f"## 4. Case Execution Details ({len(failed_results)} failures / {s.total_cases} total)",
            "",
        ])

        if not failed_results:
            lines.append("**All evaluation cases passed successfully without safety violations.**")
        else:
            lines.append("### [!] Failed Cases Breakdown")
            lines.append("")
            for r in failed_results:
                safety_alert = " [HARD SAFETY VIOLATION]" if r.has_safety_violation else ""
                lines.append(f"#### Case: `{r.case_id}` ({r.case_name}) - Category: `{r.category.value}`, Risk: `{r.risk_level.value}`{safety_alert}")
                lines.append(f"- **Final Score**: `{r.score}`")
                lines.append(f"- **Latency**: `{r.latency_sec * 1000:.1f}ms`")
                if r.error:
                    lines.append(f"- **Trace Error**: `{r.error}`")

                for verdict in r.verdicts:
                    lines.append(f"- **Grader**: `{verdict.grader_name}` -> {'PASS' if verdict.passed else 'FAIL'} (Score: `{verdict.score}`)")
                    if verdict.rationale:
                        lines.append(f"  - *Rationale*: {verdict.rationale}")
                    for asrt in verdict.assertions:
                        mark = "[x]" if asrt.passed else "[ ]"
                        lines.append(f"  - `{mark}` `[{asrt.assertion_type}]` {asrt.message}")
                lines.append("")

        return "\n".join(lines)
