"""Artifact exporter for packaging and persisting SDLC deliverables."""
from __future__ import annotations

import json
import zipfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass
class ExportBundle:
    """Paths to generated SDLC artifacts."""
    session_id: str
    output_dir: Path
    crd_md_path: Path
    crd_json_path: Path
    stories_md_path: Path
    stories_json_path: Path
    arch_md_path: Path
    arch_json_path: Path
    manifest_path: Path
    zip_path: Path


class ArtifactExporter:
    """Exports and packages SDLC deliverables in Markdown, JSON, and ZIP formats."""

    def __init__(self, base_artifacts_dir: Path | str | None = None) -> None:
        if base_artifacts_dir:
            self.base_dir = Path(base_artifacts_dir)
        else:
            self.base_dir = Path(__file__).resolve().parent.parent / "artifacts"
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def export_session_artifacts(
        self,
        session_id: str,
        crd_content: str,
        stories_content: str,
        arch_content: str,
        metadata: dict[str, Any] | None = None,
        eval_scores: dict[str, Any] | None = None,
    ) -> ExportBundle:
        """Persist all deliverables for a given SDLC session and create a ZIP archive."""
        session_dir = self.base_dir / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        meta = metadata or {}
        scores = eval_scores or {}
        timestamp = datetime.now(UTC).isoformat()

        # 1. CRD Artifacts
        crd_md_path = session_dir / f"CRD_{session_id}.md"
        crd_md_path.write_text(crd_content, encoding="utf-8")

        crd_json_path = session_dir / "crd_metadata.json"
        crd_meta = {
            "artifact_type": "Change Request Document (CRD)",
            "session_id": session_id,
            "created_at": timestamp,
            "evaluation": scores.get("crd", {}),
            "metadata": meta.get("crd", {}),
        }
        crd_json_path.write_text(json.dumps(crd_meta, indent=2), encoding="utf-8")

        # 2. User Stories Artifacts
        stories_md_path = session_dir / f"USER_STORIES_{session_id}.md"
        stories_md_path.write_text(stories_content, encoding="utf-8")

        stories_json_path = session_dir / "user_stories.json"
        stories_meta = {
            "artifact_type": "User Stories & Acceptance Criteria",
            "session_id": session_id,
            "created_at": timestamp,
            "evaluation": scores.get("user_stories", {}),
            "metadata": meta.get("user_stories", {}),
        }
        stories_json_path.write_text(json.dumps(stories_meta, indent=2), encoding="utf-8")

        # 3. Architecture Artifacts
        arch_md_path = session_dir / f"SOLUTION_ARCHITECTURE_{session_id}.md"
        arch_md_path.write_text(arch_content, encoding="utf-8")

        arch_json_path = session_dir / "architecture_spec.json"
        arch_meta = {
            "artifact_type": "Solution Architecture & System Design Document",
            "session_id": session_id,
            "created_at": timestamp,
            "evaluation": scores.get("architecture", {}),
            "metadata": meta.get("architecture", {}),
        }
        arch_json_path.write_text(json.dumps(arch_meta, indent=2), encoding="utf-8")

        # 4. Comprehensive Manifest & README
        manifest_path = session_dir / "manifest.json"
        manifest_data = {
            "platform": "SEL SDLC Multi-Agent Platform",
            "session_id": session_id,
            "generated_at": timestamp,
            "evaluation_summary": scores,
            "artifacts": {
                "crd": {"markdown": crd_md_path.name, "metadata": crd_json_path.name},
                "user_stories": {"markdown": stories_md_path.name, "metadata": stories_json_path.name},
                "solution_architecture": {"markdown": arch_md_path.name, "metadata": arch_json_path.name},
            },
        }
        manifest_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

        readme_path = session_dir / "README.md"
        readme_content = (
            f"# SDLC Deliverable Package: Session {session_id}\n\n"
            f"Generated on {timestamp} by the **SEL SDLC Multi-Agent Platform**.\n\n"
            "## Package Contents\n"
            f"1. **[{crd_md_path.name}](./{crd_md_path.name})**: Change Request Document (SDLC-01)\n"
            f"2. **[{stories_md_path.name}](./{stories_md_path.name})**: INVEST User Stories & BDD Criteria (SDLC-02)\n"
            f"3. **[{arch_md_path.name}](./{arch_md_path.name})**: Solution Architecture & Mermaid Diagrams (SDLC-03)\n"
            f"4. **[manifest.json](./manifest.json)**: Audit trail and evaluation scores\n\n"
            "## Quality Gate Summary\n"
            f"- **CRD Gate**: Score {scores.get('crd', {}).get('score', 'N/A')}/100\n"
            f"- **Story Gate**: Score {scores.get('user_stories', {}).get('score', 'N/A')}/100\n"
            f"- **Architecture Gate**: Score {scores.get('architecture', {}).get('score', 'N/A')}/100\n"
        )
        readme_path.write_text(readme_content, encoding="utf-8")

        # 5. Pack into ZIP
        zip_path = session_dir / f"SDLC_DELIVERABLES_{session_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for file_path in [
                crd_md_path,
                crd_json_path,
                stories_md_path,
                stories_json_path,
                arch_md_path,
                arch_json_path,
                manifest_path,
                readme_path,
            ]:
                zf.write(file_path, arcname=file_path.name)

        return ExportBundle(
            session_id=session_id,
            output_dir=session_dir,
            crd_md_path=crd_md_path,
            crd_json_path=crd_json_path,
            stories_md_path=stories_md_path,
            stories_json_path=stories_json_path,
            arch_md_path=arch_md_path,
            arch_json_path=arch_json_path,
            manifest_path=manifest_path,
            zip_path=zip_path,
        )
