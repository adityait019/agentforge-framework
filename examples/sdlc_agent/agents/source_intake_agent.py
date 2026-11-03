"""Stage 1: Source Intake Agent (SDLC-01).

Consumes raw input (MoM, Jira notes, or autonomous prompt) and RAG baseline evidence,
producing a formal Change Request Document (CRD).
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
from examples.sdlc_agent.tools.rag_tasks import get_rag_envelope, query_rag_knowledge
from examples.sdlc_agent.tools.sdlc_tools import parse_mom_document

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"

SOURCE_INTAKE_INSTRUCTION = (
    "You are SDLC-01: The Principal Source Intake & Requirements Ingestion Agent.\n"
    "Your objective is to consume meeting minutes, customer change requests, or system enhancement goals, "
    "ground them against baseline architecture evidence, and produce a formal Change Request Document (CRD).\n\n"
    "Skills & Tools Available:\n"
    "- Call `load_skill('crd-parsing')` to inspect formatting rules and template guidance.\n"
    "- Call `load_skill('impact-analysis')` to assess affected components and dependencies.\n"
    "- Call `query_rag_knowledge` or `get_rag_envelope` to retrieve verified system baselines.\n"
    "- Call `parse_mom_document` if a file path is provided.\n\n"
    "CRD Structure Requirements:\n"
    "1. Document Title, CRD ID (e.g. CRD-DW-2026-001), Version, and Target Application.\n"
    "2. Executive Summary & Business Problem Statement.\n"
    "3. In-Scope Functional Capabilities & Explicit Out-of-Scope Demarcations.\n"
    "4. Impacted Stakeholders & Actors (Customer, AML Officer, Core Ledger, etc.).\n"
    "5. Referenced Jira Tickets & Work Items (e.g. DW-1024, DW-1025) with baseline citations.\n"
    "6. Non-Functional Constraints (P99 Latency, Security, PCI-DSS) and Explicit Assumptions.\n\n"
    "Rules:\n"
    "- Never invent unverified Jira tickets or arbitrary compliance policies.\n"
    "- Strictly cite RAG baseline evidence (e.g. [DW-KB-001], [DW-KB-002]).\n"
    "- Produce clean, structured markdown with no conversational filler."
)


def create_source_intake_agent(
    config: SDLCConfig | None = None,
    skills_path: Path | None = None,
) -> Agent:
    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("source_intake", cfg)
    target_skills_dir = skills_path or SKILLS_DIR
    skills = load_skills(target_skills_dir) if target_skills_dir.exists() else None

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.sdlc.source_intake.v1",
            name="SDLC 01 Source Intake Agent",
            description="Parses business inputs and generates structured Change Request Documents CRD.",
            short_name="SDLC 01",
            agent_type="Requirements",
        ),
        specialization=Specialization(primary=PrimarySpecialization.REQUIREMENT_INTERPRETATION),
        capabilities=Capabilities(
            languages=["Python", "Markdown"],
            frameworks=["agentforge"],
            platforms=["Linux", "Windows"],
        ),
    )

    tools = [query_rag_knowledge, get_rag_envelope, parse_mom_document]

    return Agent(
        model=model,
        name="SourceIntakeAgent",
        description="Ingests MoM transcripts and synthesizes formal Change Request Documents grounded in RAG baselines.",
        instruction=SOURCE_INTAKE_INSTRUCTION,
        tools=tools,
        skills=skills,
        spec=spec,
    )
