"""Sequential SDLC Pipeline.

Executes the staged SDLC workflow:
Stage 1 (SDLC-01 CRD) -> Stage 2 (SDLC-02 User Stories) -> Stage 3 (SDLC-03 Solution Architecture & SDLC-04 Security in Parallel)
with native agentforge workflow primitives, automated Evaluator quality loops, and Human-In-The-Loop review gates between every stage.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Callable

from agentforge.agents.workflow import ParallelAgent, SequentialAgent
from examples.sdlc_agent.agents.hitl_approval_agent import (
    CheckpointVerdict,
    HITLApprovalAgent,
    HITLDecisionAction,
)
from examples.sdlc_agent.agents.security_compliance_agent import (
    create_security_compliance_agent,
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
from examples.sdlc_agent.workflows.evaluator_loop import (
    EvaluatorLoopAgent,
    create_evaluator_loop_agent,
    run_evaluator_loop,
)
from examples.sdlc_agent.workflows.state import (
    OverallWorkflowStatus,
    SDLCWorkflowState,
    StageStatus,
)

logger = logging.getLogger("agentforge.sdlc.sequential_pipeline")


def merge_architecture_reports(outputs: list[str]) -> str:
    """Merge system architecture design and security review outputs into a unified SDD."""
    arch_doc = outputs[0].strip() if len(outputs) > 0 else ""
    sec_doc = outputs[1].strip() if len(outputs) > 1 else ""

    if sec_doc and "## Security" not in arch_doc and "## 6. Financial Ledger" not in arch_doc:
        return (
            f"{arch_doc}\n\n"
            f"---\n\n"
            f"## 6. Financial Ledger, Tenancy & Security Compliance Guardrails (SDLC-04)\n\n"
            f"{sec_doc}"
        )
    return arch_doc or sec_doc


class SequentialSDLCPipeline:
    """End-to-end staged pipeline with autonomous quality gates, parallel analysis, and human sign-offs."""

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
        self.security_compliance_agent = create_security_compliance_agent(self.config)
        self.arch_evaluator = ArchitectureEvaluator(self.config)

        # Stage 3 Parallel Fan-Out: Architecture + Security
        self.arch_parallel_stage = ParallelAgent(
            name="ArchitectureSynthesisParallel",
            agents=[self.solution_arch_agent, self.security_compliance_agent],
            merge_fn=merge_architecture_reports,
            description="Concurrently synthesizes system architecture specs and security compliance guardrails.",
            fail_fast=True,
        )

    def build_declarative_pipeline(self) -> SequentialAgent:
        """Construct a native agentforge SequentialAgent representing the complete SDLC pipeline."""
        crd_loop = create_evaluator_loop_agent(
            generator_agent=self.source_intake_agent,
            evaluator_func=self.crd_evaluator.evaluate,
            threshold=self.config.crd_threshold,
            max_retries=self.config.max_eval_retries,
        )
        story_loop = create_evaluator_loop_agent(
            generator_agent=self.user_story_agent,
            evaluator_func=self.user_story_evaluator.evaluate,
            threshold=self.config.story_threshold,
            max_retries=self.config.max_eval_retries,
        )
        return SequentialAgent(
            name="DeclarativeSDLCPipeline",
            agents=[crd_loop, story_loop, self.arch_parallel_stage],
            description="Autonomous 3-stage SDLC pipeline chaining CRD, User Stories, and Parallel Architecture design.",
            fail_fast=True,
        )

    async def execute(
        self,
        state: SDLCWorkflowState,
        on_state_change: Callable[[SDLCWorkflowState], None] | None = None,
    ) -> SDLCWorkflowState:
        """Execute the sequential SDLC pipeline with state updates and HITL checkpoints."""
        state.status = OverallWorkflowStatus.RUNNING
        state.log(f"Starting Modernized SDLC Pipeline [Session: {state.session_id}]")

        def notify() -> None:
            if on_state_change:
                on_state_change(state)

        notify()

        def record_stream_event(evt: Any, stage_agent: str) -> None:
            kind_val = getattr(evt.kind, "value", str(evt.kind))
            if kind_val == "tool_call":
                calls = []
                if evt.message and getattr(evt.message, "tool_calls", None):
                    for tc in evt.message.tool_calls:
                        name = getattr(tc, "name", "tool")
                        args = str(getattr(tc, "arguments", {}))
                        if len(args) > 130:
                            args = args[:127] + "..."
                        calls.append((name, args))
                if not calls and evt.data:
                    name = evt.data.get("name") or evt.data.get("tool", "tool")
                    calls.append((name, str(evt.data)))
                for name, args in calls:
                    state.record_event(
                        kind="tool_call",
                        author=evt.author or stage_agent,
                        title=f"Tool Call: {name}",
                        details=f"Arguments: {args}",
                        badge="TOOL CALL",
                        icon="🛠️",
                    )
                notify()
            elif kind_val == "tool_result":
                tool_name = ""
                result_prev = ""
                if evt.message:
                    tool_name = getattr(evt.message, "name", "")
                    result_prev = (getattr(evt.message, "content", "") or "")[:130]
                if not tool_name and evt.data:
                    tool_name = evt.data.get("tool", "tool")
                state.record_event(
                    kind="tool_result",
                    author=evt.author or stage_agent,
                    title=f"Tool Result: {tool_name or 'tool'}",
                    details=f"Output: {result_prev or 'Completed successfully'}",
                    badge="TOOL RESULT",
                    icon="📦",
                )
                notify()
            elif kind_val == "skill_loaded":
                skill_name = evt.data.get("skill") if evt.data else "skill"
                sha = evt.data.get("sha256", "") if evt.data else ""
                state.record_event(
                    kind="skill_call",
                    author=evt.author or stage_agent,
                    title=f"Skill Loaded: {skill_name}",
                    details=f"SHA-256 Digest: {sha[:16]}..." if sha else "Loaded on-demand instructions",
                    badge="SKILL LOADED",
                    icon="📚",
                )
                notify()
            elif kind_val == "skill_file_read":
                path = evt.data.get("path") if evt.data else ""
                state.record_event(
                    kind="skill_call",
                    author=evt.author or stage_agent,
                    title=f"Skill File Read: {path}",
                    details=f"Referenced file from {evt.data.get('skill', 'skill') if evt.data else ''}",
                    badge="SKILL FILE",
                    icon="📖",
                )
                notify()
            elif kind_val == "sub_agent_call":
                sub_name = evt.data.get("sub_agent", "Agent") if evt.data else "SubAgent"
                inp = evt.data.get("input", "") if evt.data else ""
                state.record_event(
                    kind="agent_call",
                    author=evt.author or stage_agent,
                    title=f"Sub-Agent Call: {sub_name}",
                    details=f"Context: {inp[:100]}...",
                    badge="AGENT CALL",
                    icon="🤖",
                )
                notify()
            elif kind_val == "sub_agent_result":
                sub_name = evt.data.get("sub_agent", "Agent") if evt.data else "SubAgent"
                status = evt.data.get("status", "ok") if evt.data else "ok"
                state.record_event(
                    kind="agent_call",
                    author=evt.author or stage_agent,
                    title=f"Sub-Agent Finished: {sub_name}",
                    details=f"Status: {status.upper()}",
                    badge="AGENT RESULT",
                    icon="✅",
                )
                notify()

        try:
            # -------------------------------------------------------------
            # Stage 1: Source Intake Agent (SDLC-01) -> CRD
            # -------------------------------------------------------------
            state.active_stage = "Stage 1: Source Intake (SDLC-01)"
            state.stage_1_status = StageStatus.RUNNING
            state.record_event(
                kind="agent_call",
                author="SourceIntakeAgent",
                title="Stage 1: SDLC-01 Source Intake Initiated",
                details="Grounding change request against RAG baseline architecture",
                badge="STAGE 1",
                icon="🚀",
            )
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
            state.record_event(
                kind="tool_call",
                author="SourceIntakeAgent",
                title="RAG Context Ingested",
                details=f"Retrieved {len(env_01.get('rag_evidence', []))} evidence chunks from {state.application_context.get('application_name')}",
                badge="RAG ENVELOPE",
                icon="🔍",
            )
            notify()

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
                on_event=lambda evt: record_stream_event(evt, "SourceIntakeAgent"),
            )
            state.crd_draft = crd_draft
            state.crd_evaluation = crd_eval
            state.crd_retries = crd_retries
            state.record_event(
                kind="evaluation",
                author="CRDEvaluator",
                title=f"Stage 1 Quality Score: {crd_eval.score}/100",
                details=f"{'PASSED' if crd_eval.passed else 'DEFECTS NOTED'} (Retries: {crd_retries}) | {crd_eval.feedback[:120]}",
                badge="EVALUATION",
                icon="📊",
            )
            notify()

            # HITL Gate 1
            state.stage_1_status = StageStatus.PENDING_REVIEW
            state.status = OverallWorkflowStatus.WAITING_HITL
            state.record_event(
                kind="hitl_gate",
                author="HITLApprovalBroker",
                title="HITL Checkpoint: Stage 1 CRD Sign-off",
                details="Awaiting human reviewer sign-off (Approve / Edit / Regenerate / Reject)",
                badge="HITL GATE",
                icon="⚖️",
            )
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
            state.record_event(
                kind="hitl_gate",
                author="HumanOperator",
                title=f"Human Decision: {verdict_1.action.value.upper()}",
                details=f"Feedback: {verdict_1.feedback or 'Approved deliverable'}",
                badge="HUMAN VERDICT",
                icon="✍️",
            )
            notify()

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
            state.record_event(
                kind="agent_call",
                author="UserStoryAgent",
                title="Stage 2: SDLC-02 User Stories & BDD Initiated",
                details="Decomposing approved CRD into INVEST User Stories and Given-When-Then BDD scenarios",
                badge="STAGE 2",
                icon="🚀",
            )
            notify()

            env_02 = await self.rag_client.envelope(
                agent_id="SDLC-02",
                direct_input={"approved_crd": state.crd_final},
                retrieval_focus="Tier velocity rules, fraud evaluation, and error conditions",
                run_id=state.session_id,
                stage_execution_id=f"stage-02-{state.session_id}",
            )
            state.record_event(
                kind="tool_call",
                author="UserStoryAgent",
                title="RAG Context Ingested",
                details=f"Retrieved {len(env_02.get('rag_evidence', []))} evidence chunks for velocity rules & fraud checks",
                badge="RAG ENVELOPE",
                icon="🔍",
            )
            notify()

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
                on_event=lambda evt: record_stream_event(evt, "UserStoryAgent"),
            )
            state.stories_draft = stories_draft
            state.stories_evaluation = stories_eval
            state.stories_retries = stories_retries
            state.record_event(
                kind="evaluation",
                author="UserStoryEvaluator",
                title=f"Stage 2 Quality Score: {stories_eval.score}/100",
                details=f"{'PASSED' if stories_eval.passed else 'DEFECTS NOTED'} (Retries: {stories_retries}) | {stories_eval.feedback[:120]}",
                badge="EVALUATION",
                icon="📊",
            )
            notify()

            # HITL Gate 2
            state.stage_2_status = StageStatus.PENDING_REVIEW
            state.status = OverallWorkflowStatus.WAITING_HITL
            state.record_event(
                kind="hitl_gate",
                author="HITLApprovalBroker",
                title="HITL Checkpoint: Stage 2 User Stories Sign-off",
                details="Awaiting human reviewer sign-off",
                badge="HITL GATE",
                icon="⚖️",
            )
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
            state.record_event(
                kind="hitl_gate",
                author="HumanOperator",
                title=f"Human Decision: {verdict_2.action.value.upper()}",
                details=f"Feedback: {verdict_2.feedback or 'Approved deliverable'}",
                badge="HUMAN VERDICT",
                icon="✍️",
            )
            notify()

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
            # Stage 3: Multi-Perspective System Architecture (ParallelAgent: SDLC-03 & SDLC-04)
            # -------------------------------------------------------------
            state.active_stage = "Stage 3: Parallel Architecture & Security (SDLC-03 + SDLC-04)"
            state.stage_3_status = StageStatus.RUNNING
            state.record_event(
                kind="agent_call",
                author="ArchitectureSynthesisParallel",
                title="Stage 3: SDLC-03 & SDLC-04 Parallel Fan-Out",
                details="Executing SolutionArchitectureAgent and SecurityComplianceAgent concurrently",
                badge="PARALLEL FAN-OUT",
                icon="🔀",
            )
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
            state.record_event(
                kind="tool_call",
                author="ArchitectureSynthesisParallel",
                title="RAG Context Ingested",
                details=f"Retrieved {len(env_03.get('rag_evidence', []))} evidence chunks for ledger hold and REST contracts",
                badge="RAG ENVELOPE",
                icon="🔍",
            )
            notify()

            stage_3_prompt = (
                f"### SDLC Stage 3 Input: Solution Architecture & System Design Document\n\n"
                f"{env_03.get('rag_evidence_block', '')}\n\n"
                f"Approved Upstream User Stories:\n"
                f"```markdown\n{state.stories_final}\n```\n\n"
                f"Please synthesize the complete Solution Architecture Document with renderable Mermaid diagrams."
            )

            state.stage_3_status = StageStatus.EVALUATING
            state.log("Stage 3: Running ParallelAgent with Generator-Evaluator loop (Quality Threshold: 90/100)...")
            notify()

            arch_draft, arch_eval, arch_retries = await run_evaluator_loop(
                generator_agent=self.arch_parallel_stage,  # Runs SDLC-03 & SDLC-04 in parallel!
                evaluator_func=self.arch_evaluator.evaluate,
                initial_prompt=stage_3_prompt,
                threshold=self.config.arch_threshold,
                max_retries=self.config.max_eval_retries,
                context={"stories": state.stories_final, "crd": state.crd_final},
                on_event=lambda evt: record_stream_event(evt, "ParallelArchitectureStage"),
            )
            state.arch_draft = arch_draft
            state.arch_evaluation = arch_eval
            state.arch_retries = arch_retries
            state.record_event(
                kind="evaluation",
                author="ArchitectureEvaluator",
                title=f"Stage 3 Quality Score: {arch_eval.score}/100",
                details=f"{'PASSED' if arch_eval.passed else 'DEFECTS NOTED'} (Retries: {arch_retries}) | {arch_eval.feedback[:120]}",
                badge="EVALUATION",
                icon="📊",
            )
            notify()

            # HITL Gate 3
            state.stage_3_status = StageStatus.PENDING_REVIEW
            state.status = OverallWorkflowStatus.WAITING_HITL
            state.record_event(
                kind="hitl_gate",
                author="HITLApprovalBroker",
                title="HITL Checkpoint: Stage 3 Solution Architecture Sign-off",
                details="Awaiting human reviewer sign-off",
                badge="HITL GATE",
                icon="⚖️",
            )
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
            state.record_event(
                kind="hitl_gate",
                author="HumanOperator",
                title=f"Human Decision: {verdict_3.action.value.upper()}",
                details=f"Feedback: {verdict_3.feedback or 'Approved deliverable'}",
                badge="HUMAN VERDICT",
                icon="✍️",
            )
            notify()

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
            state.record_event(
                kind="tool_call",
                author="ArtifactExporter",
                title="Deliverables Exported to Artifact Vault",
                details=f"Created {bundle.zip_path.name} with all markdown deliverables and JSON schemas",
                badge="EXPORT COMPLETE",
                icon="🎉",
            )
            notify()

            return state

        except Exception as e:
            logger.exception(f"SDLC pipeline execution failed: {e}")
            state.status = OverallWorkflowStatus.ERROR
            state.error_message = str(e)
            state.log(f"[ERROR] Pipeline aborted due to unexpected exception: {e}")
            notify()
            return state
