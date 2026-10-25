"""SDLC Master Orchestrator.

Combines the Router Agent, General Advisory Agent, and the Sequential SDLC Pipeline.
Handles Dual Intake Modes:
- Mode A: Meeting Minutes / Specification file ingestion
- Mode B: Autonomous Knowledge Exploration (Zero upload)
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any, Callable

from selagent import Runner
from examples.sdlc_agent.agents.general_talk_agent import create_general_talk_agent
from examples.sdlc_agent.agents.hitl_approval_agent import HITLApprovalAgent
from examples.sdlc_agent.agents.router_agent import create_router_agent
from examples.sdlc_agent.configs.settings import IntakeMode, SDLCConfig
from examples.sdlc_agent.tools.artifact_exporter import ArtifactExporter
from examples.sdlc_agent.tools.mom_parser import MoMParser, ParsedMoM
from examples.sdlc_agent.tools.rag_client import RAGClient
from examples.sdlc_agent.workflows.sequential_pipeline import SequentialSDLCPipeline
from examples.sdlc_agent.workflows.state import (
    OverallWorkflowStatus,
    SDLCWorkflowState,
)

logger = logging.getLogger("selagent.sdlc.orchestrator")


class SDLCOrchestrator:
    """Master orchestrator managing routing, intake parsing, and pipeline dispatch."""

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
        self.router_agent = create_router_agent(self.config)
        self.general_talk_agent = create_general_talk_agent(self.config)
        self.pipeline = SequentialSDLCPipeline(
            config=self.config,
            rag_client=self.rag_client,
            hitl_agent=self.hitl_agent,
            exporter=ArtifactExporter(self.config.artifacts_dir),
        )

    async def route_request(self, user_input: str) -> dict[str, Any]:
        """Classify user intent via RouterAgent."""
        runner = Runner(self.router_agent, validate_config=False)
        res = await runner.run(f"User Message:\n{user_input}")
        match = re.search(r"\{.*\}", res.text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
        
        # Default fallback logic
        lower = user_input.lower()
        if any(w in lower for w in ("crd", "user story", "sdd", "withdrawal", "mom", "pipeline")):
            return {"route": "sdlc_pipeline", "confidence": 0.9, "reason": "Keyword trigger"}
        return {"route": "general_talk", "confidence": 0.85, "reason": "General inquiry"}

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
        elif intake_mode == IntakeMode.MOM_UPLOAD and prompt:
            parsed_mom = MoMParser.parse_text(prompt, title="Prompt-Initiated Requirements")
            effective_mode = IntakeMode.MOM_UPLOAD
        else:
            # Mode B: Autonomous RAG Knowledge Exploration
            effective_mode = IntakeMode.RAG_DISCOVERY
            parsed_mom = ParsedMoM(
                title=f"Autonomous Exploration: {prompt[:40]}",
                source_type="rag_discovery",
                raw_content=prompt,
                business_objective=prompt or "Autonomous discovery of Digital Withdrawal modernization scope",
                requested_changes=["Instant micro-disbursements", "Real-time fraud screening", "Ledger reservation"],
                action_items=["Ingest baseline policies", "Decompose INVEST stories", "Design component topology"],
                stakeholders=["Retail Banking Customer", "AML Risk Officer", "Core Banking Architect"],
                jira_tickets=["DW-1024", "DW-1025"],
                constraints=["P99 Latency < 850ms", "PCI-DSS Level 1"],
                assumptions=["Ledger hold reservation supported", "Fraud engine latency < 150ms"],
            )

        direct_input = parsed_mom.to_direct_input() if parsed_mom else {"prompt": prompt}

        state = SDLCWorkflowState(
            session_id=sid,
            user_id=user_id,
            intake_mode=effective_mode.value,
            prompt=prompt,
            parsed_mom=parsed_mom,
            direct_input=direct_input,
            status=OverallWorkflowStatus.RUNNING,
        )
        state.log(f"Initialized state in {effective_mode.value} mode for session {sid}")
        return state

    async def execute_sdlc(
        self,
        state: SDLCWorkflowState,
        on_state_change: Callable[[SDLCWorkflowState], None] | None = None,
    ) -> SDLCWorkflowState:
        """Run the sequential SDLC pipeline for the prepared state."""
        return await self.pipeline.execute(state, on_state_change=on_state_change)
