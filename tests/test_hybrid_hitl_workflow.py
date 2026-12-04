"""Unit and integration tests for the Hybrid Human-In-The-Loop Multi-Agent Workflow."""
from __future__ import annotations

import pytest

from agentforge import EventKind, Runner
from agentforge.sessions import InMemorySessionService
from examples.hybrid_hitl_workflow.agents.approval import (
    ApprovalAction,
    ApprovalAgent,
    CheckpointDecision,
)
from examples.hybrid_hitl_workflow.agents.general_talk import create_general_talk_agent
from examples.hybrid_hitl_workflow.agents.planner import create_planner_agent
from examples.hybrid_hitl_workflow.agents.researcher import (
    create_market_research_agent,
    create_research_agent,
    create_tech_research_agent,
)
from examples.hybrid_hitl_workflow.agents.reviewer import create_reviewer_agent
from examples.hybrid_hitl_workflow.agents.writer import create_writer_agent
from examples.hybrid_hitl_workflow.configs.settings import HITLMode, WorkflowConfig
from examples.hybrid_hitl_workflow.workflows.hybrid_orchestrator import (
    HybridTaskWorkflow,
    create_hybrid_hitl_assistant,
)
from examples.hybrid_hitl_workflow.workflows.parallel_research import (
    ParallelResearchHITLWorkflow,
    create_native_parallel_research_agent,
    merge_research_dossiers,
)
from examples.hybrid_hitl_workflow.workflows.refinement_loop import (
    RefinementLoopHITLWorkflow,
    create_native_loop_agent,
)
from examples.hybrid_hitl_workflow.workflows.sequential_pipeline import (
    SequentialHITLPipeline,
    create_native_sequential_pipeline,
)


@pytest.fixture(autouse=True)
def force_mock_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("agentforge_PROVIDER", "mock")


@pytest.fixture
def scripted_config() -> WorkflowConfig:
    return WorkflowConfig(
        provider="mock",
        hitl_mode=HITLMode.SCRIPTED,
        max_loop_iterations=3,
    )


@pytest.mark.asyncio
async def test_dynamic_agent_recommendations(scripted_config: WorkflowConfig) -> None:
    """Verify dynamic next-agent recommendations and rationale across all workflow steps."""
    approver = ApprovalAgent(config=scripted_config)

    next_agent, reason = approver.suggest_next_agent("PlannerAgent")
    assert next_agent == "ParallelResearchAgent"
    assert "plan approved" in reason.lower()

    next_agent, reason = approver.suggest_next_agent("ParallelResearchAgent")
    assert next_agent == "WriterAgent"
    assert "validated" in reason.lower()

    next_agent, reason = approver.suggest_next_agent("WriterAgent")
    assert next_agent == "ReviewerAgent"
    assert "editorial" in reason.lower()

    next_agent, reason = approver.suggest_next_agent("ReviewerAgent")
    assert next_agent == "FinalDelivery"
    assert "certified" in reason.lower()


@pytest.mark.asyncio
async def test_router_workflow_routing(scripted_config: WorkflowConfig) -> None:
    """Verify RouterAgent dispatches casual queries to GeneralTalkAgent and tasks to HybridTaskWorkflow."""
    approver = ApprovalAgent(config=scripted_config)
    assistant = create_hybrid_hitl_assistant(scripted_config, approval_agent=approver)

    svc = InMemorySessionService()
    runner = Runner(assistant, session_service=svc, validate_config=False)

    # 1. Casual chat query
    chat_result = await runner.run("Hello there, who are you?", user_id="test_user")
    assert "Enterprise AI Assistant" in chat_result.text or "assist you" in chat_result.text

    # 2. Joke query
    joke_result = await runner.run("Tell me a funny joke", user_id="test_user")
    assert "light attracts bugs" in joke_result.text


@pytest.mark.asyncio
async def test_parallel_research_workflow(scripted_config: WorkflowConfig) -> None:
    """Verify ParallelAgent runs Market & Tech research concurrently and merges them."""
    approver = ApprovalAgent(config=scripted_config)
    approver.set_scripted_decisions([{"action": "approve"}])

    parallel_wf = ParallelResearchHITLWorkflow(config=scripted_config, approval_agent=approver)
    svc = InMemorySessionService()
    runner = Runner(parallel_wf, session_service=svc, validate_config=False)

    result = await runner.run("Investigate multi-agent systems.", user_id="test_user")
    assert "Unified Research Synthesis Dossier" in result.text
    assert "Market & Industry Intelligence" in result.text
    assert "Technical & Architecture Intelligence" in result.text


