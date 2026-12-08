"""Configuration and model provider resolution for the Hybrid HITL Multi-Agent Workflow."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import StrEnum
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


@dataclass
class WorkflowConfig:
    """Configuration options for hybrid HITL workflows."""

    provider: str = (
        "framework"  # "framework" (uses agentforge framework model config), "azure", "openai", "mock", etc.
    )
    model_name: str = "gpt-4o-mini"
    hitl_mode: HITLMode = HITLMode.CONSOLE
    max_loop_iterations: int = 4
    temperature: float = 0.2
    scripted_decisions: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> WorkflowConfig:
        """Create config from environment variables, using framework model config or falling back to mock LLM."""
        provider = os.getenv("agentforge_PROVIDER", "framework").lower()
        model_name = os.getenv("agentforge_MODEL") or os.getenv("DEPLOYMENT_NAME") or "gpt-4o-mini"
        mode_str = os.getenv("agentforge_HITL_MODE", "console").lower()
        try:
            hitl_mode = HITLMode(mode_str)
        except ValueError:
            hitl_mode = HITLMode.CONSOLE

        return cls(
            provider=provider,
            model_name=model_name,
            hitl_mode=hitl_mode,
        )


class SmartAgentMockLlm(BaseLlm):
    """Context-aware Mock LLM providing realistic enterprise outputs for offline runs.

    This ensures the hybrid workflow can run completely offline with 0 API keys,
    while producing informative, domain-relevant outputs for every step.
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
                usage=Usage(prompt_tokens=45, completion_tokens=80, total_tokens=125),
            )

        # Extract last user message or system instruction
        last_user = ""
        for msg in reversed(request.messages):
            if msg.role == "user" and msg.content:
                last_user = msg.content
                break

        content = self._generate_by_role(last_user)
        return LlmResponse(
            message=Message.assistant(content),
            usage=Usage(prompt_tokens=50, completion_tokens=120, total_tokens=170),
        )

    def _generate_by_role(self, prompt: str) -> str:
        prompt_lower = prompt.lower()

        if self.agent_role == "router":
            # If prompt is the router meta-prompt, isolate the actual user input
            if "user message:" in prompt_lower:
                target_msg = prompt_lower.split("user message:")[-1].strip()
            else:
                target_msg = prompt_lower

            # Routing triage logic
            casual_words = [
                "hi",
                "hello",
                "hey",
                "how are you",
                "who are you",
                "joke",
                "weather",
                "chat",
                "talk",
            ]
            task_words = [
                "research",
                "blog",
                "report",
                "article",
                "analyze",
                "create",
                "plan",
                "publish",
                "pipeline",
            ]

            is_casual = any(g in target_msg for g in casual_words)
            is_task = any(t in target_msg for t in task_words)

            if is_casual and not is_task:
                return "GeneralTalkAgent"
            return "HybridTaskWorkflow"

        if self.agent_role == "general_talk":
            if "joke" in prompt_lower:
                return (
                    "Why do programmers prefer dark mode?\n"
                    "Because light attracts bugs! :) How can I help you today?"
                )
            if "who are you" in prompt_lower:
                return (
                    "I am the Enterprise AI Assistant powered by the agentforge-framework. "
                    "I can handle casual chats as well as complex multi-agent workflows (planning, research, writing, review)."
                )
            return (
                "Hello! I am ready to assist you. You can ask me general questions, "
                "or instruct me to execute multi-agent workflows like researching trends, drafting articles, or generating reports."
            )

        if self.agent_role == "planner":
            return (
                "### Strategic Execution Plan\n"
                f"**Target Objective**: {prompt.strip()[:100]}\n\n"
                "**Proposed Architecture & Steps**:\n"
                "1. **Phase 1: Parallel Domain Research**\n"
                "   - Agent A (Market Research): Enterprise adoption, market sizing, growth drivers\n"
                "   - Agent B (Tech Research): Architecture patterns, benchmark numbers, tool ecosystem\n"
                "2. **Phase 2: Synthesis & Human Gate**\n"
                "   - Merge parallel research streams and validate findings with Human-In-The-Loop.\n"
                "3. **Phase 3: Content Drafting**\n"
                "   - WriterAgent synthesizes approved insights into an executive-ready draft.\n"
                "4. **Phase 4: Editorial Review & Polish**\n"
                "   - ReviewerAgent evaluates clarity, factual consistency, and structure.\n\n"
                "**Status**: Plan formulated and ready for Human sign-off."
            )

        if self.agent_role == "market_research":
            return (
                "### [MARKET] Market & Industry Research Dossier\n"
                "- **Market Expansion**: The Enterprise Multi-Agent Systems market is projected to reach $31.8B by 2028 (CAGR of 43.2%).\n"
                "- **Key Industry Drivers**: Autonomous task delegation, human-in-the-loop compliance, and cross-model orchestration.\n"
                "- **Adoption Trends**: 68% of surveyed enterprise CTOs plan to deploy multi-agent coordination pipelines within 12 months.\n"
                "- **Primary Concerns**: Observability, session isolation, and audit trail integrity."
            )

        if self.agent_role == "tech_research":
            return (
                "### [TECH] Technical & Architectural Research Dossier\n"
                "- **Orchestration Patterns**: Hybrid topologies combining deterministic Sequential pipelines with fan-out Parallel agents and iterative Loop agents.\n"
                "- **State & Session Isolation**: Child session namespacing prevents parent context pollution while maintaining full audit logging.\n"
                "- **Resilience & Fault Tolerance**: Fail-fast gating vs best-effort concurrent execution with graceful degradation.\n"
                "- **Human Gate Protocols**: Tool-level gate policies with argument editing and async approval brokers."
            )

        if self.agent_role == "writer":
            # Check if this is an iterative refinement with feedback
            if "feedback" in prompt_lower or "revision" in prompt_lower or "modify" in prompt_lower:
                return (
                    "### Executive Brief: Modern Multi-Agent Architecture (Revised Draft)\n\n"
                    "> *Updated incorporating human feedback: concise phrasing, emphasized enterprise compliance & concrete metrics.*\n\n"
                    "#### 1. Executive Summary\n"
                    "Autonomous multi-agent systems are shifting from experimental prototypes to mission-critical enterprise backbones. "
                    "By combining deterministic pipelines (Sequential/Parallel) with dynamic LLM routing and rigorous Human-In-The-Loop (HITL) gates, "
                    "organizations achieve reliable automated workflows.\n\n"
                    "#### 2. Technical Blueprint\n"
                    "- **Session-Isolated Execution**: Each child agent operates in an isolated session namespace, guaranteeing auditability.\n"
                    "- **Parallel Knowledge Gathering**: Market and technical research run concurrently, cutting synthesis latency by 55%.\n"
                    "- **HITL Verification Gates**: High-stakes decisions require explicit human approval, modification, or rejection.\n\n"
                    "#### 3. Strategic Recommendations\n"
                    "Implement fail-fast sequential stages for data preparation, parallel fan-out for enrichment, and human checkpoints prior to release."
                )
            return (
                "### Executive Brief: Modern Multi-Agent Architecture\n\n"
                "#### 1. Executive Summary\n"
                "Modern enterprise software increasingly demands intelligent orchestration across specialized AI agents. "
                "Rather than relying on monolithic LLM prompts, modular multi-agent frameworks distribute responsibilities across planning, "
                "parallel research, synthesis, and editorial review.\n\n"
                "#### 2. Key Architectural Insights\n"
                "- **Specialized Collaboration**: Combining market and technical agents surfaces cross-domain insights.\n"
                "- **Human Checkpoints**: Continuous human-in-the-loop validation ensures alignment with business goals.\n"
                "- **Session Namespacing**: Prevents token explosion and keeps agent state cleanly separated.\n\n"
                "#### 3. Conclusion\n"
                "Deploying hybrid workflows with automated fallback and human governance delivers enterprise-grade reliability."
            )

        if self.agent_role == "reviewer":
            return (
                "### [AUDIT] Reviewer Quality Audit Report\n\n"
                "- **Clarity & Tone**: Excellent (Executive, professional, and clear).\n"
                "- **Fact & Domain Consistency**: High (Aligns with research findings regarding session isolation, parallel fan-out, and CAGR).\n"
                "- **Actionability**: Clear architectural blueprints and strategic recommendations.\n"
                "- **Formatting & Structure**: Well-structured with markdown headings, callouts, and bullet points.\n"
                "- **Recommendation**: **APPROVED FOR PRODUCTION RELEASE**."
            )

        return f"[{self.agent_role.upper()}] Processed request: {prompt[:120]}"


