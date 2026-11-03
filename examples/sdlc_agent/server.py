"""FastAPI Backend Server managing asynchronous SDLC multi-agent workflows."""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Ensure framework root is in sys.path
_repo_root = Path(__file__).resolve().parent.parent.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from agentforge.hitl import ApprovalBroker, ApprovalDecision
from examples.sdlc_agent.agents.hitl_approval_agent import (
    HITLApprovalAgent,
    HITLDecisionAction,
)
from examples.sdlc_agent.configs.settings import HITLMode, IntakeMode, SDLCConfig
from examples.sdlc_agent.tools.artifact_exporter import ArtifactExporter
from examples.sdlc_agent.tools.rag_client import RAGClient
from examples.sdlc_agent.workflows.orchestrator import SDLCOrchestrator
from examples.sdlc_agent.workflows.state import (
    OverallWorkflowStatus,
    SDLCWorkflowState,
    StageStatus,
)


class StartSDLCRequest(BaseModel):
    prompt: str = Field(..., description="Business initiative or feature requirements")
    intake_mode: str = Field("mom_upload", description="'mom_upload' or 'rag_discovery'")
    file_content: str | None = Field(None, description="Raw content of MoM / CRD document")
    user_id: str = Field("enterprise_user", description="Requesting user ID")


class HITLDecisionPayload(BaseModel):
    action: str = Field(..., description="'approve', 'approve_with_edits', 'request_regeneration', or 'reject'")
    feedback: str = Field("", description="Revision guidance or edit rationale")
    final_content: str = Field("", description="Edited deliverable content if action is 'approve_with_edits'")


class DirectChatRequest(BaseModel):
    message: str = Field(..., description="Question or conversational inquiry")
    user_id: str = Field("web_user", description="User ID")


@dataclass
class SessionHandle:
    """In-memory tracking of an active SDLC session."""
    session_id: str
    state: SDLCWorkflowState
    broker: ApprovalBroker
    orchestrator: SDLCOrchestrator
    task: asyncio.Task[Any] | None = None


class SDLCExecutionManager:
    """Manages active SDLC sessions, async background runners, and HITL brokers."""

    def __init__(self) -> None:
        self.sessions: dict[str, SessionHandle] = {}

    def create_session(
        self,
        prompt: str,
        intake_mode: str = "mom_upload",
        file_content: str | None = None,
        file_path: str | Path | None = None,
        user_id: str = "enterprise_user",
    ) -> SessionHandle:
        session_id = f"sdlc_{uuid.uuid4().hex[:8]}"
        broker = ApprovalBroker()

        cfg = SDLCConfig.from_env()
        cfg.hitl_mode = HITLMode.BROKER
        hitl_agent = HITLApprovalAgent(config=cfg, broker=broker)

        orchestrator = SDLCOrchestrator(
            config=cfg,
            hitl_agent=hitl_agent,
        )

        mode_enum = IntakeMode.RAG_DISCOVERY if intake_mode == "rag_discovery" else IntakeMode.MOM_UPLOAD
        state = orchestrator.prepare_state(
            prompt=prompt,
            file_path=file_path,
            file_content=file_content,
            intake_mode=mode_enum,
            session_id=session_id,
            user_id=user_id,
        )

        handle = SessionHandle(
            session_id=session_id,
            state=state,
            broker=broker,
            orchestrator=orchestrator,
        )
        self.sessions[session_id] = handle
        return handle

    def get_session(self, session_id: str) -> SessionHandle | None:
        return self.sessions.get(session_id)


execution_manager = SDLCExecutionManager()

