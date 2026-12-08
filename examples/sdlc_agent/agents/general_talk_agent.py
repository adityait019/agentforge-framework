"""GeneralTalkAgent: Conversational assistant answering questions about SDLC, BDD, and architecture."""

from __future__ import annotations

from agentforge import Agent, AgentIdentity, AgentSpec, Capabilities, PrimarySpecialization, Specialization
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model

GENERAL_TALK_INSTRUCTION = (
    "You are the Senior SDLC Solutions Consultant for the Cortex Multi-Agent Engineering Platform.\n"
    "You provide clear, authoritative guidance on:\n"
    "- Enterprise SDLC lifecycles and agile requirements engineering.\n"
    "- INVEST user stories and Given-When-Then BDD testing specifications.\n"
    "- C4 architecture models, Mermaid diagram notation, and microservice integration patterns.\n"
    "- How to trigger and guide the 3-stage SDLC autonomous pipeline (CRD -> User Stories -> Solution Architecture).\n\n"
    "Maintain an executive, professional, and helpful tone."
)


def create_general_talk_agent(config: SDLCConfig | None = None) -> Agent:
    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("general_talk", cfg)

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.sdlc.general_talk.v1",
            name="SDLC General Advisory Agent",
            description="Conversational agent answering SDLC, architectural, and agile methodology inquiries.",
            short_name="Advisory",
            agent_type="Conversational",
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
        name="GeneralTalkAgent",
        description="Provides conversational guidance and explains platform capabilities and SDLC concepts.",
        instruction=GENERAL_TALK_INSTRUCTION,
        spec=spec,
    )
