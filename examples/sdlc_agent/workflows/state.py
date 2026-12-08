"""SDLC Workflow State and Execution Tracking Models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from examples.sdlc_agent.agents.hitl_approval_agent import CheckpointVerdict
from examples.sdlc_agent.evaluators.crd_evaluator import EvaluationResult
from examples.sdlc_agent.tools.artifact_exporter import ExportBundle
from examples.sdlc_agent.tools.mom_parser import ParsedMoM


class StageStatus(StrEnum):
    """Lifecycle status of an individual SDLC stage."""

    NOT_STARTED = "not_started"
    RUNNING = "running"
    EVALUATING = "evaluating"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REFINING = "refining"
    REJECTED = "rejected"
    ERROR = "error"


class OverallWorkflowStatus(StrEnum):
    """Top-level status of the SDLC session."""

    IDLE = "idle"
    RUNNING = "running"
    WAITING_HITL = "waiting_hitl"
    COMPLETED = "completed"
    STOPPED = "stopped"
    ERROR = "error"


@dataclass
class SDLCWorkflowState:
    """Complete state representation of an active SDLC generation session."""

    session_id: str
    user_id: str = "enterprise_user"
    intake_mode: str = "mom_upload"
    prompt: str = ""
    status: OverallWorkflowStatus = OverallWorkflowStatus.RUNNING
    active_stage: str = "initialization"
    error_message: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None

    # Ingested context
    parsed_mom: ParsedMoM | None = None
    direct_input: dict[str, Any] = field(default_factory=dict)
    application_context: dict[str, Any] = field(default_factory=dict)

    # Stage 1: Source Intake (SDLC-01)
    stage_1_status: StageStatus = StageStatus.NOT_STARTED
    crd_draft: str = ""
    crd_evaluation: EvaluationResult | None = None
    crd_verdict: CheckpointVerdict | None = None
    crd_final: str = ""
    crd_retries: int = 0

    # Stage 2: User Stories (SDLC-02)
    stage_2_status: StageStatus = StageStatus.NOT_STARTED
    stories_draft: str = ""
    stories_evaluation: EvaluationResult | None = None
    stories_verdict: CheckpointVerdict | None = None
    stories_final: str = ""
    stories_retries: int = 0

    # Stage 3: Solution Architecture (SDLC-03)
    stage_3_status: StageStatus = StageStatus.NOT_STARTED
    arch_draft: str = ""
    arch_evaluation: EvaluationResult | None = None
    arch_verdict: CheckpointVerdict | None = None
    arch_final: str = ""
    arch_retries: int = 0

    # Final outputs
    export_bundle: ExportBundle | None = None
    logs: list[str] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)

    def log(self, message: str) -> None:
        """Append a timestamped telemetry log message."""
        time_str = datetime.now(UTC).strftime("%H:%M:%S")
        entry = f"[{time_str}] {message}"
        self.logs.append(entry)

    def record_event(
        self,
        kind: str,
        author: str,
        title: str,
        details: str = "",
        badge: str = "EVENT",
        icon: str = "⚡",
    ) -> dict[str, Any]:
        """Record a structured execution event (agent call, tool call, skill call, etc.)."""
        time_str = datetime.now(UTC).strftime("%H:%M:%S")
        evt = {
            "id": f"evt_{len(self.events) + 1}",
            "timestamp": time_str,
            "kind": kind,
            "author": author,
            "title": title,
            "details": details,
            "badge": badge,
            "icon": icon,
        }
        self.events.append(evt)
        self.log(f"[{badge}] {author}: {title}")
        return evt

    def to_summary_dict(self) -> dict[str, Any]:
        """Convert state to serializable dictionary for UI/API consumption."""
        return {
            "session_id": self.session_id,
            "status": self.status.value,
            "active_stage": self.active_stage,
            "intake_mode": self.intake_mode,
            "stage_1_status": self.stage_1_status.value,
            "stage_2_status": self.stage_2_status.value,
            "stage_3_status": self.stage_3_status.value,
            "crd_score": self.crd_evaluation.score if self.crd_evaluation else None,
            "stories_score": self.stories_evaluation.score if self.stories_evaluation else None,
            "arch_score": self.arch_evaluation.score if self.arch_evaluation else None,
            "error_message": self.error_message,
            "logs": self.logs[-20:],
        }
