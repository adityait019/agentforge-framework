"""PlannerAgent: analyzes objectives, breaks down tasks, and formulates execution plans."""
from __future__ import annotations

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    Capabilities,
    PrimarySpecialization,
    Specialization,
)
from examples.hybrid_hitl_workflow.configs.settings import WorkflowConfig, get_agent_model


PLANNER_INSTRUCTION = (
    "You are the Strategic Planner Agent for the enterprise workflow colony. "
    "Your responsibilities include:\n"
    "- Analyzing user objectives and decomposing them into distinct, structured milestones.\n"
    "- Identifying opportunities for parallel execution (e.g., concurrent market & technical research).\n"
    "- Outlining clear criteria for each step and required Human-In-The-Loop approval gates.\n"
    "- Outputting a structured plan in clean markdown with goals, phases, and expected outputs."
)


def create_planner_agent(config: WorkflowConfig | None = None) -> Agent:
    """Instantiate and return configured PlannerAgent."""
    cfg = config or WorkflowConfig()
    model = get_agent_model("planner", cfg)

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.assistant.planner.v1",
            name="Strategic Planner Agent",
            description="Decomposes high-level objectives into actionable multi-agent plans.",
            short_name="Planner",
            agent_type="Planning",
        ),
        specialization=Specialization(primary=PrimarySpecialization.ARCHITECTURE_DESIGN),
        capabilities=Capabilities(
            languages=["Python"],
            frameworks=["agentforge"],
            platforms=["Linux", "Windows"],
        ),
    )

    return Agent(
        model=model,
        name="PlannerAgent",
        description="Analyzes objectives, creates execution plans, and breaks tasks into sequential and parallel steps.",
        instruction=PLANNER_INSTRUCTION,
        spec=spec,
    )
