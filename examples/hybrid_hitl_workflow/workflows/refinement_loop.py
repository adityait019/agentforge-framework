"""Loop workflow: iterative content refinement with Human-In-The-Loop feedback loops."""

from __future__ import annotations

from collections.abc import AsyncIterator

from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.agents.workflow import LoopAgent, _last_user_message, _make_emit_event
from agentforge.events import Event, EventKind
from agentforge.models.base import Message
from examples.hybrid_hitl_workflow.agents.approval import ApprovalAgent
from examples.hybrid_hitl_workflow.agents.writer import create_writer_agent
from examples.hybrid_hitl_workflow.configs.settings import WorkflowConfig


class RefinementLoopHITLWorkflow(BaseAgent):
    """Orchestrates an iterative feedback loop on WriterAgent until approved by human operator."""

    def __init__(
        self,
        name: str = "RefinementLoopHITLWorkflow",
        description: str = "Iterative authoring and refinement loop guided by continuous human feedback.",
        config: WorkflowConfig | None = None,
        approval_agent: ApprovalAgent | None = None,
    ) -> None:
        super().__init__(name=name, description=description)
        self.config = config or WorkflowConfig()
        self.approval = approval_agent or ApprovalAgent(config=self.config)
        self.writer = create_writer_agent(self.config)

    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        initial_input = _last_user_message(ctx)

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_CALL,
            {
                "sub_agent": self.writer.name,
                "step": "initial_draft",
                "input": initial_input[:200],
            },
        )

        # Run with HITL loop handler
        approved_draft, decision = await self.approval.run_with_hitl_loop(
            agent=self.writer,
            initial_input=initial_input,
            ctx=ctx,
            step_label="WriterAgent",
        )

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_RESULT,
            {
                "sub_agent": self.writer.name,
                "step": "draft_refinement_complete",
                "status": "approved",
                "next_agent": decision.suggested_next_agent,
            },
        )

        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(approved_draft),
            is_final=True,
        )


def create_native_loop_agent(config: WorkflowConfig | None = None) -> LoopAgent:
    """Instantiate a native agentforge LoopAgent that iterates until stop condition fires."""
    cfg = config or WorkflowConfig()
    writer = create_writer_agent(cfg)

    def stop_when_approved(output: str, iteration: int) -> bool:
        # Loop terminates when output contains approved indicator or reaches max iterations
        return "APPROVED" in output or "FINAL" in output or iteration >= 2

    return LoopAgent(
        name="NativeWriterLoopAgent",
        agent=writer,
        description="Iterates authoring loop until condition is satisfied.",
        stop_condition=stop_when_approved,
        max_iterations=cfg.max_loop_iterations,
    )
