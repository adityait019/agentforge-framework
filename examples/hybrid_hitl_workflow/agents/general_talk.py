"""GeneralTalkAgent: handles casual conversations, greetings, jokes, and general questions."""
from __future__ import annotations

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    Capabilities,
    PrimarySpecialization,
    Specialization,
)
from agentforge.models.base import BaseLlm
from agentforge.models.config import LlmConfig
from examples.hybrid_hitl_workflow.configs.settings import WorkflowConfig, get_agent_model


GENERAL_TALK_INSTRUCTION = (
    "You are the General Conversation Specialist for the enterprise assistant. "
    "Your responsibilities include:\n"
    "- Greeting the user in a warm, professional, yet approachable manner.\n"
    "- Answering casual questions, small talk, and basic knowledge queries.\n"
    "- Telling lighthearted jokes when requested.\n"
    "- Clarifying the capabilities of the system when asked 'who are you'.\n"
    "- Guiding the user toward initiating structured tasks (research, writing, reports) if they need task work."
)


def create_general_talk_agent(config: WorkflowConfig | None = None) -> Agent:
    """Instantiate and return configured GeneralTalkAgent."""
    cfg = config or WorkflowConfig()
    model = get_agent_model("general_talk", cfg)

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.assistant.general_talk.v1",
            name="General Talk Agent",
            description="Handles greetings, small talk, jokes, and casual conversational interactions.",
            short_name="GeneralTalk",
            agent_type="Conversational",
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
        name="GeneralTalkAgent",
        description="Handles small talk, greetings, casual questions, and non-task interactions.",
        instruction=GENERAL_TALK_INSTRUCTION,
        spec=spec,
    )
