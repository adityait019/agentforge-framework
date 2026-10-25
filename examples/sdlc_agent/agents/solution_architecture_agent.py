"""Stage 3: Solution Architecture Design Agent (SDLC-03).

Consumes approved User Stories and RAG architecture contracts to author the
System Design Document (SDD) with renderable Mermaid diagrams and REST specs.
"""
from __future__ import annotations

from typing import Any

from selagent import Agent, AgentIdentity, AgentSpec, Capabilities, PrimarySpecialization, Specialization
from examples.sdlc_agent.configs.settings import SDLCConfig, get_sdlc_agent_model

SOLUTION_ARCH_INSTRUCTION = (
    "You are SDLC-03: The Principal Enterprise Solution & Systems Architect.\n"
    "Your objective is to consume the approved User Stories and RAG architecture contracts "
    "to formulate a production-ready System Design Document (SDD).\n\n"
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


def create_solution_architecture_agent(config: SDLCConfig | None = None) -> Agent:
    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("solution_architecture", cfg)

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
            frameworks=["selagent"],
            platforms=["Linux", "Windows"],
        ),
    )

    return Agent(
        model=model,
        name="SolutionArchitectureAgent",
        description="Produces complete Solution Architecture specifications with Mermaid diagrams and REST contracts.",
        instruction=SOLUTION_ARCH_INSTRUCTION,
        spec=spec,
    )
