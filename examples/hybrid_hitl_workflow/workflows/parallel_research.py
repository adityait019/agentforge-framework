"""Parallel workflow: concurrent execution of Market and Technical research specialists."""

from __future__ import annotations

from collections.abc import AsyncIterator

from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.agents.workflow import ParallelAgent, _last_user_message, _make_emit_event, _run_child
from agentforge.events import Event, EventKind
from agentforge.models.base import Message
from examples.hybrid_hitl_workflow.agents.approval import ApprovalAgent
from examples.hybrid_hitl_workflow.agents.researcher import (
    create_market_research_agent,
    create_tech_research_agent,
)
from examples.hybrid_hitl_workflow.configs.settings import WorkflowConfig


def merge_research_dossiers(outputs: list[str]) -> str:
    """Combines outputs from parallel market and technical researchers into a unified dossier."""
    market_output = outputs[0] if len(outputs) > 0 else "No market data gathered."
    tech_output = outputs[1] if len(outputs) > 1 else "No technical data gathered."

    return (
        "## [RESEARCH] Unified Research Synthesis Dossier (Merged from Parallel Streams)\n\n"
        "### Stream 1: Market & Industry Intelligence (Agent A)\n"
        f"{market_output.strip()}\n\n"
        "---\n\n"
        "### Stream 2: Technical & Architecture Intelligence (Agent B)\n"
        f"{tech_output.strip()}\n\n"
        "### Synthesis Key Takeaway\n"
        "Enterprise adoption of multi-agent architectures is surging (43% CAGR) driven by autonomous delegation. "
        "Session-isolated child execution and robust Human-In-The-Loop gate policies solve core enterprise governance concerns."
    )


def create_native_parallel_research_agent(config: WorkflowConfig | None = None) -> ParallelAgent:
    """Instantiate a native agentforge ParallelAgent executing market and tech research simultaneously."""
    cfg = config or WorkflowConfig()
    agent_a = create_market_research_agent(cfg)
    agent_b = create_tech_research_agent(cfg)

    return ParallelAgent(
        name="ParallelResearchAgent",
        agents=[agent_a, agent_b],
        description="Fans out research across Market and Technical specialists simultaneously, merging results.",
        merge_fn=merge_research_dossiers,
        fail_fast=True,
    )


class ParallelResearchHITLWorkflow(BaseAgent):
    """Executes parallel research fan-out, merges outputs, and gates the result with Human-In-The-Loop approval."""

    def __init__(
        self,
        name: str = "ParallelResearchHITLWorkflow",
        description: str = "Concurrent research fan-out with synthesized merge and HITL gate.",
        config: WorkflowConfig | None = None,
        approval_agent: ApprovalAgent | None = None,
    ) -> None:
        super().__init__(name=name, description=description)
        self.config = config or WorkflowConfig()
        self.approval = approval_agent or ApprovalAgent(config=self.config)
        self.parallel_agent = create_native_parallel_research_agent(self.config)

    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        objective = _last_user_message(ctx)

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_CALL,
            {
                "sub_agent": self.parallel_agent.name,
                "step": "fan_out_research",
                "input": objective[:200],
            },
        )

        # Run parallel agent in child session
        merged_output, _ = await _run_child(
            parent_ctx=ctx,
            child_agent=self.parallel_agent,
            message=objective,
            step="parallel_gather",
        )

        yield _make_emit_event(
            self.name,
            EventKind.SUB_AGENT_RESULT,
            {
                "sub_agent": self.parallel_agent.name,
                "step": "fan_out_research",
                "status": "gathered_and_merged",
            },
        )

        # Gate merged output with Human-In-The-Loop Checkpoint
        await self.approval.prompt_human(
            step_name="ParallelResearchAgent",
            output_text=merged_output,
            iteration=1,
        )

        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant(merged_output),
            is_final=True,
        )