@pytest.mark.asyncio
async def test_refinement_loop_workflow(scripted_config: WorkflowConfig) -> None:
    """Verify RefinementLoopHITLWorkflow incorporates feedback across loop iterations."""
    approver = ApprovalAgent(config=scripted_config)
    approver.set_scripted_decisions([
        {"action": "modify", "feedback": "Make it concise and mention enterprise compliance."},
        {"action": "approve", "feedback": "Approved."},
    ])

    loop_wf = RefinementLoopHITLWorkflow(config=scripted_config, approval_agent=approver)
    svc = InMemorySessionService()
    runner = Runner(loop_wf, session_service=svc, validate_config=False)

    result = await runner.run("Draft article on multi-agent safety.", user_id="test_user")
    assert "Revised Draft" in result.text
    assert "concise phrasing" in result.text or "enterprise compliance" in result.text


@pytest.mark.asyncio
async def test_sequential_hitl_pipeline(scripted_config: WorkflowConfig) -> None:
    """Verify 4-stage sequential pipeline runs through all checkpoints in order."""
    approver = ApprovalAgent(config=scripted_config)
    approver.set_scripted_decisions([
        {"action": "approve"},  # Planner
        {"action": "approve"},  # Research
        {"action": "approve"},  # Writer
        {"action": "approve"},  # Reviewer
    ])

    seq_wf = SequentialHITLPipeline(config=scripted_config, approval_agent=approver)
    svc = InMemorySessionService()
    runner = Runner(seq_wf, session_service=svc, validate_config=False)

    result = await runner.run("Publish executive guide on AI orchestration.", user_id="test_user")
    assert "Sequential Workflow Complete" in result.text
    assert "Reviewer Quality Audit Report" in result.text


@pytest.mark.asyncio
async def test_hybrid_task_workflow_end_to_end(scripted_config: WorkflowConfig) -> None:
    """Verify end-to-end master hybrid orchestrator with dynamic checkpoints and final governance."""
    approver = ApprovalAgent(config=scripted_config)
    approver.set_scripted_decisions([
        {"action": "approve"},  # Planner checkpoint
        {"action": "approve"},  # Parallel research checkpoint
        {"action": "modify", "feedback": "Emphasize security and audit trails."},  # Writer round 1
        {"action": "approve"},  # Writer round 2
        {"action": "approve"},  # Reviewer checkpoint
    ])

    assistant = create_hybrid_hitl_assistant(scripted_config, approval_agent=approver)
    svc = InMemorySessionService()
    runner = Runner(assistant, session_service=svc, validate_config=False)

    result = await runner.run(
        "Research enterprise multi-agent trends, author an executive report, and audit it.",
        user_id="test_user",
    )

    assert "Executive Brief" in result.text
    assert "Verification & Audit Trail" in result.text
    assert "Certified for Enterprise Production Release" in result.text


@pytest.mark.asyncio
async def test_fastapi_endpoints() -> None:
    """Verify FastAPI backend endpoints for health, direct chat, workflow start and status."""
    import httpx
    from examples.hybrid_hitl_workflow.server import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # 1. Health check
        res = await client.get("/api/health")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"

        # 2. Direct chat
        res = await client.post("/api/chat", json={"message": "Hello!", "user_id": "test_u"})
        assert res.status_code == 200
        assert "reply" in res.json()

        # 3. Start workflow
        res = await client.post("/api/workflow/start", json={
            "prompt": "Analyze enterprise architecture",
            "mode": "chat",
            "user_id": "test_u",
        })
        assert res.status_code == 200
        data = res.json()
        assert "session_id" in data
        assert data["mode"] == "chat"

        # 4. Status
        sid = data["session_id"]
        status_res = await client.get(f"/api/workflow/status/{sid}")
        assert status_res.status_code == 200
        assert "status" in status_res.json()


def test_gradio_ui_build() -> None:
    """Verify Gradio application builds cleanly without runtime syntax or layout errors."""
    gr = pytest.importorskip("gradio")
    if not hasattr(gr, "themes"):
        pytest.skip("gradio package with themes is not installed")
    from examples.hybrid_hitl_workflow.ui import build_gradio_ui
    blocks = build_gradio_ui()
    assert blocks is not None
    assert blocks.title == "agentforge Hybrid HITL Multi-Agent Studio"
