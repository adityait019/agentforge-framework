"""RouterAgent: Intent triage delegating between conversational advisory and the SDLC pipeline."""

from __future__ import annotations

from collections.abc import Sequence

from agentforge.agents.base import BaseAgent
from agentforge.agents.workflow import RouterAgent
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model


def create_sdlc_router(
    agents: Sequence[BaseAgent],
    config: SDLCConfig | None = None,
    default_agent: BaseAgent | None = None,
) -> RouterAgent:
    """Create a native agentforge RouterAgent for intelligent triage."""
    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("router", cfg)

    return RouterAgent(
        name="SDLCRouter",
        model=model,
        agents=agents,
        description="Inspects incoming requests and routes between conversational advisory and SDLC pipeline execution.",
        default_agent=default_agent,
    )


# Backwards compatibility alias
def create_router_agent(config: SDLCConfig | None = None) -> BaseAgent:
    """Fallback router agent definition."""
    from agentforge import (
        Agent,
        AgentIdentity,
        AgentSpec,
        Capabilities,
        PrimarySpecialization,
        Specialization,
    )

    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("router", cfg)

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.sdlc.router.v1",
            name="SDLC Router Agent",
            description="Inspects user requests and routes between conversational advisory and SDLC pipeline execution.",
            short_name="Router",
            agent_type="Routing",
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
        name="RouterAgent",
        description="Inspects incoming messages and classifies them into conversational chat or staged SDLC pipeline.",
        instruction=(
            "Inspect user requests and route them accurately:\n"
            "1. Route to 'general_talk': Greetings, small talk, high-level questions about SDLC or platform.\n"
            "2. Route to 'sdlc_pipeline': Any engineering task, meeting minutes, feature request, user story drafting, or architecture design.\n"
            "Respond with a JSON object: {'route': 'sdlc_pipeline' | 'general_talk', 'confidence': float, 'reason': string}"
        ),
        spec=spec,
    )
