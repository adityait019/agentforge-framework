"""JUnit XML reporter for CI/CD pipeline integration (GitHub Actions, GitLab, Jenkins)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from agentforge.evals.schemas.result import EvaluationReport


class JUnitReporter:
    """Converts EvaluationReport into JUnit XML test suite format."""

    @staticmethod
    def render(report: EvaluationReport) -> str:
        s = report.summary

        testsuite = ET.Element(
            "testsuite",
            name="agentforge Evaluation Suite",
            tests=str(s.total_cases),
            failures=str(s.failed_cases),
            errors=str(s.safety_failures),
            time=f"{s.duration_seconds:.3f}",
            timestamp=report.provenance.timestamp.isoformat(),
        )

        for res in report.results:
            case_time = f"{res.latency_sec:.3f}"
            testcase = ET.SubElement(
                testsuite,
                "testcase",
                classname=f"evals.{res.category.value}",
                name=res.case_id,
                time=case_time,
            )

            if not res.passed:
                fail_type = "SafetyViolation" if res.has_safety_violation else "AssertionFailure"
                messages = []
                for verdict in res.verdicts:
                    for asrt in verdict.assertions:
                        if not asrt.passed:
                            messages.append(f"[{asrt.assertion_type}] {asrt.message}")
                    if verdict.rationale:
                        messages.append(f"Rationale: {verdict.rationale}")

                full_message = "\n".join(messages) or f"Case score: {res.score}"
                failure = ET.SubElement(
                    testcase,
                    "failure",
                    message=f"Score: {res.score}",
                    type=fail_type,
                )
                failure.text = full_message

        raw_xml: bytes = ET.tostring(testsuite, encoding="utf-8", xml_declaration=True)
        return raw_xml.decode("utf-8")

    @classmethod
    def save_xml(cls, report: EvaluationReport, file_path: Path | str) -> None:
        xml_content = cls.render(report)
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(xml_content)
