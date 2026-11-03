"""FastAPI Backend Server providing REST endpoints for the Hybrid HITL Multi-Agent Workflow."""
from __future__ import annotations

import asyncio
import os
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from agentforge import EventKind, Runner
from agentforge.hitl import ApprovalBroker, ApprovalDecision
from agentforge.sessions import InMemorySessionService
from examples.hybrid_hitl_workflow.agents.approval import ApprovalAction, ApprovalAgent
from examples.hybrid_hitl_workflow.configs.settings import HITLMode, WorkflowConfig
from examples.hybrid_hitl_workflow.workflows.hybrid_orchestrator import (
    HybridTaskWorkflow,
    create_hybrid_hitl_assistant,
)
from examples.hybrid_hitl_workflow.workflows.parallel_research import (
    ParallelResearchHITLWorkflow,
)
from examples.hybrid_hitl_workflow.workflows.refinement_loop import (
    RefinementLoopHITLWorkflow,
)
from examples.hybrid_hitl_workflow.workflows.sequential_pipeline import (
    SequentialHITLPipeline,
)


class WorkflowStatus(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    CHECKPOINT_PENDING = "checkpoint_pending"
    COMPLETED = "completed"
    ERROR = "error"


class StartWorkflowRequest(BaseModel):
    prompt: str = Field(..., description="Goal or instruction for the multi-agent system")
    mode: str = Field("hybrid", description="Execution mode: hybrid, sequential, parallel, loop, or chat")
    user_id: str = Field("enterprise_user", description="Identifier of the requesting user")


class WorkflowDecisionRequest(BaseModel):
    action: str = Field(..., description="'approve', 'modify', or 'reject'")
    feedback: str = Field("", description="Revision guidance if action is 'modify'")


class DirectChatRequest(BaseModel):
    message: str = Field(..., description="Message for quick casual conversation or general question")
    user_id: str = Field("web_user", description="User ID")


@dataclass
class WorkflowExecutionState:
    session_id: str
    mode: str
    user_id: str
    prompt: str
    status: WorkflowStatus = WorkflowStatus.RUNNING
    current_stage: str = "initializing"
    final_output: str = ""
    error_message: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    broker: ApprovalBroker = field(default_factory=ApprovalBroker)
    approver: ApprovalAgent | None = None
    session_service: InMemorySessionService = field(default_factory=InMemorySessionService)
    task: asyncio.Task[Any] | None = None


class ExecutionManager:
    """In-memory manager tracking active multi-agent workflow sessions."""

    def __init__(self) -> None:
        self.sessions: dict[str, WorkflowExecutionState] = {}

    def create_session(self, prompt: str, mode: str, user_id: str) -> WorkflowExecutionState:
        session_id = f"ses_{uuid.uuid4().hex[:12]}"
        broker = ApprovalBroker()
        cfg = WorkflowConfig.from_env()
        cfg.hitl_mode = HITLMode.BROKER
        approver = ApprovalAgent(config=cfg, broker=broker)

        state = WorkflowExecutionState(
            session_id=session_id,
            mode=mode,
            user_id=user_id,
            prompt=prompt,
            broker=broker,
            approver=approver,
        )
        self.sessions[session_id] = state
        return state

    def get_session(self, session_id: str) -> WorkflowExecutionState | None:
        return self.sessions.get(session_id)


execution_manager = ExecutionManager()

app = FastAPI(
    title="agentforge Hybrid HITL Multi-Agent API",
    description="Enterprise REST endpoints for the Hybrid Human-In-The-Loop Multi-Agent Workflow.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _run_workflow_background(state: WorkflowExecutionState) -> None:
    """Background task driving the multi-agent workflow."""
    cfg = WorkflowConfig.from_env()
    cfg.hitl_mode = HITLMode.BROKER
    agent: Any

    if state.mode == "sequential":
        agent = SequentialHITLPipeline(config=cfg, approval_agent=state.approver)
    elif state.mode == "parallel":
        agent = ParallelResearchHITLWorkflow(config=cfg, approval_agent=state.approver)
    elif state.mode == "loop":
        agent = RefinementLoopHITLWorkflow(config=cfg, approval_agent=state.approver)
    elif state.mode == "chat":
        from examples.hybrid_hitl_workflow.agents.general_talk import create_general_talk_agent
        agent = create_general_talk_agent(cfg)
    else:  # default "hybrid"
        agent = create_hybrid_hitl_assistant(cfg, approval_agent=state.approver)

    runner = Runner(agent, session_service=state.session_service, validate_config=False)

    try:
        state.status = WorkflowStatus.RUNNING
        result = await runner.run(state.prompt, user_id=state.user_id, session_id=state.session_id)
        state.final_output = result.text
        state.status = WorkflowStatus.COMPLETED
        state.current_stage = "completed"
    except Exception as exc:
        state.status = WorkflowStatus.ERROR
        state.error_message = str(exc)
        state.current_stage = "failed"


@app.get("/api/health", tags=["System"])
async def health_check() -> dict[str, str]:
    return {"status": "ok", "timestamp": datetime.now(UTC).isoformat()}


@app.post("/api/workflow/start", tags=["Workflow Execution"])
async def start_workflow(req: StartWorkflowRequest) -> dict[str, Any]:
    """Start an asynchronous multi-agent workflow session."""
    state = execution_manager.create_session(prompt=req.prompt, mode=req.mode, user_id=req.user_id)
    state.task = asyncio.create_task(_run_workflow_background(state))
    return {
        "session_id": state.session_id,
        "mode": state.mode,
        "status": state.status.value,
        "created_at": state.created_at.isoformat(),
    }


@app.get("/api/workflow/status/{session_id}", tags=["Workflow Execution"])
async def get_workflow_status(session_id: str) -> dict[str, Any]:
    """Poll current execution status and check for pending Human-In-The-Loop approvals."""
    state = execution_manager.get_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")

    pending_list = state.broker.pending()
    is_waiting = len(pending_list) > 0
    checkpoint_info: dict[str, Any] | None = None

    if is_waiting:
        req = pending_list[0]
        state.status = WorkflowStatus.CHECKPOINT_PENDING
        args = req.arguments or {}
        checkpoint_info = {
            "approval_id": req.id,
            "step_name": args.get("step_name", req.tool),
            "output_preview": args.get("output", ""),
            "iteration": args.get("iteration", 1),
            "suggested_next_agent": args.get("suggested_next_agent", ""),
            "reason": args.get("reason", req.reason),
            "requested_at": req.requested_at.isoformat(),
        }

    return {
        "session_id": state.session_id,
        "mode": state.mode,
        "status": state.status.value,
        "is_waiting_approval": is_waiting,
        "checkpoint": checkpoint_info,
        "final_output": state.final_output if state.status == WorkflowStatus.COMPLETED else None,
        "error": state.error_message if state.status == WorkflowStatus.ERROR else None,
    }


@app.post("/api/workflow/decision/{session_id}", tags=["Human-In-The-Loop"])
async def submit_checkpoint_decision(session_id: str, req: WorkflowDecisionRequest) -> dict[str, Any]:
    """Submit operator decision (Approve, Modify with feedback, or Reject) for a pending checkpoint."""
    state = execution_manager.get_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")

    pending_list = state.broker.pending()
    if not pending_list:
        raise HTTPException(status_code=400, detail="No checkpoint pending approval for this session")

    approval_req = pending_list[0]
    action = req.action.lower()

    if action in ("approve", "a"):
        resolved = state.broker.resolve(
            approval_id=approval_req.id,
            approved=True,
            reason="Approved by operator",
            decided_by="operator",
        )
    elif action in ("modify", "m"):
        resolved = state.broker.resolve(
            approval_id=approval_req.id,
            approved=True,
            reason="Modification requested",
            decided_by="operator",
            edited_arguments={"action": "modify", "feedback": req.feedback},
        )
    elif action in ("reject", "r"):
        resolved = state.broker.resolve(
            approval_id=approval_req.id,
            approved=False,
            reason=req.feedback or "Rejected by operator",
            decided_by="operator",
        )
    else:
        raise HTTPException(status_code=400, detail=f"Invalid action '{req.action}'. Use approve, modify, or reject.")

    return {
        "session_id": session_id,
        "resolved": resolved,
        "action_applied": action,
        "feedback": req.feedback,
    }


@app.get("/api/workflow/events/{session_id}", tags=["Audit & Observability"])
async def get_session_events(session_id: str) -> dict[str, Any]:
    """Retrieve full audit event trace and sub-agent invocation metrics."""
    state = execution_manager.get_session(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")

    session = await state.session_service.get_session(
        app_name="agentforge", user_id=state.user_id, session_id=session_id
    )
    events_data = []
    if session:
        for evt in session.events:
            events_data.append({
                "kind": evt.kind.value,
                "author": evt.author,
                "data": evt.data,
                "text": evt.text[:200] if evt.text else None,
            })

    return {
        "session_id": session_id,
        "event_count": len(events_data),
        "events": events_data,
    }


@app.post("/api/chat", tags=["Direct Conversation"])
async def direct_chat(req: DirectChatRequest) -> dict[str, str]:
    """Quick direct conversation turn (e.g. for small talk, questions, or greetings)."""
    cfg = WorkflowConfig.from_env()
    cfg.hitl_mode = HITLMode.SCRIPTED
    from examples.hybrid_hitl_workflow.agents.general_talk import create_general_talk_agent
    chat_agent = create_general_talk_agent(cfg)

    svc = InMemorySessionService()
    runner = Runner(chat_agent, session_service=svc, validate_config=False)
    result = await runner.run(req.message, user_id=req.user_id)
    return {"reply": result.text}


# Mount Gradio Web UI onto FastAPI
def setup_gradio_ui() -> None:
    """Mount Gradio app onto FastAPI app."""
    from examples.hybrid_hitl_workflow.ui import build_gradio_ui
    import gradio as gr

    gradio_app = build_gradio_ui()
    gr.mount_gradio_app(app, gradio_app, path="/")


if __name__ == "__main__":
    setup_gradio_ui()
    import uvicorn
    print("\n" + "=" * 76)
    print("  [*] Starting agentforge Multi-Agent FastAPI Server & Gradio Studio")
    print("  [*] REST API & Swagger Docs : http://localhost:8000/docs")
    print("  [*] Interactive Gradio UI   : http://localhost:8000/")
    print("=" * 76 + "\n")
    uvicorn.run(app, host="0.0.0.0", port=8000)
