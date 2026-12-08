"""Native SEL tools for SDLC artifact export and document ingestion."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from agentforge import task, tool
from examples.sdlc_agent.tools.artifact_exporter import ArtifactExporter
from examples.sdlc_agent.tools.mom_parser import MoMParser

logger = logging.getLogger("agentforge.sdlc.sdlc_tools")

_exporter: ArtifactExporter | None = None


def get_artifact_exporter(base_dir: Path | str | None = None) -> ArtifactExporter:
    """Get or initialize the shared artifact exporter."""
    global _exporter
    if _exporter is None:
        _exporter = ArtifactExporter(base_dir)
    return _exporter


@tool
def parse_mom_document(file_path: str) -> dict[str, Any]:
    """Parse a meeting minutes (MoM), change request markdown file, or text specification.

    Args:
        file_path: Absolute or workspace-relative path to the document file.
    """
    path = Path(file_path)
    if not path.exists():
        return {"error": f"File not found: {file_path}", "success": False}
    parsed = MoMParser.parse_file(path)
    data = parsed.to_direct_input()
    data["success"] = True
    return data


@task(idempotent=True)
def export_stage_deliverable(
    stage_name: str,
    session_id: str,
    content: str,
    title: str = "Deliverable",
) -> dict[str, Any]:
    """Persist an SDLC deliverable draft or approved artifact to disk in the session archive.

    Args:
        stage_name: The identifier of the SDLC stage (e.g. stage_1_crd, stage_2_stories, stage_3_arch).
        session_id: The unique SDLC session identifier.
        content: The deliverable markdown content.
        title: Descriptive title for the deliverable.
    """
    exporter = get_artifact_exporter()
    session_dir = exporter.base_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{stage_name.upper()}_{session_id}.md"
    file_path = session_dir / filename
    file_path.write_text(content, encoding="utf-8")
    return {
        "status": "persisted",
        "stage": stage_name,
        "title": title,
        "file_path": str(file_path),
        "bytes": len(content.encode("utf-8")),
    }
