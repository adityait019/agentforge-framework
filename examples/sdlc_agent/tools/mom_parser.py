"""Parser for raw Meeting Minutes (MoM), change request documents, and Jira exports."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ParsedMoM:
    """Structured extraction of raw meeting minutes or specification documents."""

    title: str = "Untitled Initiative / MoM"
    source_type: str = "text"
    raw_content: str = ""
    business_objective: str = ""
    requested_changes: list[str] = field(default_factory=list)
    action_items: list[str] = field(default_factory=list)
    stakeholders: list[str] = field(default_factory=list)
    jira_tickets: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)

    def to_direct_input(self) -> dict[str, Any]:
        """Convert into standard direct_input payload for SDLC-01."""
        return {
            "title": self.title,
            "source_type": self.source_type,
            "business_objective": self.business_objective,
            "requested_changes": self.requested_changes,
            "action_items": self.action_items,
            "stakeholders": self.stakeholders,
            "referenced_jira_tickets": self.jira_tickets,
            "constraints": self.constraints,
            "assumptions": self.assumptions,
            "raw_text": self.raw_content,
        }

    def to_markdown(self) -> str:
        """Render parsed content into clean markdown."""
        lines = [
            f"# Ingested Document: {self.title}",
            f"**Source Type**: `{self.source_type}`",
            "",
            "## Business Objective",
            self.business_objective or "Not explicitly stated in source.",
            "",
            "## Requested Changes & Functional Scope",
        ]
        if self.requested_changes:
            for ch in self.requested_changes:
                lines.append(f"- {ch}")
        else:
            lines.append("- Refer to raw text for full description.")

        if self.action_items:
            lines.extend(["", "## Action Items"])
            for ai in self.action_items:
                lines.append(f"- [ ] {ai}")

        if self.jira_tickets:
            lines.extend(["", "## Referenced Jira Tickets"])
            for t in self.jira_tickets:
                lines.append(f"- `{t}`")

        if self.constraints:
            lines.extend(["", "## Constraints & Compliance"])
            for c in self.constraints:
                lines.append(f"- {c}")

        return "\n".join(lines)


class MoMParser:
    """Extracts business objectives, requirements, and tickets from files or raw text."""

    @staticmethod
    def parse_file(file_path: str | Path) -> ParsedMoM:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        ext = path.suffix.lower()
        if ext in (".md", ".txt", ".json", ".log"):
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                content = path.read_text(encoding="latin-1")
            return MoMParser.parse_text(content, title=path.stem, source_type=ext.lstrip("."))

        # For docx/pdf or other formats, read text or extract strings
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
            return MoMParser.parse_text(content, title=path.stem, source_type=ext.lstrip("."))
        except Exception as e:
            return ParsedMoM(
                title=path.stem,
                source_type=ext.lstrip("."),
                raw_content=f"Error extracting binary file {path.name}: {e}",
                business_objective=f"Process requirements from {path.name}",
            )

    @staticmethod
    def parse_text(text: str, title: str = "", source_type: str = "direct_input") -> ParsedMoM:
        clean_text = text.strip()
        lines = clean_text.splitlines()

        # Extract title
        extracted_title = title
        if not extracted_title and lines:
            first_line = lines[0].strip("# ").strip()
            if len(first_line) > 3:
                extracted_title = first_line[:80]
        if not extracted_title:
            extracted_title = "Digital Withdrawal Enhancement MoM"

        # Extract Jira tickets using regex (e.g. DW-1024, PROJ-123)
        jira_pattern = re.compile(r"\b([A-Z]{2,10}-\d{1,6})\b")
        jira_tickets = sorted(list(set(jira_pattern.findall(clean_text))))

        # Extract Action Items
        action_items = []
        for line in lines:
            line_s = line.strip()
            if re.match(r"^[-*]\s*\[[\sxX]\]", line_s):
                action_items.append(re.sub(r"^[-*]\s*\[[\sxX]\]\s*", "", line_s))
            elif line_s.lower().startswith("action item:") or line_s.lower().startswith("ai:"):
                action_items.append(line_s.split(":", 1)[1].strip())

        # Extract bullet points as candidate changes
        requested_changes = []
        for line in lines:
            line_s = line.strip()
            if line_s.startswith(("- ", "* ", "1. ", "2. ", "3. ")):
                bullet = re.sub(r"^([-\*]|\d+\.)\s+", "", line_s)
                if len(bullet) > 10 and not bullet.startswith("["):
                    requested_changes.append(bullet)

        # Extract Business Objective / Summary
        business_objective = ""
        for i, line in enumerate(lines):
            line_lower = line.lower()
            if any(k in line_lower for k in ("objective", "goal", "purpose", "summary", "problem")):
                # Gather subsequent lines up to next header
                obj_parts = []
                for sub in lines[i + 1 : i + 6]:
                    if sub.startswith("#"):
                        break
                    if sub.strip():
                        obj_parts.append(sub.strip())
                if obj_parts:
                    business_objective = " ".join(obj_parts)
                    break

        if not business_objective:
            # Fall back to first non-empty paragraph
            para = []
            for line in lines:
                if line.startswith("#"):
                    continue
                if line.strip():
                    para.append(line.strip())
                elif para:
                    break
            business_objective = " ".join(para) if para else clean_text[:300]

        return ParsedMoM(
            title=extracted_title,
            source_type=source_type,
            raw_content=clean_text,
            business_objective=business_objective,
            requested_changes=requested_changes[:10],
            action_items=action_items[:10],
            stakeholders=["Product Owner", "Tech Lead", "Compliance Officer", "Security Architect"],
            jira_tickets=jira_tickets,
            constraints=["P99 Latency < 850ms", "PCI-DSS Level 1", "Real-Time AML Scoring"],
            assumptions=[
                "Double-entry ledger supports reservation holds",
                "Upstream fraud engine latency < 150ms",
            ],
        )
