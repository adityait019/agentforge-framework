"""HITLApprovalAgent: Governance gatekeeper for Human-In-The-Loop review of SDLC deliverables."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.events import Event, EventKind
from agentforge.hitl import ApprovalBroker, ApprovalDecision, ApprovalRequest
from agentforge.models.base import Message
from examples.sdlc_agent.configs.settings import HITLMode, SDLCConfig
from examples.sdlc_agent.evaluators.crd_evaluator import EvaluationResult


class HITLDecisionAction(StrEnum):
    """The reviewer's decision at an SDLC stage checkpoint."""

    APPROVE = "approve"
    APPROVE_WITH_EDITS = "approve_with_edits"
    REQUEST_REGENERATION = "request_regeneration"
    REJECT = "reject"
    STOP_WORKFLOW = "stop_workflow"


@dataclass
class CheckpointVerdict:
    """Outcome of a human review checkpoint."""

    action: HITLDecisionAction
    final_content: str
    feedback: str = ""
    reviewer: str = "human_operator"


class HITLApprovalAgent(BaseAgent):
    """Coordinates human review gates across SDLC stages.

    Supports:
    - Broker Mode: Asynchronously pauses and awaits UI/REST decisions via ApprovalBroker.
    - Scripted Mode: Automatically applies queued decisions for CI/test workflows.
    - Console Mode: Interactive terminal prompt for command-line runs.
    - Auto Mode: Automatically approves for autonomous showcases.
    """

    def __init__(
        self,
        name: str = "HITLApprovalAgent",
        description: str = "Coordinates human sign-off, in-line markdown edits, and stage transitions.",
        config: SDLCConfig | None = None,
        broker: ApprovalBroker | None = None,
    ) -> None:
        super().__init__(name=name, description=description)
        self.config = config or SDLCConfig()
        self.broker = broker or ApprovalBroker()
        self._scripted_queue: list[dict[str, Any]] = list(self.config.scripted_decisions)

    async def review_checkpoint(
        self,
        stage_name: str,
        stage_title: str,
        draft_content: str,
        evaluation: EvaluationResult,
        iteration: int = 1,
        session_id: str = "sdlc-session",
    ) -> CheckpointVerdict:
        """Prompt operator (or resolve via broker/scripted) for checkpoint sign-off."""
        # 1. AUTO_APPROVE Mode
        if self.config.hitl_mode == HITLMode.AUTO_APPROVE:
            return CheckpointVerdict(
                action=HITLDecisionAction.APPROVE,
                final_content=draft_content,
                feedback="Auto-approved in autonomous mode.",
            )

        # 2. SCRIPTED Mode
        if self.config.hitl_mode == HITLMode.SCRIPTED:
            if self._scripted_queue:
                entry = self._scripted_queue.pop(0)
                raw_act = entry.get("action", "approve").lower()
                try:
                    act = HITLDecisionAction(raw_act)
                except ValueError:
                    act = HITLDecisionAction.APPROVE
                edited_content = entry.get("edited_content") or draft_content
                feedback = entry.get("feedback", "")
            else:
                act = HITLDecisionAction.APPROVE
                edited_content = draft_content
                feedback = ""

            return CheckpointVerdict(
                action=act,
                final_content=edited_content,
                feedback=feedback,
                reviewer="scripted_reviewer",
            )

        # 3. BROKER Mode (Async for Gradio UI & REST API)
        if self.config.hitl_mode == HITLMode.BROKER:
            req = ApprovalRequest(
                tool=f"checkpoint_{stage_name}",
                description=f"HITL Review Gate: {stage_title}",
                arguments={
                    "stage_name": stage_name,
                    "stage_title": stage_title,
                    "draft_content": draft_content,
                    "evaluation": evaluation.to_dict(),
                    "iteration": iteration,
                    "session_id": session_id,
                },
                agent=self.name,
                user_id="operator",
                session_id=session_id,
                tool_call_id=f"chk_{stage_name}_{iteration}",
            )

            # Wait on broker future without blocking the event loop
            decision: ApprovalDecision = await self.broker._wait(req.id, req)
            edited_args = decision.edited_arguments or {}
            raw_action = str(edited_args.get("action", "")).lower()

            if raw_action == "approve_with_edits":
                action = HITLDecisionAction.APPROVE_WITH_EDITS
                final_content = str(edited_args.get("final_content") or draft_content)
                feedback = str(edited_args.get("feedback") or decision.reason or "Edited by reviewer")
            elif raw_action == "request_regeneration":
                action = HITLDecisionAction.REQUEST_REGENERATION
                final_content = draft_content
                feedback = str(edited_args.get("feedback") or decision.reason or "Regeneration requested")
            elif raw_action == "reject" or not decision.approved:
                action = HITLDecisionAction.REJECT
                final_content = draft_content
                feedback = str(decision.reason or "Rejected by human reviewer")
            else:
                action = HITLDecisionAction.APPROVE
                final_content = draft_content
                feedback = str(decision.reason or "")

            return CheckpointVerdict(
                action=action,
                final_content=final_content,
                feedback=feedback,
                reviewer="human_reviewer",
            )

        # 4. CONSOLE Mode (Interactive Terminal)
        banner = "=" * 74
        print(f"\n{banner}")
        print(f"  [HUMAN-IN-THE-LOOP CHECKPOINT] {stage_title} (Round {iteration})")
        print(f"{banner}")
        print(
            f"  Quality Gate Score: {evaluation.score}/100 {'[PASSED]' if evaluation.passed else '[FAILED]'}"
        )
        if evaluation.defects:
            print(f"  Defects Noted: {', '.join(evaluation.defects)}")
        print("\n  Draft Deliverable Preview (first 10 lines):")
        preview = "\n".join(f"    {line}" for line in draft_content.strip().splitlines()[:10])
        print(preview)
        print("-" * 74)
        print("  Options: [A]pprove | [E]dit | [R]egenerate with Feedback | [X] Reject")

        loop = asyncio.get_event_loop()
        choice = await loop.run_in_executor(None, input, "  Enter decision (A/E/R/X) [default A]: ")
        choice = choice.strip().upper() or "A"

        if choice == "E":
            print("  Enter direct append/edit guidance:")
            tweak = await loop.run_in_executor(None, input, "  > ")
            edited = f"{draft_content}\n\n> **Reviewer Note**: {tweak}"
            return CheckpointVerdict(
                action=HITLDecisionAction.APPROVE_WITH_EDITS,
                final_content=edited,
                feedback=tweak,
            )
        elif choice == "R":
            print("  Enter revision instructions for the agent:")
            fb = await loop.run_in_executor(None, input, "  > ")
            return CheckpointVerdict(
                action=HITLDecisionAction.REQUEST_REGENERATION,
                final_content=draft_content,
                feedback=fb,
            )
        elif choice == "X":
            return CheckpointVerdict(
                action=HITLDecisionAction.REJECT,
                final_content=draft_content,
                feedback="Rejected from terminal console.",
            )

        return CheckpointVerdict(
            action=HITLDecisionAction.APPROVE,
            final_content=draft_content,
            feedback="Approved from terminal console.",
        )

    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        """Default BaseAgent implementation emitting approval status."""
        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant("HITLApprovalAgent ready for governance checkpoint review."),
            is_final=True,
        )
