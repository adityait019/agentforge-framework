"""JSON / JSONL reporter for machine-readable evaluation results."""

from __future__ import annotations

import json
from pathlib import Path

from agentforge.evals.schemas.result import EvaluationReport


class JsonReporter:
    """Serializes EvaluationReport to formatted JSON or streaming JSONL."""

    @staticmethod
    def to_json(report: EvaluationReport, indent: int = 2) -> str:
        return report.model_dump_json(indent=indent)

    @staticmethod
    def save_json(report: EvaluationReport, file_path: Path | str, indent: int = 2) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(report.model_dump_json(indent=indent))

    @staticmethod
    def save_jsonl(report: EvaluationReport, file_path: Path | str) -> None:
        """Saves case results line-by-line for fast streaming ingestion."""
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            # First line: Metadata/Summary
            header = {
                "type": "summary",
                "provenance": report.provenance.model_dump(),
                "summary": report.summary.model_dump(),
            }
            f.write(json.dumps(header) + "\n")
            for res in report.results:
                line_data = {"type": "result", **res.model_dump()}
                f.write(json.dumps(line_data) + "\n")
