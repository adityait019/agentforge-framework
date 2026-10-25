"""RouterAgent: Triages incoming requests between casual advisory and the SDLC pipeline."""
from __future__ import annotations

import json
import re
from typing import Any

from selagent import Agent, AgentIdentity, AgentSpec, Capabilities, PrimarySpecialization, Specialization
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model

ROUTER_INSTRUCTION = (
    "You are the Enterprise Triage & Orchestration Router for the SDLC Multi-Agent Colony.\n"
    "Your objective is to inspect user requests and route them accurately:\n"
    "1. Route to 'general_talk': Greetings, small talk, high-level theoretical questions about SDLC or the platform.\n"
    "2. Route to 'sdlc_pipeline': Any engineering task, meeting minutes, feature request, change request, user story drafting, or architecture design.\n\n"
    "Respond with a JSON object containing keys: 'route' ('sdlc_pipeline' or 'general_talk'), 'confidence' (float), and 'reason' (string)."
)


def create_router_agent(config: SDLCConfig | None = None) -> Agent:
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
            frameworks=["selagent"],
            platforms=["Linux", "Windows"],
        ),
    )

    return Agent(
        model=model,
        name="RouterAgent",
        description="Inspects incoming messages and classifies them into conversational chat or staged SDLC pipeline.",
        instruction=ROUTER_INSTRUCTION,
        spec=spec,
    )
