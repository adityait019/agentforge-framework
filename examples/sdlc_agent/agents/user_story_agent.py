"""Stage 2: User Story & Requirements Engineering Agent (SDLC-02).

Consumes approved CRD and RAG domain policies to author INVEST-compliant user stories
and Given-When-Then BDD acceptance criteria.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    Capabilities,
    PrimarySpecialization,
    Specialization,
    load_skills,
)
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model
from examples.sdlc_agent.tools.rag_tasks import query_rag_knowledge

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"

USER_STORY_INSTRUCTION = (
    "You are SDLC-02: The Lead Agile Requirements & BDD Engineering Specialist.\n"
    "Your objective is to decompose the approved Change Request Document (CRD) and RAG domain evidence "
    "into structured Epics, INVEST-compliant User Stories, and rigorous Given-When-Then BDD acceptance criteria.\n\n"
    "Skills & Tools Available:\n"
    "- Call `load_skill('user-story-writing')` for INVEST criteria checklists and Gherkin BDD templates.\n"
    "- Call `query_rag_knowledge` to retrieve specific domain rules, tier velocity limits, or error conditions.\n\n"
    "Formatting Specifications:\n"
    "1. Artifact Header with Artifact ID (e.g. REQ-DW-2026-001), Version, and Traceability to CRD.\n"
    "2. Group stories under logical Epics (e.g. Epic 1: Initiation, Epic 2: Real-Time Fraud & AML).\n"
    "3. Format each story with standard persona phrasing:\n"
    "   **As a** [role/persona]\n"
    "   **I want to** [action/capability]\n"
    "   **So that** [business benefit]\n"
    "4. For every story, provide comprehensive BDD Acceptance Criteria in Gherkin syntax:\n"
    "   - Happy path scenario\n"
    "   - Boundary / edge case scenario (e.g. daily limit exceeded)\n"
    "   - Error / exception scenario (e.g. high fraud risk score, ledger timeout)\n\n"
    "Rules:\n"
    "- Maintain strict traceability back to CRD requirements and referenced Jira tickets.\n"
    "- Incorporate domain policies (e.g. tier limits, velocity checks, hold statuses).\n"
    "- Deliver clean, formatted markdown ready for Jira / Azure DevOps import."
)


def create_user_story_agent(
    config: SDLCConfig | None = None,
    skills_path: Path | None = None,
) -> Agent:
    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("user_story", cfg)
    target_skills_dir = skills_path or SKILLS_DIR
    skills = load_skills(target_skills_dir) if target_skills_dir.exists() else None

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.sdlc.user_story.v1",
            name="SDLC 02 User Story and BDD Agent",
            description="Decomposes approved CRDs into INVEST user stories with Given-When-Then BDD criteria.",
            short_name="SDLC 02",
            agent_type="Requirements",
        ),
        specialization=Specialization(primary=PrimarySpecialization.USER_STORY_GENERATION),
        capabilities=Capabilities(
            languages=["Python", "Markdown", "Gherkin"],
            frameworks=["agentforge"],
            platforms=["Linux", "Windows"],
        ),
    )

    tools = [query_rag_knowledge]

    return Agent(
        model=model,
        name="UserStoryAgent",
        description="Generates INVEST-compliant user stories and BDD test scenarios from approved CRDs.",
        instruction=USER_STORY_INSTRUCTION,
        tools=tools,
        skills=skills,
        spec=spec,
    )
