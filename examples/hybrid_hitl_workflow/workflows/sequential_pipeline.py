"""Sequential workflow: Planner -> Research -> Writer -> Reviewer with HITL checkpoints."""

from __future__ import annotations

from collections.abc import AsyncIterator

from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.agents.workflow import SequentialAgent, _last_user_message, _make_emit_event
from agentforge.events import Event, EventKind
from agentforge.models.base import Message
from examples.hybrid_hitl_workflow.agents.approval import ApprovalAgent
from examples.hybrid_hitl_workflow.agents.planner import create_planner_agent
from examples.hybrid_hitl_workflow.agents.researcher import create_research_agent
from examples.hybrid_hitl_workflow.agents.reviewer import create_reviewer_agent
from examples.hybrid_hitl_workflow.agents.writer import create_writer_agent
from examples.hybrid_hitl_workflow.configs.settings import WorkflowConfig


class SequentialHITLPipeline(BaseAgent):
    """Orchestrates a 4-stage sequential pipeline with Human-In-The-Loop gates at every transition:

    PlannerAgent -> [HITL Gate] -> ResearchAgent -> [HITL Gate] -> WriterAgent -> [HITL Gate] -> ReviewerAgent -> [HITL Gate]
    """

    def __init__(
        self,
        name: str = "SequentialHITLPipeline",
        description: str = "Sequential 4-stage execution with HITL approval gates between all stages.",
        config: WorkflowConfig | None = None,
        approval_agent: ApprovalAgent | None = None,
    ) -> None:
        super().__init__(name=name, description=description)
        self.config = config or WorkflowConfig()
        self.approval = approval_agent or ApprovalAgent(config=self.config)
        self.planner = create_planner_agent(self.config)
        self.researcher = create_research_agent(self.config)
        self.writer = create_writer_agent(self.config)
        self.reviewer = create_reviewer_agent(self.config)

    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        objective = _last_user_message(ctx)
        stages = [
            ("PlannerAgent", self.planner),
            ("ResearchAgent", self.researcher),
            ("WriterAgent", self.writer),
            ("ReviewerAgent", self.reviewer),
        ]

        current_input = objective
        accumulated_context: list[str] = []

        for step_idx, (agent_name, agent) in enumerate(stages):
            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_CALL,
                {
                    "sub_agent": agent_name,
                    "step": step_idx,
                    "input": current_input[:200],
                },
            )

            # Run agent through HITL approval and modification loop
            approved_output, decision = await self.approval.run_with_hitl_loop(
                agent=agent,
                initial_input=current_input,
                ctx=ctx,
                step_label=agent_name,
            )

            accumulated_context.append(f"### Output from {agent_name}:\n{approved_output}")

            yield _make_emit_event(
                self.name,
                EventKind.SUB_AGENT_RESULT,
                {
                    "sub_agent": agent_name,
                    "step": step_idx,
                    "status": "approved",
                    "recommended_next": decision.suggested_next_agent,
                },
            )

            # Prepare input for the next stage in the sequence
            if agent_name == "PlannerAgent":
                current_input = f"Plan to execute:\n{approved_output}\n\nOriginal Objective:\n{objective}"
            elif agent_name == "ResearchAgent":
                current_input = f"Research Dossier:\n{approved_output}\n\nObjective:\n{objective}"
            elif agent_name == "WriterAgent":
                current_input = f"Draft to review:\n{approved_output}\n\nContext:\n{objective}"

        final_summary = (
            "# Sequential Workflow Complete\n\n"
            f"{accumulated_context[-1]}\n\n"
            "---\n"
            "All 4 sequential phases passed Human-In-The-Loop approvals."
        )

        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(final_summary),
            is_final=True,
        )


def create_native_sequential_pipeline(config: WorkflowConfig | None = None) -> SequentialAgent:
    """Creates a native agentforge SequentialAgent without custom loops for baseline comparison."""
    cfg = config or WorkflowConfig()
    return SequentialAgent(
        name="NativeSequentialPipeline",
        agents=[
            create_planner_agent(cfg),
            create_research_agent(cfg),
            create_writer_agent(cfg),
            create_reviewer_agent(cfg),
        ],
        description="Linear pipeline executing Planner, Researcher, Writer, and Reviewer in order.",
    )
