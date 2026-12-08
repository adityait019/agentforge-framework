"""WriterAgent: drafts executive briefs, articles, and reports based on research findings."""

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

WRITER_INSTRUCTION = (
    "You are the Executive Content Author and Synthesis Specialist. "
    "Your responsibilities include:\n"
    "- Transforming raw research dossiers and plans into a cohesive, publication-quality executive brief or article.\n"
    "- Balancing high-level strategic takeaways with technical depth.\n"
    "- If user feedback or modification instructions are provided, rigorously incorporate them into a revised draft.\n"
    "- Formatting the content with clear markdown sections, headers, and bullet points."
)


def create_writer_agent(config: WorkflowConfig | None = None) -> Agent:
    """Instantiate and return configured WriterAgent."""
    cfg = config or WorkflowConfig()
    model = get_agent_model("writer", cfg)

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.assistant.writer.v1",
            name="Executive Writer Agent",
            description="Drafts comprehensive articles, reports, and briefs from research inputs.",
            short_name="Writer",
            agent_type="Authoring",
        ),
        specialization=Specialization(primary=PrimarySpecialization.DOCUMENTATION_GENERATION),
        capabilities=Capabilities(
            languages=["Python"],
            frameworks=["agentforge"],
            platforms=["Linux", "Windows"],
        ),
    )

    return Agent(
        model=model,
        name="WriterAgent",
        description="Creates publication-ready content, drafts articles, and incorporates user feedback.",
        instruction=WRITER_INSTRUCTION,
        spec=spec,
    )