app = FastAPI(
    title="SEL SDLC Autonomous Multi-Agent API",
    description="Enterprise REST endpoints for the Autonomous SDLC Multi-Agent Platform.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _run_sdlc_background(handle: SessionHandle) -> None:
    """Background task executing the sequential SDLC pipeline."""
    try:
        await handle.orchestrator.execute_sdlc(handle.state)
    except Exception as e:
        handle.state.status = OverallWorkflowStatus.ERROR
        handle.state.error_message = str(e)
        handle.state.log(f"Fatal error in background execution: {e}")


@app.get("/health")
async def health_check() -> dict[str, Any]:
    return {"status": "ok", "service": "SEL SDLC Multi-Agent Platform"}


@app.post("/api/sdlc/start")
async def start_sdlc(req: StartSDLCRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    handle = execution_manager.create_session(
        prompt=req.prompt,
        intake_mode=req.intake_mode,
        file_content=req.file_content,
        user_id=req.user_id,
    )
    task = asyncio.create_task(_run_sdlc_background(handle))
    handle.task = task
    return {
        "status": "started",
        "session_id": handle.session_id,
        "intake_mode": handle.state.intake_mode,
        "message": f"SDLC session {handle.session_id} launched in background.",
    }


@app.get("/api/sdlc/sessions/{session_id}")
async def get_session_state(session_id: str) -> dict[str, Any]:
    handle = execution_manager.get_session(session_id)
    if not handle:
        raise HTTPException(status_code=404, detail="Session not found")
    
    st = handle.state
    # Check pending HITL checkpoint in broker
    pending_request = None
    for req_id, (req, _fut) in handle.broker._pending.items():
        pending_request = {
            "request_id": req_id,
            "tool": req.tool,
            "description": req.description,
            "stage_name": req.arguments.get("stage_name"),
            "stage_title": req.arguments.get("stage_title"),
            "draft_content": req.arguments.get("draft_content"),
            "evaluation": req.arguments.get("evaluation"),
        }
        break

    return {
        "session_id": st.session_id,
        "status": st.status.value,
        "active_stage": st.active_stage,
        "intake_mode": st.intake_mode,
        "error_message": st.error_message,
        "stages": {
            "stage_1": {
                "name": "SDLC-01 Source Intake (CRD)",
                "status": st.stage_1_status.value,
                "score": st.crd_evaluation.score if st.crd_evaluation else None,
                "retries": st.crd_retries,
                "has_draft": bool(st.crd_draft),
                "is_approved": bool(st.crd_final),
            },
            "stage_2": {
                "name": "SDLC-02 User Stories & BDD",
                "status": st.stage_2_status.value,
                "score": st.stories_evaluation.score if st.stories_evaluation else None,
                "retries": st.stories_retries,
                "has_draft": bool(st.stories_draft),
                "is_approved": bool(st.stories_final),
            },
            "stage_3": {
                "name": "SDLC-03 Solution Architecture & SDD",
                "status": st.stage_3_status.value,
                "score": st.arch_evaluation.score if st.arch_evaluation else None,
                "retries": st.arch_retries,
                "has_draft": bool(st.arch_draft),
                "is_approved": bool(st.arch_final),
            },
        },
        "pending_hitl": pending_request,
        "has_export": bool(st.export_bundle),
        "logs": st.logs[-25:],
    }


@app.post("/api/sdlc/sessions/{session_id}/decision")
async def submit_hitl_decision(session_id: str, payload: HITLDecisionPayload) -> dict[str, Any]:
    handle = execution_manager.get_session(session_id)
    if not handle:
        raise HTTPException(status_code=404, detail="Session not found")

    if not handle.broker._pending:
        raise HTTPException(status_code=400, detail="No checkpoint pending human decision")

    # Find the active pending request
    req_id, (req, _fut) = next(iter(handle.broker._pending.items()))
    action_clean = payload.action.lower()

    is_approved = action_clean in ("approve", "approve_with_edits")
    handle.broker.resolve(
        approval_id=req_id,
        approved=is_approved,
        reason=payload.feedback,
        edited_arguments={
            "action": action_clean,
            "feedback": payload.feedback,
            "final_content": payload.final_content or req.arguments.get("draft_content", ""),
        },
    )
    return {
        "status": "decision_submitted",
        "action": action_clean,
        "session_id": session_id,
    }


@app.get("/api/sdlc/sessions/{session_id}/download/{filename}")
async def download_artifact(session_id: str, filename: str) -> FileResponse:
    handle = execution_manager.get_session(session_id)
    if not handle or not handle.state.export_bundle:
        raise HTTPException(status_code=404, detail="Artifacts not found or session not completed")

    bundle = handle.state.export_bundle
    target_file = bundle.output_dir / filename

    if not target_file.exists():
        raise HTTPException(status_code=404, detail=f"File {filename} not found in artifact vault")

    return FileResponse(
        path=target_file,
        filename=filename,
        media_type="application/octet-stream",
    )


@app.post("/api/sdlc/chat")
async def direct_chat(req: DirectChatRequest) -> dict[str, Any]:
    cfg = SDLCConfig.from_env()
    orch = SDLCOrchestrator(config=cfg)
    reply = await orch.chat(req.message)
    return {"reply": reply}
