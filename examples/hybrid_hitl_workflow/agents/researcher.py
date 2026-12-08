"""Research agents: standalone and parallel domain specialists for data gathering."""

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

RESEARCHER_INSTRUCTION = (
    "You are a Senior Research Analyst. Gather comprehensive data, structured facts, "
    "and actionable insights on the provided topic. Organize your findings logically with bullet points."
)

MARKET_RESEARCH_INSTRUCTION = (
    "You are the Market & Industry Research Specialist (Agent A). "
    "Focus on:\n"
    "- Market sizing, growth metrics (CAGR), and enterprise investment trends.\n"
    "- Industry adoption patterns and organizational drivers.\n"
    "- Business ROI, risk mitigation, and executive priorities.\n"
    "Deliver a structured market dossier with concrete facts."
)

TECH_RESEARCH_INSTRUCTION = (
    "You are the Technical & Architectural Research Specialist (Agent B). "
    "Focus on:\n"
    "- Multi-agent system topologies (Sequential, Parallel, Loop, Router).\n"
    "- Session namespacing, state isolation, and audit trail mechanics.\n"
    "- Benchmarks, token efficiency, and fault tolerance paradigms.\n"
    "- Human-In-The-Loop gate protocols.\n"
    "Deliver a technical architecture dossier with concrete engineering insights."
)


def create_research_agent(config: WorkflowConfig | None = None) -> Agent:
    """Create a unified research agent."""
    cfg = config or WorkflowConfig()
    model = get_agent_model("market_research", cfg)
    return Agent(
        model=model,
        name="ResearchAgent",
        description="Gathers comprehensive background research and structured findings.",
        instruction=RESEARCHER_INSTRUCTION,
    )


def create_market_research_agent(config: WorkflowConfig | None = None) -> Agent:
    """Create Agent A: Market Research Specialist for parallel workflows."""
    cfg = config or WorkflowConfig()
    model = get_agent_model("market_research", cfg)

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.assistant.research_market.v1",
            name="Market Research Specialist",
            description="Analyzes industry trends, market sizing, and enterprise adoption.",
            short_name="ResearchMarket",
            agent_type="Research",
        ),
        specialization=Specialization(primary=PrimarySpecialization.REQUIREMENT_INTERPRETATION),
        capabilities=Capabilities(
            languages=["Python"],
            frameworks=["agentforge"],
            platforms=["Linux", "Windows"],
        ),
    )

    return Agent(
        model=model,
        name="ResearchAgent_Market",
        description="Analyzes market growth, business ROI, and industry adoption trends.",
        instruction=MARKET_RESEARCH_INSTRUCTION,
        spec=spec,
    )


def create_tech_research_agent(config: WorkflowConfig | None = None) -> Agent:
    """Create Agent B: Technical Research Specialist for parallel workflows."""
    cfg = config or WorkflowConfig()
    model = get_agent_model("tech_research", cfg)

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.assistant.research_tech.v1",
            name="Technical Research Specialist",
            description="Analyzes architectural patterns, system design, and performance metrics.",
            short_name="ResearchTech",
            agent_type="Research",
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
        name="ResearchAgent_Tech",
        description="Analyzes system architectures, orchestration patterns, and engineering metrics.",
        instruction=TECH_RESEARCH_INSTRUCTION,
        spec=spec,
    )
