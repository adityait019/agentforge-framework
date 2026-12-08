"""Configuration and model provider resolution for the Enterprise SDLC Multi-Agent Platform."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse, Message, Usage
from agentforge.models.config import LlmConfig

load_dotenv(override=True)


class HITLMode(StrEnum):
    """Execution mode for Human-In-The-Loop checkpoints."""

    CONSOLE = "console"  # Prompts the operator directly in terminal
    SCRIPTED = "scripted"  # Uses deterministic pre-programmed responses (ideal for testing/CI)
    BROKER = "broker"  # Uses async ApprovalBroker for external approval UI integration
    AUTO_APPROVE = "auto"  # Automatically approves checkpoints


class IntakeMode(StrEnum):
    """Supported intake modes for SDLC initiation."""

    MOM_UPLOAD = "mom_upload"  # Mode A: User uploads MoM / spec document
    RAG_DISCOVERY = "rag_discovery"  # Mode B: Autonomous knowledge base exploration


@dataclass
class SDLCConfig:
    """Configuration options for SDLC multi-agent workflows."""

    rag_base_url: str = "http://127.0.0.1:8080"
    rag_application_name: str = "digital_withdrawal"
    use_mock_rag: bool = True  # Defaults to True when live server is offline
    provider: str = "framework"
    model_name: str = "gpt-4o-mini"
    hitl_mode: HITLMode = HITLMode.BROKER
    crd_threshold: int = 85
    story_threshold: int = 90
    arch_threshold: int = 90
    max_eval_retries: int = 3
    temperature: float = 0.2
    artifacts_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent / "artifacts")
    scripted_decisions: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> SDLCConfig:
        rag_base_url = os.getenv("RAG_BASE_URL", "http://127.0.0.1:8080")
        rag_app = os.getenv("RAG_APPLICATION_NAME", "digital_withdrawal")
        use_mock = os.getenv("USE_MOCK_RAG", "true").lower() in ("1", "true", "yes")
        provider = os.getenv("agentforge_PROVIDER", "framework").lower()
        model_name = os.getenv("agentforge_MODEL") or os.getenv("DEPLOYMENT_NAME") or "gpt-4o-mini"
        mode_str = os.getenv("agentforge_HITL_MODE", "broker").lower()
        try:
            hitl_mode = HITLMode(mode_str)
        except ValueError:
            hitl_mode = HITLMode.BROKER

        return cls(
            rag_base_url=rag_base_url,
            rag_application_name=rag_app,
            use_mock_rag=use_mock,
            provider=provider,
            model_name=model_name,
            hitl_mode=hitl_mode,
        )


class SmartSDLCAgentMockLlm(BaseLlm):
    """Context-aware Mock LLM generating enterprise-grade SDLC deliverables offline.

    Ensures that the entire platform runs seamlessly offline without external API keys,
    producing publication-ready CRD, INVEST user stories with Given-When-Then BDD,
    and Solution Architecture documents with renderable Mermaid diagrams.
    """

    def __init__(self, agent_role: str, canned_responses: list[str] | None = None) -> None:
        self.agent_role = agent_role
        self.canned_responses = canned_responses or []
        self._call_count = 0

    async def generate(self, request: LlmRequest) -> LlmResponse:
        self._call_count += 1
        if self.canned_responses:
            idx = min(self._call_count - 1, len(self.canned_responses) - 1)
            content = self.canned_responses[idx]
            return LlmResponse(
                message=Message.assistant(content),
                usage=Usage(prompt_tokens=80, completion_tokens=350, total_tokens=430),
            )

        last_user = ""
        for msg in reversed(request.messages):
            if msg.role == "user" and msg.content:
                last_user = msg.content
                break

        content = self._generate_by_role(last_user)
        return LlmResponse(
            message=Message.assistant(content),
            usage=Usage(prompt_tokens=120, completion_tokens=450, total_tokens=570),
        )

    def _generate_by_role(self, prompt: str) -> str:
        prompt_lower = prompt.lower()

        # 1. Router Agent
        if self.agent_role == "router":
            casual_words = ["hi", "hello", "hey", "who are you", "what can you do", "help", "explain sdlc"]
            sdlc_triggers = [
                "crd",
                "user story",
                "architecture",
                "sdd",
                "withdrawal",
                "mom",
                "meeting",
                "pipeline",
                "design",
                "requirement",
                "jira",
            ]

            # Check target intent
            if any(w in prompt_lower for w in sdlc_triggers) or "direct_input" in prompt_lower:
                return (
                    "{\n"
                    '  "route": "sdlc_pipeline",\n'
                    '  "confidence": 0.98,\n'
                    '  "reason": "Request contains concrete SDLC objectives / input documentation suitable for staged multi-agent generation."\n'
                    "}"
                )
            if any(w in prompt_lower for w in casual_words):
                return (
                    "{\n"
                    '  "route": "general_talk",\n'
                    '  "confidence": 0.95,\n'
                    '  "reason": "User is engaging in conversational Q&A or seeking system capabilities overview."\n'
                    "}"
                )
            return (
                "{\n"
                '  "route": "sdlc_pipeline",\n'
                '  "confidence": 0.88,\n'
                '  "reason": "Defaulting to SDLC pipeline for enterprise task execution."\n'
                "}"
            )

        # 2. General Talk Agent
        if self.agent_role == "general_talk":
            return (
                "### Cortex SDLC Engineering Advisory\n\n"
                "Welcome to the **Enterprise SDLC Multi-Agent Platform**. I am your conversational engineering assistant.\n\n"
                "**Platform Capabilities:**\n"
                "- **Stage 1 (SDLC-01)**: Ingests meeting minutes, MoMs, or Jira tickets and compiles a verified **Change Request Document (CRD)**.\n"
                "- **Stage 2 (SDLC-02)**: Decomposes requirements into **INVEST-compliant User Stories** with executable **Given-When-Then BDD Acceptance Criteria**.\n"
                "- **Stage 3 (SDLC-03)**: Synthesizes a comprehensive **Solution Architecture & System Design Document (SDD)** complete with Mermaid diagrams, REST contracts, and security boundaries.\n"
                "- **Evaluator Gates**: Automated quality rubrics benchmark each deliverable before human sign-off.\n"
                "- **HITL Governance**: Interactive approvals, in-line markdown editing, and targeted regenerations.\n\n"
                "To initiate an SDLC delivery pipeline, you can either **upload a Meeting Minutes (MoM) document** or enter a direct requirement like *'Design instant micro-withdrawals with automated fraud checks'*."
            )

        # 3. SDLC-01: Source Intake Agent (CRD)
        if self.agent_role == "source_intake":
            is_revision = "feedback" in prompt_lower or "revision" in prompt_lower
            version = "v1.1 (Revised)" if is_revision else "v1.0"
            return (
                f"# Change Request Document (CRD): Digital Withdrawal Modernization\n\n"
                f"**Document ID**: `CRD-DW-2026-001`  \n"
                f"**Version**: `{version}`  \n"
                f"**Target System**: `Cortex Digital Withdrawal (release-baseline-2026-09-26)`  \n"
                f"**Status**: `Draft for Quality Gate Review`  \n\n"
                "## 1. Executive Summary & Business Objective\n"
                "The Digital Withdrawal platform requires modernization to support **instant multi-currency micro-withdrawals** "
                "with automated real-time fraud mitigation and strict double-entry ledger balance verification. "
                "This change addresses customer friction in delayed disbursement while mitigating AML exposure.\n\n"
                "## 2. Problem Statement & Scope Boundaries\n"
                "### In-Scope Functional Scope\n"
                "- Real-time validation of user available balances and active balance holds `[DW-KB-002]`.\n"
                "- Instant disbursement for low-value micro-transactions (under $2,500 USD equivalent) with sub-second processing.\n"
                "- Integration with Cortex Fraud Engine for automated risk scoring prior to ledger commitment `[DW-KB-003]`.\n"
                "- Comprehensive event publication to Kafka (`withdrawal.initiated`, `withdrawal.reserved`, `withdrawal.completed`).\n\n"
                "### Out-of-Scope\n"
                "- Manual teller over-the-counter cash disbursements.\n"
                "- Direct fiat-to-cryptocurrency conversions (deferred to Phase 3).\n\n"
                "## 3. Impacted Stakeholders & Actors\n"
                "- **Retail Banking Customer**: Initiates mobile / web instant withdrawal requests.\n"
                "- **AML & Compliance Officer**: Receives automated escalations on suspicious velocity patterns.\n"
                "- **Core Ledger Service**: Authoritative custodian of ledger accounts and balance reservation.\n\n"
                "## 4. Referenced Work Items & System Grounding\n"
                "- **Referenced Jira Tickets**: `DW-1024` (Instant Micro-Withdrawal Engine), `DW-1025` (Risk Score API Integration).\n"
                "- **RAG Citations**: `[DW-KB-001]` System Context, `[DW-KB-002]` Withdrawal Velocity Policies, `[DW-KB-005]` API Interfaces.\n\n"
                "## 5. Non-Functional Constraints & Assumptions\n"
                "- **Latency**: End-to-end P99 response time must not exceed 850ms for approved micro-withdrawals.\n"
                "- **Auditability**: Every stage transition must produce an immutable audit trail entry with correlation ID.\n"
                "- **Assumption**: Upstream fraud screening service latency is capped at 150ms P99."
            )

        # 4. SDLC-02: User Story & Requirements Agent
        if self.agent_role == "user_story":
            is_revision = "feedback" in prompt_lower or "revision" in prompt_lower
            version = "v1.1 (Revised)" if is_revision else "v1.0"
            return (
                f"# User Stories & Acceptance Criteria: Digital Withdrawal Modernization\n\n"
                f"**Artifact ID**: `REQ-DW-2026-001`  \n"
                f"**Version**: `{version}`  \n"
                f"**Traceability**: Derived from `CRD-DW-2026-001`  \n"
                f"**Compliance**: INVEST compliant with Given-When-Then BDD test specifications.  \n\n"
                "## Epic 1: Instant Micro-Withdrawal Initiation & Verification\n\n"
                "### Story DW-US-001: Customer Initiates Instant Micro-Withdrawal\n"
                "**As a** verified mobile banking customer  \n"
                "**I want to** request an instant withdrawal up to $2,500 USD equivalent  \n"
                "**So that** funds are immediately debited and available in my target payment method.  \n\n"
                "#### Acceptance Criteria (BDD Specification)\n"
                "```gherkin\n"
                "Scenario: Successful instant withdrawal within limit\n"
                "  Given a customer with an active account and available balance of $1,000.00 USD\n"
                "  And a KYC status of 'TIER_2_VERIFIED'\n"
                "  When the customer requests a withdrawal of $250.00 USD to verified bank account 'ACC-8821'\n"
                "  Then the system reserves $250.00 USD in the core ledger with hold status 'PENDING_DISBURSEMENT'\n"
                "  And initiates asynchronous fraud evaluation within 120ms\n"
                "  And returns an HTTP 202 Accepted with a unique 'withdrawal_id'.\n"
                "\n"
                "Scenario: Withdrawal exceeds single-transaction micro-threshold\n"
                "  Given a customer with an available balance of $10,000.00 USD\n"
                "  When the customer attempts a withdrawal of $3,000.00 USD\n"
                "  Then the system rejects instant processing with error code 'ERR_THRESHOLD_EXCEEDED'\n"
                "  And prompts the customer to route through the standard dual-approval withdrawal flow.\n"
                "```\n\n"
                "### Story DW-US-002: Real-time Velocity & Balance Check\n"
                "**As a** Core Ledger Service  \n"
                "**I want to** verify 24-hour cumulative withdrawal velocity before holding funds  \n"
                "**So that** accounts do not exceed automated anti-fraud daily thresholds ($5,000 USD).\n\n"
                "#### Acceptance Criteria (BDD Specification)\n"
                "```gherkin\n"
                "Scenario: Daily cumulative limit exceeded\n"
                "  Given a customer who has already withdrawn $4,200.00 USD in the past 24 hours\n"
                "  When the customer submits a new withdrawal request for $1,000.00 USD\n"
                "  Then the transaction is placed into 'FLAGGED_MANUAL_REVIEW'\n"
                "  And an alert is published to the AML surveillance queue 'aml.alerts.velocity'.\n"
                "```\n\n"
                "## Epic 2: Real-Time Fraud Assessment & Notification\n\n"
                "### Story DW-US-003: Real-Time Fraud Risk Scoring\n"
                "**As an** automated risk coordinator  \n"
                "**I want to** evaluate risk scores from Cortex Fraud Engine before releasing ledger holds  \n"
                "**So that** compromised credentials cannot disburse funds.\n\n"
                "#### Acceptance Criteria (BDD Specification)\n"
                "```gherkin\n"
                "Scenario: High risk score causes immediate hold cancellation\n"
                "  Given an initiated withdrawal with temporary ledger hold 'HOLD-9910'\n"
                "  When Cortex Fraud Engine returns risk score 88 (Threshold: >= 75)\n"
                "  Then the ledger hold is automatically released\n"
                "  And the withdrawal status transitions to 'REJECTED_SECURITY_RISK'\n"
                "  And the user receives a security notification via push notification and SMS.\n"
                "```"
            )

        # 5. SDLC-03: Solution Architecture Design Agent
        if self.agent_role == "solution_architecture":
            is_revision = "feedback" in prompt_lower or "revision" in prompt_lower
            version = "v1.1 (Revised)" if is_revision else "v1.0"
            return (
                f"# Solution Architecture & System Design Document (SDD)\n\n"
                f"**Artifact ID**: `SDD-DW-2026-001`  \n"
                f"**Version**: `{version}`  \n"
                f"**Domain**: `Cortex Digital Banking Platform`  \n"
                f"**Target Application**: `digital_withdrawal`  \n"
                f"**Traceability**: Derived from `REQ-DW-2026-001` & `CRD-DW-2026-001`  \n\n"
                "## 1. System Component Architecture\n\n"
                "```mermaid\n"
                "flowchart TB\n"
                "    subgraph ClientLayer [Client Channel Layer]\n"
                "        MobileApp[Mobile Banking App]\n"
                "        WebPortal[Web Banking Portal]\n"
                "    end\n\n"
                "    subgraph EdgeLayer [API Gateway & Ingress]\n"
                "        Gateway[Kong API Gateway / TLS 1.3]\n"
                "        WAF[Cloud WAF & Rate Limiter]\n"
                "    end\n\n"
                "    subgraph CoreServices [Withdrawal Microservice Cluster]\n"
                "        WithdrawalAPI[Withdrawal Controller / Orchestrator]\n"
                "        HoldManager[Ledger Balance Hold Coordinator]\n"
                "        RiskEvaluator[Fraud & AML Risk Client]\n"
                "    end\n\n"
                "    subgraph ExternalBackends [Core Banking Infrastructure]\n"
                "        CoreLedger[(Core Double-Entry Ledger DB)]\n"
                "        FraudEngine[Cortex Real-Time Fraud Engine]\n"
                "        EventBus[[Apache Kafka Event Bus]]\n"
                "    end\n\n"
                "    MobileApp --> Gateway\n"
                "    WebPortal --> Gateway\n"
                "    Gateway --> WithdrawalAPI\n"
                "    WithdrawalAPI --> HoldManager\n"
                "    WithdrawalAPI --> RiskEvaluator\n"
                "    HoldManager --> CoreLedger\n"
                "    RiskEvaluator --> FraudEngine\n"
                "    WithdrawalAPI --> EventBus\n"
                "```\n\n"
                "## 2. End-to-End Sequence Diagram\n\n"
                "```mermaid\n"
                "sequenceDiagram\n"
                "    autonumber\n"
                "    actor User as Banking Customer\n"
                "    participant GW as API Gateway\n"
                "    participant SVC as Withdrawal Service\n"
                "    participant LDG as Core Ledger\n"
                "    participant FRD as Fraud Engine\n"
                "    participant KFK as Kafka Event Bus\n\n"
                "    User->>GW: POST /api/v1/withdrawals/instant\n"
                "    GW->>SVC: Forward with JWT & Tenant Context\n"
                "    SVC->>LDG: POST /ledger/holds/reserve (Hold Funds)\n"
                "    LDG-->>SVC: Hold Confirmed (hold_id: HLD-892)\n"
                "    SVC->>FRD: POST /risk/evaluate (User & Transaction Profile)\n"
                "    FRD-->>SVC: Risk Verdict: APPROVED (Score: 12/100)\n"
                "    SVC->>LDG: POST /ledger/holds/commit (Execute Debit)\n"
                "    LDG-->>SVC: Debit Committed\n"
                "    SVC->>KFK: Publish 'withdrawal.completed'\n"
                "    SVC-->>GW: HTTP 200 OK (Disbursement Receipt)\n"
                "    GW-->>User: Notification: 'Funds Disbursed Instantly'\n"
                "```\n\n"
                "## 3. REST API Contract Specification\n\n"
                "### `POST /api/v1/withdrawals/instant`\n"
                "- **Description**: Submits an instant withdrawal request under the micro-disbursement policy.\n"
                "- **Idempotency Key**: Required via HTTP header `X-Idempotency-Key` (UUIDv4).\n"
                "- **Request Payload**:\n"
                "```json\n"
                "{\n"
                '  "account_id": "ACC-99210-USD",\n'
                '  "destination_account_id": "EXT-BANK-4410",\n'
                '  "amount": 250.00,\n'
                '  "currency": "USD",\n'
                '  "payment_rail": "RTP_INSTANT",\n'
                '  "metadata": {\n'
                '    "channel": "MOBILE_IOS",\n'
                '    "app_version": "4.12.0"\n'
                "  }\n"
                "}\n"
                "```\n"
                "- **Response Payload (200 OK)**:\n"
                "```json\n"
                "{\n"
                '  "withdrawal_id": "WDL-20261026-9921",\n'
                '  "status": "COMPLETED",\n'
                '  "hold_id": "HLD-892",\n'
                '  "debited_amount": 250.00,\n'
                '  "currency": "USD",\n'
                '  "settled_at": "2026-10-26T04:45:00Z",\n'
                '  "audit_reference": "TXN-88129-CORTEX"\n'
                "}\n"
                "```\n\n"
                "## 4. Security, Tenancy & Audit Guardrails\n"
                "- **Encryption**: TLS 1.3 in transit with AES-256-GCM field-level encryption on PII and account IDs.\n"
                "- **Audit Guarantee**: Every state change publishes an immutable CDC event to Kafka topic `cortex.audit.withdrawals`."
            )

        # 6. CRD Evaluator
        if self.agent_role == "crd_evaluator":
            return (
                "{\n"
                '  "score": 92,\n'
                '  "passed": true,\n'
                '  "summary": "CRD complies with template requirements, exhibits clear in-scope/out-of-scope boundaries, and grounds all technical assumptions in baseline documentation.",\n'
                '  "rubric_scores": {\n'
                '    "traceability": 95,\n'
                '    "zero_hallucination": 90,\n'
                '    "scope_boundaries": 92,\n'
                '    "template_conformance": 91\n'
                "  },\n"
                '  "defects": [],\n'
                '  "feedback": "Draft ready for Human-In-The-Loop review."\n'
                "}"
            )

        # 7. User Story Evaluator
        if self.agent_role == "user_story_evaluator":
            return (
                "{\n"
                '  "score": 94,\n'
                '  "passed": true,\n'
                '  "summary": "User stories strictly conform to INVEST criteria and include rigorous Given-When-Then BDD specifications covering success and edge/error paths.",\n'
                '  "rubric_scores": {\n'
                '    "invest_criteria": 95,\n'
                '    "bdd_specification": 96,\n'
                '    "edge_cases": 90,\n'
                '    "crd_traceability": 95\n'
                "  },\n"
                '  "defects": [],\n'
                '  "feedback": "High quality BDD specifications validated against CRD requirements."\n'
                "}"
            )

        # 8. Architecture Evaluator
        if self.agent_role == "architecture_evaluator":
            return (
                "{\n"
                '  "score": 95,\n'
                '  "passed": true,\n'
                '  "summary": "Architecture document provides valid Mermaid flowchart & sequence diagrams, clear REST interface specs, and solid security/tenancy guardrails.",\n'
                '  "rubric_scores": {\n'
                '    "mermaid_syntax": 100,\n'
                '    "interface_completeness": 92,\n'
                '    "security_data_integrity": 94,\n'
                '    "feasibility": 94\n'
                "  },\n"
                '  "defects": [],\n'
                '  "feedback": "Architecture specification certified for production implementation."\n'
                "}"
            )

        return f"[{self.agent_role.upper()}] Processed prompt: {prompt[:120]}"


def get_sdlc_agent_model(role: str = "default", config: SDLCConfig | None = None) -> BaseLlm | LlmConfig:
    """Return configured model from agentforge framework or context-aware mock for the given agent role."""
    cfg = config or SDLCConfig()

    # Check if mock is explicitly requested
    force_mock = os.getenv("agentforge_PROVIDER", "").lower() == "mock" or (
        getattr(cfg, "provider", "").lower() == "mock"
    )

    role_norm = role.upper()
    role_variants = [role_norm]
    if role_norm.endswith("IES"):
        role_variants.append(role_norm[:-3] + "Y")
    elif role_norm.endswith("Y"):
        role_variants.append(role_norm[:-1] + "IES")
    if role_norm.endswith("S"):
        role_variants.append(role_norm[:-1])
    else:
        role_variants.append(role_norm + "S")

    sdlc_model = None
    for v in role_variants:
        sdlc_model = os.getenv(f"SDLC_MODEL_{v}")
        if sdlc_model:
            break
    if not sdlc_model:
        sdlc_model = os.getenv("SDLC_MODEL")

    reasoning_effort = None
    for v in role_variants:
        reasoning_effort = os.getenv(f"SDLC_MODEL_{v}_REASONING_EFFORT")
        if reasoning_effort:
            break
    if not reasoning_effort:
        reasoning_effort = os.getenv("SDLC_MODEL_REASONING_EFFORT")

    thinking_budget = None
    for v in role_variants:
        thinking_budget = os.getenv(f"SDLC_MODEL_{v}_THINKING_BUDGET")
        if thinking_budget:
            break
    if not thinking_budget:
        thinking_budget = os.getenv("SDLC_MODEL_THINKING_BUDGET")
    thinking_budget_tokens = int(thinking_budget) if thinking_budget else None

    if not force_mock:
        if sdlc_model:
            provider = (
                cfg.provider
                if (cfg and cfg.provider.lower() not in ("framework", "auto", ""))
                else "custom_openai"
            )
            return LlmConfig(
                model=sdlc_model,
                provider=provider,
                temperature=cfg.temperature if cfg else None,
                reasoning_effort=reasoning_effort,  # type: ignore[arg-type]
                thinking_budget_tokens=thinking_budget_tokens,
            )

        # Check custom providers
        if cfg and cfg.provider.lower() not in ("framework", "auto", "azure", "gemini", ""):
            model_name = cfg.model_name or os.getenv("agentforge_MODEL", "gpt-4o-mini")
            return LlmConfig(
                provider=cfg.provider,
                model=model_name,
                temperature=cfg.temperature,
                reasoning_effort=reasoning_effort,  # type: ignore[arg-type]
                thinking_budget_tokens=thinking_budget_tokens,
            )

        # 1. Native framework loader
        try:
            from agentforge.models.settings import load_llm_config

            llm_cfg = load_llm_config(purpose="chat")
            updates: dict[str, Any] = {}
            if cfg and cfg.temperature is not None:
                updates["temperature"] = cfg.temperature
            if reasoning_effort is not None:
                updates["reasoning_effort"] = reasoning_effort
            if thinking_budget_tokens is not None:
                updates["thinking_budget_tokens"] = thinking_budget_tokens
            if updates:
                llm_cfg = llm_cfg.model_copy(update=updates)
            return llm_cfg
        except Exception:
            pass

        # 2. Azure OpenAI fallback
        deployment = os.getenv("DEPLOYMENT_NAME") or os.getenv("AZURE_OPENAI_DEPLOYMENT")
        api_base = os.getenv("AZURE_API_BASE") or os.getenv("AZURE_OPENAI_ENDPOINT")
        if deployment and api_base:
            api_key_env = "AZURE_API_KEY" if os.getenv("AZURE_API_KEY") else "AZURE_OPENAI_API_KEY"
            api_version = os.getenv("AZURE_API_VERSION") or os.getenv(
                "AZURE_OPENAI_API_VERSION", "2024-08-01-preview"
            )
            return LlmConfig(
                provider="custom_azure",
                model=f"azure/{deployment}" if not deployment.startswith("azure/") else deployment,
                api_key_env=api_key_env,
                api_base=api_base.rstrip("/"),
                temperature=cfg.temperature if cfg else 0.2,
                extra={"api_version": api_version},
                reasoning_effort=reasoning_effort,  # type: ignore[arg-type]
                thinking_budget_tokens=thinking_budget_tokens,
            )

    return SmartSDLCAgentMockLlm(agent_role=role)