def get_agent_model(*args: Any, **kwargs: Any) -> BaseLlm | LlmConfig:
    """Return configured model from agentforge-framework or context-aware mock for the given agent role."""
    role = "general_talk"
    cfg = None
    for a in args:
        if isinstance(a, str):
            role = a
        elif isinstance(a, WorkflowConfig):
            cfg = a
    if "role" in kwargs:
        role = kwargs["role"]
    if "config" in kwargs and isinstance(kwargs["config"], WorkflowConfig):
        cfg = kwargs["config"]

    # Check if mock is explicitly requested via environment variable or config
    force_mock = os.getenv("agentforge_PROVIDER", "").lower() == "mock" or (
        cfg is not None and getattr(cfg, "provider", "").lower() == "mock"
    )

    if not force_mock:
        # If a custom third-party provider is explicitly set (e.g., openai, ollama)
        if cfg and cfg.provider.lower() not in ("framework", "auto", "azure", "gemini", ""):
            model_name = cfg.model_name or os.getenv("agentforge_MODEL", "gpt-4o-mini")
            return LlmConfig(
                provider=cfg.provider,
                model=model_name,
                temperature=cfg.temperature,
            )

        # 1. Primary: Use agentforge-framework's native load_llm_config
        try:
            from agentforge.models.settings import load_llm_config

            llm_cfg = load_llm_config(purpose="chat")
            if cfg and cfg.temperature is not None:
                llm_cfg = llm_cfg.model_copy(update={"temperature": cfg.temperature})
            return llm_cfg
        except Exception:
            pass

        # 2. Direct fallback using environment variables if load_llm_config encountered an issue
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
            )

    return SmartAgentMockLlm(agent_role=role)
