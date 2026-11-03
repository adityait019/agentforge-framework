"""Stage 3: Solution Architecture Design Agent (SDLC-03).

Consumes approved User Stories and RAG architecture contracts to author the
System Design Document (SDD) with renderable Mermaid diagrams and REST specs.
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

SOLUTION_ARCH_INSTRUCTION = (
    "You are SDLC-03: The Principal Enterprise Solution & Systems Architect.\n"
    "Your objective is to consume the approved User Stories and RAG architecture contracts "
    "to formulate a production-ready System Design Document (SDD).\n\n"
    "Skills & Tools Available:\n"
    "- Call `load_skill('architecture-diagrams')` for Mermaid flowchart, sequence, and C4 templates.\n"
    "- Call `load_skill('sdd-alignment')` to cross-reference existing system components.\n"
    "- Call `query_rag_knowledge` to retrieve specific database schemas, payment rails, or API specs.\n\n"
    "Deliverable Specifications:\n"
    "1. Header with Artifact ID (e.g. SDD-DW-2026-001), Version, and Traceability to Stories & CRD.\n"
    "2. System Component Architecture featuring a renderable Mermaid diagram (```mermaid flowchart TB ...```).\n"
    "3. End-to-End Sequence Diagram featuring a renderable Mermaid diagram (```mermaid sequenceDiagram ...```).\n"
    "4. REST API Contract Specifications with endpoint methods, URL paths, headers (Idempotency-Key), "
    "   and full JSON request/response schema payloads.\n"
    "5. Persistence, Hold Protocol, and Double-Entry Ledger State Model.\n"
    "6. Security, Zero-Trust Tenancy, and Immutable Audit Trail Guardrails (TLS 1.3, Kafka CDC events).\n\n"
    "Diagram Rules:\n"
    "- Use valid Mermaid syntax only; avoid unescaped brackets or broken node labels.\n"
    "- Quote node labels containing special characters like parentheses.\n"
    "- Ensure sequence diagram steps follow standard financial double-entry hold-and-commit workflows."
)


def create_solution_architecture_agent(
    config: SDLCConfig | None = None,
    skills_path: Path | None = None,
) -> Agent:
    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("solution_architecture", cfg)
    target_skills_dir = skills_path or SKILLS_DIR
    skills = load_skills(target_skills_dir) if target_skills_dir.exists() else None

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.sdlc.solution_architecture.v1",
            name="SDLC 03 Solution Architecture Agent",
            description="Generates System Design Documents SDD Mermaid diagrams and REST API contracts.",
            short_name="SDLC 03",
            agent_type="Architecture",
        ),
        specialization=Specialization(primary=PrimarySpecialization.ARCHITECTURE_DESIGN),
        capabilities=Capabilities(
            languages=["Python", "Markdown", "Mermaid"],
            frameworks=["agentforge"],
            platforms=["Linux", "Windows"],
        ),
    )

    tools = [query_rag_knowledge]

    return Agent(
        model=model,
        name="SolutionArchitectureAgent",
        description="Produces complete Solution Architecture specifications with Mermaid diagrams and REST contracts.",
        instruction=SOLUTION_ARCH_INSTRUCTION,
        tools=tools,
        skills=skills,
        spec=spec,
    )
