"""Sequential SDLC Pipeline.

Executes the staged SDLC workflow:
Stage 1 (SDLC-01 CRD) -> Stage 2 (SDLC-02 User Stories) -> Stage 3 (SDLC-03 Solution Architecture)
with automated Evaluator quality loops and Human-In-The-Loop review gates between every stage.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Callable

from examples.sdlc_agent.agents.hitl_approval_agent import (
    CheckpointVerdict,
    HITLApprovalAgent,
    HITLDecisionAction,
)
from examples.sdlc_agent.agents.solution_architecture_agent import (
    create_solution_architecture_agent,
)
from examples.sdlc_agent.agents.source_intake_agent import create_source_intake_agent
from examples.sdlc_agent.agents.user_story_agent import create_user_story_agent
from examples.sdlc_agent.configs.settings import SDLCConfig
from examples.sdlc_agent.evaluators.architecture_evaluator import ArchitectureEvaluator
from examples.sdlc_agent.evaluators.crd_evaluator import CRDEvaluator
from examples.sdlc_agent.evaluators.user_story_evaluator import UserStoryEvaluator
from examples.sdlc_agent.tools.artifact_exporter import ArtifactExporter
from examples.sdlc_agent.tools.mom_parser import MoMParser, ParsedMoM
from examples.sdlc_agent.tools.rag_client import RAGClient
from examples.sdlc_agent.workflows.evaluator_loop import run_evaluator_loop
from examples.sdlc_agent.workflows.state import (
    OverallWorkflowStatus,
    SDLCWorkflowState,
    StageStatus,
)

logger = logging.getLogger("selagent.sdlc.sequential_pipeline")


class SequentialSDLCPipeline:
    """End-to-end staged pipeline with autonomous quality gates and human sign-offs."""

    def __init__(
        self,
        config: SDLCConfig | None = None,
        rag_client: RAGClient | None = None,
        hitl_agent: HITLApprovalAgent | None = None,
        exporter: ArtifactExporter | None = None,
    ) -> None:
        self.config = config or SDLCConfig()
        self.rag_client = rag_client or RAGClient(
            base_url=self.config.rag_base_url,
            application_name=self.config.rag_application_name,
            mock_mode=self.config.use_mock_rag,
        )
        self.hitl_agent = hitl_agent or HITLApprovalAgent(config=self.config)
        self.exporter = exporter or ArtifactExporter(self.config.artifacts_dir)

        # Stage Agents & Evaluators
        self.source_intake_agent = create_source_intake_agent(self.config)
        self.crd_evaluator = CRDEvaluator(self.config)

        self.user_story_agent = create_user_story_agent(self.config)
        self.user_story_evaluator = UserStoryEvaluator(self.config)

        self.solution_arch_agent = create_solution_architecture_agent(self.config)
        self.arch_evaluator = ArchitectureEvaluator(self.config)

    async def execute(
        self,
        state: SDLCWorkflowState,
        on_state_change: Callable[[SDLCWorkflowState], None] | None = None,
    ) -> SDLCWorkflowState:
        """Execute the sequential SDLC pipeline with state updates."""
        state.status = OverallWorkflowStatus.RUNNING
        state.log(f"Starting SDLC Pipeline [Session: {state.session_id}]")

        def notify() -> None:
            if on_state_change:
                on_state_change(state)

        notify()

        try:
            # -------------------------------------------------------------
            # Stage 1: Source Intake Agent (SDLC-01) -> CRD
            # -------------------------------------------------------------
            state.active_stage = "Stage 1: Source Intake (SDLC-01)"
            state.stage_1_status = StageStatus.RUNNING
            state.log("SDLC-01: Querying RAG envelope and preparing intake context...")
            notify()

            # Retrieve RAG envelope for SDLC-01
            env_01 = await self.rag_client.envelope(
                agent_id="SDLC-01",
                direct_input=state.direct_input,
                retrieval_focus="Baseline capabilities, scope boundaries, and withdrawal limits",
                run_id=state.session_id,
                stage_execution_id=f"stage-01-{state.session_id}",
            )
            state.application_context = env_01.get("application_context", {})

            stage_1_prompt = (
                f"### SDLC Stage 1 Input: Source Intake & CRD Generation\n\n"
                f"Application Profile:\n"
                f"- Name: {state.application_context.get('application_name')}\n"
                f"- Business Summary: {state.application_context.get('business_summary')}\n\n"
                f"{env_01.get('rag_evidence_block', '')}\n\n"
                f"Direct Ingested Payload:\n"
                f"```json\n{state.direct_input}\n```\n\n"
                f"Please synthesize the formal Change Request Document (CRD)."
            )

            state.stage_1_status = StageStatus.EVALUATING
            state.log("SDLC-01: Running Generator-Evaluator loop (Quality Threshold: 85/100)...")
            notify()

            crd_draft, crd_eval, crd_retries = await run_evaluator_loop(
                generator_agent=self.source_intake_agent,
                evaluator_func=self.crd_evaluator.evaluate,
                initial_prompt=stage_1_prompt,
                threshold=self.config.crd_threshold,
                max_retries=self.config.max_eval_retries,
                context={"direct_input": state.direct_input},
            )
            state.crd_draft = crd_draft
            state.crd_evaluation = crd_eval
            state.crd_retries = crd_retries
            state.log(
                f"SDLC-01: Quality evaluation completed (Score: {crd_eval.score}/100, "
                f"Retries: {crd_retries})"
            )

            # HITL Gate 1
            state.stage_1_status = StageStatus.PENDING_REVIEW
            state.status = OverallWorkflowStatus.WAITING_HITL
            state.log("HITL Gate 1: Awaiting human operator sign-off on CRD...")
            notify()

            verdict_1 = await self.hitl_agent.review_checkpoint(
                stage_name="stage_1_crd",
                stage_title="Stage 1: Change Request Document (CRD)",
                draft_content=crd_draft,
                evaluation=crd_eval,
                session_id=state.session_id,
            )
            state.crd_verdict = verdict_1
            state.crd_final = verdict_1.final_content

            if verdict_1.action == HITLDecisionAction.REJECT:
                state.stage_1_status = StageStatus.REJECTED
                state.status = OverallWorkflowStatus.STOPPED
                state.log("Stage 1 rejected by human reviewer. Pipeline halted.")
                notify()
                return state

            state.stage_1_status = StageStatus.APPROVED
            state.status = OverallWorkflowStatus.RUNNING
            state.log(f"Stage 1 Approved ({verdict_1.action.value}). Advancing to Stage 2.")
            notify()

            # -------------------------------------------------------------
            # Stage 2: User Story & Requirements Agent (SDLC-02) -> Stories & BDD
            # -------------------------------------------------------------
            state.active_stage = "Stage 2: User Stories & BDD (SDLC-02)"
            state.stage_2_status = StageStatus.RUNNING
            state.log("SDLC-02: Querying RAG envelope with approved CRD context...")
            notify()

            env_02 = await self.rag_client.envelope(
                agent_id="SDLC-02",
                direct_input={"approved_crd": state.crd_final},
                retrieval_focus="Tier velocity rules, fraud evaluation, and error conditions",
                run_id=state.session_id,
                stage_execution_id=f"stage-02-{state.session_id}",
            )

            stage_2_prompt = (
                f"### SDLC Stage 2 Input: User Stories & Acceptance Criteria\n\n"
                f"{env_02.get('rag_evidence_block', '')}\n\n"
                f"Approved Upstream CRD:\n"
                f"```markdown\n{state.crd_final}\n```\n\n"
                f"Please formulate INVEST User Stories and Given-When-Then BDD acceptance criteria."
            )

            state.stage_2_status = StageStatus.EVALUATING
            state.log("SDLC-02: Running Generator-Evaluator loop (Quality Threshold: 90/100)...")
            notify()

            stories_draft, stories_eval, stories_retries = await run_evaluator_loop(
                generator_agent=self.user_story_agent,
                evaluator_func=self.user_story_evaluator.evaluate,
                initial_prompt=stage_2_prompt,
                threshold=self.config.story_threshold,
                max_retries=self.config.max_eval_retries,
                context={"crd": state.crd_final},
            )
            state.stories_draft = stories_draft
            state.stories_evaluation = stories_eval
            state.stories_retries = stories_retries
            state.log(
                f"SDLC-02: Quality evaluation completed (Score: {stories_eval.score}/100, "
                f"Retries: {stories_retries})"
            )

            # HITL Gate 2
            state.stage_2_status = StageStatus.PENDING_REVIEW
            state.status = OverallWorkflowStatus.WAITING_HITL
            state.log("HITL Gate 2: Awaiting human operator sign-off on User Stories & BDD...")
            notify()

            verdict_2 = await self.hitl_agent.review_checkpoint(
                stage_name="stage_2_user_stories",
                stage_title="Stage 2: User Stories & BDD Acceptance Criteria",
                draft_content=stories_draft,
                evaluation=stories_eval,
                session_id=state.session_id,
            )
            state.stories_verdict = verdict_2
            state.stories_final = verdict_2.final_content

            if verdict_2.action == HITLDecisionAction.REJECT:
                state.stage_2_status = StageStatus.REJECTED
                state.status = OverallWorkflowStatus.STOPPED
                state.log("Stage 2 rejected by human reviewer. Pipeline halted.")
                notify()
                return state

            state.stage_2_status = StageStatus.APPROVED
            state.status = OverallWorkflowStatus.RUNNING
            state.log(f"Stage 2 Approved ({verdict_2.action.value}). Advancing to Stage 3.")
            notify()

            # -------------------------------------------------------------
            # Stage 3: Solution Architecture Design Agent (SDLC-03) -> SDD & Mermaid
            # -------------------------------------------------------------
            state.active_stage = "Stage 3: Solution Architecture (SDLC-03)"
            state.stage_3_status = StageStatus.RUNNING
            state.log("SDLC-03: Querying RAG envelope with approved Stories & CRD...")
            notify()

            env_03 = await self.rag_client.envelope(
                agent_id="SDLC-03",
                direct_input={
                    "approved_crd": state.crd_final,
                    "approved_stories": state.stories_final,
                },
                retrieval_focus="Ledger hold reservation protocol, API contracts, and Kafka event streaming",
                run_id=state.session_id,
                stage_execution_id=f"stage-03-{state.session_id}",
            )

            stage_3_prompt = (
                f"### SDLC Stage 3 Input: Solution Architecture & System Design Document\n\n"
                f"{env_03.get('rag_evidence_block', '')}\n\n"
                f"Approved Upstream User Stories:\n"
                f"```markdown\n{state.stories_final}\n```\n\n"
                f"Please synthesize the complete Solution Architecture Document with renderable Mermaid diagrams."
            )

            state.stage_3_status = StageStatus.EVALUATING
            state.log("SDLC-03: Running Generator-Evaluator loop (Quality Threshold: 90/100)...")
            notify()

            arch_draft, arch_eval, arch_retries = await run_evaluator_loop(
                generator_agent=self.solution_arch_agent,
                evaluator_func=self.arch_evaluator.evaluate,
                initial_prompt=stage_3_prompt,
                threshold=self.config.arch_threshold,
                max_retries=self.config.max_eval_retries,
                context={"stories": state.stories_final, "crd": state.crd_final},
            )
            state.arch_draft = arch_draft
            state.arch_evaluation = arch_eval
            state.arch_retries = arch_retries
            state.log(
                f"SDLC-03: Quality evaluation completed (Score: {arch_eval.score}/100, "
                f"Retries: {arch_retries})"
            )

            # HITL Gate 3
            state.stage_3_status = StageStatus.PENDING_REVIEW
            state.status = OverallWorkflowStatus.WAITING_HITL
            state.log("HITL Gate 3: Awaiting human operator sign-off on Solution Architecture...")
            notify()

            verdict_3 = await self.hitl_agent.review_checkpoint(
                stage_name="stage_3_architecture",
                stage_title="Stage 3: Solution Architecture & System Design Document",
                draft_content=arch_draft,
                evaluation=arch_eval,
                session_id=state.session_id,
            )
            state.arch_verdict = verdict_3
            state.arch_final = verdict_3.final_content

            if verdict_3.action == HITLDecisionAction.REJECT:
                state.stage_3_status = StageStatus.REJECTED
                state.status = OverallWorkflowStatus.STOPPED
                state.log("Stage 3 rejected by human reviewer. Pipeline halted.")
                notify()
                return state

            state.stage_3_status = StageStatus.APPROVED
            state.log(f"Stage 3 Approved ({verdict_3.action.value}).")

            # -------------------------------------------------------------
            # Stage 4: Artifact Packaging & Export Vault
            # -------------------------------------------------------------
            state.active_stage = "Packaging & Artifact Export"
            state.log("Exporting markdown documents, JSON metadata, and creating ZIP package...")

            eval_scores = {
                "crd": state.crd_evaluation.to_dict() if state.crd_evaluation else {},
                "user_stories": state.stories_evaluation.to_dict() if state.stories_evaluation else {},
                "architecture": state.arch_evaluation.to_dict() if state.arch_evaluation else {},
            }

            bundle = self.exporter.export_session_artifacts(
                session_id=state.session_id,
                crd_content=state.crd_final,
                stories_content=state.stories_final,
                arch_content=state.arch_final,
                metadata={"intake_mode": state.intake_mode},
                eval_scores=eval_scores,
            )
            state.export_bundle = bundle
            state.completed_at = datetime.now(UTC)
            state.status = OverallWorkflowStatus.COMPLETED
            state.log(f"SDLC Pipeline Completed successfully! Deliverables package saved to {bundle.zip_path.name}")
            notify()

            return state

        except Exception as e:
            logger.exception(f"SDLC pipeline execution failed: {e}")
            state.status = OverallWorkflowStatus.ERROR
            state.error_message = str(e)
            state.log(f"[ERROR] Pipeline aborted due to unexpected exception: {e}")
            notify()
            return state
