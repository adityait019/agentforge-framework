"""SDLC Master Orchestrator.

Combines the native Router Agent, General Advisory Agent, and the Sequential SDLC Pipeline.
Handles Dual Intake Modes:
- Mode A: Meeting Minutes / Specification file ingestion
- Mode B: Autonomous Knowledge Exploration (Zero upload)
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agentforge import Runner
from examples.sdlc_agent.agents.general_talk_agent import create_general_talk_agent
from examples.sdlc_agent.agents.hitl_approval_agent import HITLApprovalAgent
from examples.sdlc_agent.agents.router_agent import create_router_agent, create_sdlc_router
from examples.sdlc_agent.configs.settings import IntakeMode, SDLCConfig
from examples.sdlc_agent.tools.artifact_exporter import ArtifactExporter
from examples.sdlc_agent.tools.mom_parser import MoMParser, ParsedMoM
from examples.sdlc_agent.tools.rag_client import RAGClient
from examples.sdlc_agent.workflows.sequential_pipeline import SequentialSDLCPipeline
from examples.sdlc_agent.workflows.state import (
    OverallWorkflowStatus,
    SDLCWorkflowState,
)

logger = logging.getLogger("agentforge.sdlc.orchestrator")


class SDLCOrchestrator:
    """Master orchestrator managing native routing, intake parsing, and pipeline dispatch."""

    def __init__(
        self,
        config: SDLCConfig | None = None,
        rag_client: RAGClient | None = None,
        hitl_agent: HITLApprovalAgent | None = None,
    ) -> None:
        self.config = config or SDLCConfig()
        self.rag_client = rag_client or RAGClient(
            base_url=self.config.rag_base_url,
            application_name=self.config.rag_application_name,
            mock_mode=self.config.use_mock_rag,
        )
        self.hitl_agent = hitl_agent or HITLApprovalAgent(config=self.config)
        self.general_talk_agent = create_general_talk_agent(self.config)
        self.pipeline = SequentialSDLCPipeline(
            config=self.config,
            rag_client=self.rag_client,
            hitl_agent=self.hitl_agent,
            exporter=ArtifactExporter(self.config.artifacts_dir),
        )
        self.declarative_pipeline = self.pipeline.build_declarative_pipeline()
        self.native_router = create_sdlc_router(
            agents=[self.general_talk_agent, self.declarative_pipeline],
            config=self.config,
            default_agent=self.general_talk_agent,
        )
        self.fallback_router_agent = create_router_agent(self.config)

    async def route_request(self, user_input: str) -> dict[str, Any]:
        """Classify user intent via native routing or fallback agent."""
        lower = user_input.lower().strip()

        # Fast-path keywords for obvious SDLC tasks
        if any(
            w in lower
            for w in (
                "crd",
                "user stor",
                "sdd",
                "withdrawal",
                "mom",
                "pipeline",
                "meeting minute",
                "change request",
            )
        ):
            return {
                "route": "sdlc_pipeline",
                "confidence": 0.95,
                "reason": "SDLC engineering keyword detected",
            }

        # Fast-path for casual greetings
        if lower in {"hi", "hello", "hey", "who are you", "what can you do", "help"}:
            return {"route": "general_talk", "confidence": 0.99, "reason": "Conversational greeting"}

        # Use RouterAgent for ambiguous cases
        runner = Runner(self.fallback_router_agent, validate_config=False)
        res = await runner.run(f"User Message:\n{user_input}")
        match = re.search(r"\{.*\}", res.text, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
                if "route" in data:
                    return data
            except json.JSONDecodeError:
                pass

        return {"route": "general_talk", "confidence": 0.85, "reason": "General advisory inquiry"}

    async def chat(self, user_input: str) -> str:
        """Handle direct conversational query."""
        runner = Runner(self.general_talk_agent, validate_config=False)
        res = await runner.run(user_input)
        return res.text.strip()

    def prepare_state(
        self,
        prompt: str,
        file_path: str | Path | None = None,
        file_content: str | None = None,
        intake_mode: IntakeMode = IntakeMode.MOM_UPLOAD,
        session_id: str | None = None,
        user_id: str = "enterprise_user",
    ) -> SDLCWorkflowState:
        """Parse intake inputs and initialize workflow state."""
        sid = session_id or f"sdlc_{uuid.uuid4().hex[:8]}"

        # Mode A: Parse document if provided
        parsed_mom: ParsedMoM | None = None
        if file_path and Path(file_path).exists():
            parsed_mom = MoMParser.parse_file(file_path)
            effective_mode = IntakeMode.MOM_UPLOAD
        elif file_content:
            parsed_mom = MoMParser.parse_text(file_content, title="Uploaded MoM / CRD Transcript")
            effective_mode = IntakeMode.MOM_UPLOAD
        else:
            effective_mode = intake_mode

        direct_input: dict[str, Any]
        if parsed_mom:
            direct_input = parsed_mom.to_direct_input()
        else:
            direct_input = {
                "title": "Autonomous SDLC Exploration",
                "source_type": "autonomous_prompt",
                "business_objective": prompt,
                "requested_changes": [prompt],
                "action_items": [],
                "stakeholders": ["Customer", "Core Banking Platform"],
                "referenced_jira_tickets": [],
                "constraints": ["PCI-DSS Level 1", "Sub-second P99 Latency"],
                "assumptions": ["Existing digital withdrawal ledger services are operational."],
                "raw_text": prompt,
            }

        state = SDLCWorkflowState(
            session_id=sid,
            user_id=user_id,
            intake_mode=effective_mode.value if hasattr(effective_mode, "value") else str(effective_mode),
            prompt=prompt,
            parsed_mom=parsed_mom,
            direct_input=direct_input,
            status=OverallWorkflowStatus.IDLE,
        )
        return state

    async def run_pipeline(
        self,
        state: SDLCWorkflowState,
        on_state_change: Callable[[SDLCWorkflowState], None] | None = None,
    ) -> SDLCWorkflowState:
        """Execute the end-to-end SDLC pipeline."""
        return await self.pipeline.execute(state, on_state_change=on_state_change)

    async def execute_sdlc(
        self,
        state: SDLCWorkflowState,
        on_state_change: Callable[[SDLCWorkflowState], None] | None = None,
    ) -> SDLCWorkflowState:
        """Alias for run_pipeline for backwards compatibility with CLI and server."""
        return await self.run_pipeline(state, on_state_change=on_state_change)
