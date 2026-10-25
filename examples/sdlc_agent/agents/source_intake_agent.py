"""Stage 1: Source Intake Agent (SDLC-01).

Consumes raw input (MoM, Jira notes, or autonomous prompt) and RAG baseline evidence,
producing a formal Change Request Document (CRD).
"""
from __future__ import annotations

from typing import Any

from selagent import Agent, AgentIdentity, AgentSpec, Capabilities, PrimarySpecialization, Specialization
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model
from examples.sdlc_agent.tools.rag_client import RAGClient

SOURCE_INTAKE_INSTRUCTION = (
    "You are SDLC-01: The Principal Source Intake & Requirements Ingestion Agent.\n"
    "Your objective is to consume meeting minutes, customer change requests, or system enhancement goals, "
    "ground them against baseline architecture evidence, and produce a formal Change Request Document (CRD).\n\n"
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


def create_source_intake_agent(config: SDLCConfig | None = None) -> Agent:
    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("source_intake", cfg)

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
            frameworks=["selagent"],
            platforms=["Linux", "Windows"],
        ),
    )

    return Agent(
        model=model,
        name="SourceIntakeAgent",
        description="Ingests MoM transcripts and synthesizes formal Change Request Documents grounded in RAG baselines.",
        instruction=SOURCE_INTAKE_INSTRUCTION,
        spec=spec,
    )
