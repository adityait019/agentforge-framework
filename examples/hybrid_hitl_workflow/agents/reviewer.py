"""ReviewerAgent: audits drafts for tone, clarity, fact consistency, and structure."""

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

REVIEWER_INSTRUCTION = (
    "You are the Senior Editorial and Technical Auditor. "
    "Your responsibilities include:\n"
    "- Reviewing drafts for technical accuracy, clarity, and tone consistency.\n"
    "- Checking alignment with prior research notes and stated goals.\n"
    "- Flagging ambiguities, grammatical issues, or unsupported assertions.\n"
    "- Formulating an audit verdict (e.g. APPROVED FOR RELEASE or NEEDS REVISION) with clear reasoning."
)


def create_reviewer_agent(config: WorkflowConfig | None = None) -> Agent:
    """Instantiate and return configured ReviewerAgent."""
    cfg = config or WorkflowConfig()
    model = get_agent_model("reviewer", cfg)

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.assistant.reviewer.v1",
            name="Editorial and Technical Auditor",
            description="Audits content for clarity, fact consistency, grammar, and completeness.",
            short_name="Reviewer",
            agent_type="Auditing",
        ),
        specialization=Specialization(primary=PrimarySpecialization.COMPLIANCE_AUDIT),
        capabilities=Capabilities(
            languages=["Python"],
            frameworks=["agentforge"],
            platforms=["Linux", "Windows"],
        ),
    )

    return Agent(
        model=model,
        name="ReviewerAgent",
        description="Performs quality, grammar, and consistency reviews, offering actionable improvements.",
        instruction=REVIEWER_INSTRUCTION,
        spec=spec,
    )
