"""Stage 3 Companion: Security & Compliance Architect Agent (SDLC-04).

Executes in parallel with SDLC-03 to audit ledger safety, idempotency guarantees,
PII encryption, zero-trust tenancy, and regulatory compliance.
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

SECURITY_COMPLIANCE_INSTRUCTION = (
    "You are SDLC-04: The Principal Security, Risk & Financial Compliance Architect.\n"
    "Your objective is to review the proposed deliverables and design the security, "
    "auditability, and zero-trust governance guardrails for the system.\n\n"
    "Skills & Tools Available:\n"
    "- Call `load_skill('security-guardrails')` for ledger policies, double-entry rules, and compliance standards.\n"
    "- Call `query_rag_knowledge` to retrieve security contracts, encryption standards, or AML policies.\n\n"
    "Deliverable Specifications:\n"
    "1. Security Architecture & Threat Surface Matrix (STRIDE analysis).\n"
    "2. Zero-Trust Access & Tenancy Isolation (OAuth 2.0 / MTLS / JWT scoping).\n"
    "3. Financial Ledger Double-Entry Hold-and-Release Protocol & Idempotency Key validation.\n"
    "4. Regulatory Compliance Checklist (PCI-DSS Level 1, SOX, AML velocity limits, GDPR PII encryption).\n"
    "5. Immutable Audit Trail & CDC Event Specification (Kafka event schema with redacted PII).\n\n"
    "Produce clean, structured markdown ready to be merged into the unified System Design Document."
)


def create_security_compliance_agent(
    config: SDLCConfig | None = None,
    skills_path: Path | None = None,
) -> Agent:
    cfg = config or SDLCConfig()
    model = get_sdlc_agent_model("solution_architecture", cfg)
    target_skills_dir = skills_path or SKILLS_DIR
    skills = load_skills(target_skills_dir) if target_skills_dir.exists() else None

    spec = AgentSpec(
        identity=AgentIdentity(
            agent_id="enterprise.sdlc.security_compliance.v1",
            name="SDLC 04 Security and Compliance Agent",
            description="Designs security, financial ledger integrity, and regulatory compliance architectures.",
            short_name="SDLC 04",
            agent_type="Security",
        ),
        specialization=Specialization(primary=PrimarySpecialization.ARCHITECTURE_DESIGN),
        capabilities=Capabilities(
            languages=["Python", "Markdown"],
            frameworks=["agentforge"],
            platforms=["Linux", "Windows"],
        ),
    )

    tools = [query_rag_knowledge]

    return Agent(
        model=model,
        name="SecurityComplianceAgent",
        description="Produces comprehensive security, regulatory compliance, and financial ledger audit specifications.",
        instruction=SECURITY_COMPLIANCE_INSTRUCTION,
        tools=tools,
        skills=skills,
        spec=spec,
    )
