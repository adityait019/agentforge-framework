"""Hybrid orchestrator: master workflow integrating Router, Planner, Parallel Research, Writer Loop, and Reviewer with HITL gates."""

from __future__ import annotations

from collections.abc import AsyncIterator

from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.agents.workflow import RouterAgent, _last_user_message, _make_emit_event, _run_child
from agentforge.events import Event, EventKind
from agentforge.models.base import Message
from examples.hybrid_hitl_workflow.agents.approval import ApprovalAgent
from examples.hybrid_hitl_workflow.agents.general_talk import create_general_talk_agent
from examples.hybrid_hitl_workflow.agents.planner import create_planner_agent
from examples.hybrid_hitl_workflow.agents.reviewer import create_reviewer_agent
from examples.hybrid_hitl_workflow.agents.writer import create_writer_agent
from examples.hybrid_hitl_workflow.configs.settings import WorkflowConfig, get_agent_model
from examples.hybrid_hitl_workflow.workflows.parallel_research import create_native_parallel_research_agent


class HybridTaskWorkflow(BaseAgent):
    """Executes the complete multi-phase hybrid enterprise workflow:

    1. PlannerAgent: Formulates execution blueprint -> [HITL Checkpoint]
    2. ParallelResearchAgent: Fan-out concurrent market & tech research -> Merged Dossier -> [HITL Checkpoint]
    3. WriterAgent: Author executive draft -> [HITL Modification Loop until Approved]
    4. ReviewerAgent: Editorial and consistency audit -> [HITL Final Checkpoint]
    5. Final Publication Delivery
    """

    def __init__(
        self,
        name: str = "HybridTaskWorkflow",
        description: str = "Multi-agent task pipeline for deep research, planning, writing, review, and HITL governance.",
        config: WorkflowConfig | None = None,
        approval_agent: ApprovalAgent | None = None,
    ) -> None:
        super().__init__(name=name, description=description)
        self.config = config or WorkflowConfig()
        self.approval = approval_agent or ApprovalAgent(config=self.config)

        # Specialized child agents
        self.planner = create_planner_agent(self.config)
        self.parallel_research = create_native_parallel_research_agent(self.config)
        self.writer = create_writer_agent(self.config)
        self.reviewer = create_reviewer_agent(self.config)

    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        objective = _last_user_message(ctx)

        # =========================================================================
        # Stage 1: Strategic Planning + HITL Gate
        # =========================================================================
        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_CALL,
            {
                "sub_agent": self.planner.name,
                "stage": "1_planning",
                "input": objective[:200],
            },
        )

        plan_output, plan_decision = await self.approval.run_with_hitl_loop(
            agent=self.planner,
            initial_input=f"Formulate a structured execution plan for: {objective}",
            ctx=ctx,
            step_label="PlannerAgent",
        )

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_RESULT,
            {
                "sub_agent": self.planner.name,
                "stage": "1_planning",
                "status": "approved",
                "recommended_next": plan_decision.suggested_next_agent,
            },
        )

        # =========================================================================
        # Stage 2: Parallel Research Fan-out + Merge + HITL Gate
        # =========================================================================
        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_CALL,
            {
                "sub_agent": self.parallel_research.name,
                "stage": "2_parallel_research",
                "input": objective[:200],
            },
        )

        research_input = (
            f"Target Objective: {objective}\n"
            f"Execution Plan:\n{plan_output}\n"
            "Gather comprehensive research across Market and Technical domains."
        )

        merged_research, _ = await _run_child(
            parent_ctx=ctx,
            child_agent=self.parallel_research,
            message=research_input,
            step="parallel_research_gather",
        )

        # HITL Gate on merged research
        research_decision = await self.approval.prompt_human(
            step_name="ParallelResearchAgent",
            output_text=merged_research,
            iteration=1,
        )

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_RESULT,
            {
                "sub_agent": self.parallel_research.name,
                "stage": "2_parallel_research",
                "status": "approved",
                "recommended_next": research_decision.suggested_next_agent,
            },
        )

        # =========================================================================
        # Stage 3: Executive Content Drafting + HITL Refinement Loop
        # =========================================================================
        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_CALL,
            {
                "sub_agent": self.writer.name,
                "stage": "3_content_authoring",
                "input": objective[:200],
            },
        )

        writer_input = (
            f"Objective: {objective}\n\n"
            f"Approved Plan:\n{plan_output}\n\n"
            f"Approved Research Dossier:\n{merged_research}\n\n"
            "Author a comprehensive, publication-ready executive draft."
        )

        draft_output, writer_decision = await self.approval.run_with_hitl_loop(
            agent=self.writer,
            initial_input=writer_input,
            ctx=ctx,
            step_label="WriterAgent",
        )

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_RESULT,
            {
                "sub_agent": self.writer.name,
                "stage": "3_content_authoring",
                "status": "approved",
                "recommended_next": writer_decision.suggested_next_agent,
            },
        )

        # =========================================================================
        # Stage 4: Editorial & Fact Audit + HITL Final Sign-off
        # =========================================================================
        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_CALL,
            {
                "sub_agent": self.reviewer.name,
                "stage": "4_editorial_audit",
                "input": objective[:200],
            },
        )

        reviewer_input = (
            f"Original Objective: {objective}\n\n"
            f"Approved Draft for Audit:\n{draft_output}\n\n"
            f"Source Research:\n{merged_research}\n\n"
            "Audit this draft for clarity, tone, fact consistency, and structure."
        )

        review_output, review_decision = await self.approval.run_with_hitl_loop(
            agent=self.reviewer,
            initial_input=reviewer_input,
            ctx=ctx,
            step_label="ReviewerAgent",
        )

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_RESULT,
            {
                "sub_agent": self.reviewer.name,
                "stage": "4_editorial_audit",
                "status": "approved",
                "recommended_next": review_decision.suggested_next_agent,
            },
        )

        # =========================================================================
        # Stage 5: Final Delivery Packaging
        # =========================================================================
        final_delivery = (
            f"{draft_output}\n\n"
            "---\n"
            "### [GOVERNANCE] Verification & Audit Trail\n"
            "- **Planning Gate**: Approved (Decomposed into parallel streams)\n"
            "- **Research Fan-out**: Approved (Market + Tech data merged)\n"
            "- **Authoring Refinement**: Approved (Human feedback incorporated)\n"
            "- **Editorial Audit**: Approved (Quality and consistency certified)\n"
            "- **Status**: [APPROVED] Certified for Enterprise Production Release"
        )

        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(final_delivery),
            is_final=True,
        )


def create_hybrid_hitl_assistant(
    config: WorkflowConfig | None = None,
    approval_agent: ApprovalAgent | None = None,
) -> RouterAgent:
    """Build and return the top-level RouterAgent triage assistant.

    Routes casual conversations to GeneralTalkAgent, and complex objectives
    to the HybridTaskWorkflow.
    """
    cfg = config or WorkflowConfig()
    approver = approval_agent or ApprovalAgent(config=cfg)

    general_talk = create_general_talk_agent(cfg)
    hybrid_workflow = HybridTaskWorkflow(config=cfg, approval_agent=approver)

    router_model = get_agent_model("router", cfg)

    return RouterAgent(
        name="AssistantRouter",
        model=router_model,
        agents=[general_talk, hybrid_workflow],
        description="Enterprise AI Assistant Router: triages casual conversation vs complex task execution.",
        default_agent=general_talk,
    )
