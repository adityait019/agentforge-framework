"""ApprovalAgent: Human-In-The-Loop gatekeeper, dynamic agent selector, and feedback loop coordinator."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.agents.sub import _child_app, _child_session_id
from agentforge.agents.workflow import _emit, _make_emit_event, _run_child
from agentforge.events import Event, EventKind
from agentforge.hitl import ApprovalBroker, ApprovalDecision, ApprovalRequest
from agentforge.models.base import Message
from examples.hybrid_hitl_workflow.configs.settings import HITLMode, WorkflowConfig


class ApprovalAction(str, Enum):
    """The human operator's verdict at a checkpoint."""
    APPROVE = "approve"
    MODIFY = "modify"
    REJECT = "reject"


@dataclass
class CheckpointDecision:
    """Represents a human or scripted decision at a workflow checkpoint."""
    action: ApprovalAction
    feedback: str = ""
    suggested_next_agent: str = ""
    reason: str = ""


# Dynamic agent transition policy table
RECOMMENDATION_POLICY: dict[str, tuple[str, str]] = {
    "PlannerAgent": (
        "ParallelResearchAgent",
        "Strategic plan approved; ready to dispatch concurrent market and technical research.",
    ),
    "ResearchAgent": (
        "WriterAgent",
        "Research dossier approved; ready to synthesize insights into an executive draft.",
    ),
    "ResearchAgent_Market": (
        "ResearchAgent_Tech",
        "Market analysis completed; pairing with technical research stream.",
    ),
    "ParallelResearchAgent": (
        "WriterAgent",
        "Merged parallel research streams validated; ready to author the draft.",
    ),
    "WriterAgent": (
        "ReviewerAgent",
        "Content draft approved; ready for editorial audit and factual consistency review.",
    ),
    "ReviewerAgent": (
        "FinalDelivery",
        "Quality audit passed; article certified for publication and delivery.",
    ),
}


class ApprovalAgent(BaseAgent):
    """Acts as the Human-In-The-Loop (HITL) gatekeeper around agent executions.

    Key Capabilities:
    1. Checkpoint Inspection: Presents candidate output clearly to the human operator.
    2. Dynamic Next-Agent Recommendation: Suggests the optimal downstream specialist with reasoning.
    3. Action Handling:
       - Approve: Validates the output and advances to the recommended agent.
       - Modify: Enters an iterative loop feeding feedback back to the agent.
       - Reject: Discards current output and triggers re-generation.
    """

    def __init__(
        self,
        name: str = "ApprovalAgent",
        description: str = "HITL gatekeeper managing approvals, modifications, and dynamic routing.",
        config: WorkflowConfig | None = None,
        broker: ApprovalBroker | None = None,
    ) -> None:
        super().__init__(name=name, description=description)
        self.config = config or WorkflowConfig()
        self.broker = broker or ApprovalBroker()
        self._scripted_queue: list[dict[str, Any]] = list(self.config.scripted_decisions)

    def suggest_next_agent(self, step_name: str) -> tuple[str, str]:
        """Determine recommended next agent and rationale based on workflow policy."""
        return RECOMMENDATION_POLICY.get(
            step_name,
            ("ReviewerAgent", f"Proceeding to verification after {step_name}."),
        )

    async def prompt_human(
        self,
        step_name: str,
        output_text: str,
        iteration: int = 1,
    ) -> CheckpointDecision:
        """Prompt operator (or consume scripted queue) for checkpoint verdict."""
        suggested_agent, reason = self.suggest_next_agent(step_name)

        if self.config.hitl_mode == HITLMode.SCRIPTED:
            # Scripted automated mode
            if self._scripted_queue:
                entry = self._scripted_queue.pop(0)
                raw_act = entry.get("action", "approve").lower()
                act = ApprovalAction(raw_act)
                fb = entry.get("feedback", "")
            else:
                # Default scripted behavior is auto-approval
                act = ApprovalAction.APPROVE
                fb = ""

            print(f"\n[HITL Checkpoint] {step_name} (Scripted Mode)")
            print(f"  Recommended Next Agent: {suggested_agent} ({reason})")
            print(f"  Decision applied       : {act.value.upper()} (Feedback: {fb or 'None'})\n")
            return CheckpointDecision(
                action=act,
                feedback=fb,
                suggested_next_agent=suggested_agent,
                reason=reason,
            )

        if self.config.hitl_mode == HITLMode.BROKER:
            # Async broker mode for external UI and REST API integration
            req = ApprovalRequest(
                tool=f"checkpoint_{step_name}",
                description=f"Review output from {step_name}",
                arguments={
                    "step_name": step_name,
                    "output": output_text,
                    "iteration": iteration,
                    "suggested_next_agent": suggested_agent,
                    "reason": reason,
                },
                agent=self.name,
                user_id="operator",
                session_id="hitl-session",
                tool_call_id=f"chk_{step_name}_{iteration}",
            )
            decision: ApprovalDecision = await self.broker._wait(req.id, req)
            if decision.edited_arguments and decision.edited_arguments.get("action") == "modify":
                action = ApprovalAction.MODIFY
                fb = str(decision.edited_arguments.get("feedback") or decision.reason or "")
            elif decision.approved:
                action = ApprovalAction.APPROVE
                fb = decision.reason or ""
            else:
                action = ApprovalAction.REJECT
                fb = decision.reason or "Rejected by operator"

            return CheckpointDecision(
                action=action,
                feedback=fb,
                suggested_next_agent=suggested_agent,
                reason=reason,
            )

        # Interactive terminal console mode
        banner = "=" * 70
        print(f"\n{banner}")
        print(f"  [HITL CHECKPOINT] {step_name} (Round {iteration})")
        print(f"{banner}")
        print("  Current Agent Output Preview:")
        preview_lines = output_text.strip().split("\n")
        display_preview = "\n".join(f"    {line}" for line in preview_lines[:12])
        if len(preview_lines) > 12:
            display_preview += f"\n    ... [{len(preview_lines) - 12} more lines]"
        print(display_preview)
        print("-" * 70)
        print(f"  [SUGGESTION] Recommended Next Agent : {suggested_agent}")
        print(f"  [RATIONALE]  Reason                 : {reason}")
        print("-" * 70)
        print("  Available Actions:")
        print("    [A] Approve  - Sign off and proceed to recommended agent")
        print("    [M] Modify   - Request revisions with specific feedback (triggers loop)")
        print("    [R] Reject   - Discard output and regenerate")
        print(f"{banner}")

        while True:
            choice = (await asyncio.to_thread(input, "  Enter decision [A / M / R] (default: A): ")).strip().lower()
            if not choice or choice in ("a", "approve", "yes", "y"):
                print("  [OK] Output approved. Proceeding to next agent...")
                return CheckpointDecision(
                    action=ApprovalAction.APPROVE,
                    feedback="",
                    suggested_next_agent=suggested_agent,
                    reason=reason,
                )
            if choice in ("m", "modify"):
                feedback = (await asyncio.to_thread(input, "  Provide revision feedback: ")).strip()
                print(f"  [LOOP] Revision requested: '{feedback}'. Looping back to agent...")
                return CheckpointDecision(
                    action=ApprovalAction.MODIFY,
                    feedback=feedback,
                    suggested_next_agent=step_name,
                    reason=f"Human requested modifications: {feedback}",
                )
            if choice in ("r", "reject"):
                reason_rej = (await asyncio.to_thread(input, "  Rejection reason: ")).strip()
                print(f"  [REJECT] Output rejected: '{reason_rej}'. Triggering regeneration...")
                return CheckpointDecision(
                    action=ApprovalAction.REJECT,
                    feedback=reason_rej,
                    suggested_next_agent=step_name,
                    reason=reason_rej or "Rejected by operator",
                )
            print("  [!] Invalid option. Please enter 'A', 'M', or 'R'.")

    async def run_with_hitl_loop(
        self,
        agent: BaseAgent,
        initial_input: str,
        ctx: InvocationContext,
        step_label: str = "",
    ) -> tuple[str, CheckpointDecision]:
        """Execute child agent and enforce Human-In-The-Loop approval and modification loops.

        If user specifies MODIFY, loops calling agent with prior output + feedback.
        Returns final approved output and checkpoint decision.
        """
        step_name = step_label or agent.name
        current_input = initial_input
        last_output = ""
        max_iter = self.config.max_loop_iterations

        for iteration in range(1, max_iter + 1):
            # Run sub-agent in its isolated child session
            last_output, _ = await _run_child(
                parent_ctx=ctx,
                child_agent=agent,
                message=current_input,
                step=f"{step_name}_iter_{iteration}",
            )

            # Checkpoint with human operator
            decision = await self.prompt_human(step_name, last_output, iteration=iteration)

            if decision.action == ApprovalAction.APPROVE:
                return last_output, decision

            if decision.action == ApprovalAction.MODIFY:
                # Feedback loop: augment input with previous output + revision instructions
                current_input = (
                    f"Previous Output:\n{last_output}\n\n"
                    f"Human Modification Feedback:\n{decision.feedback}\n\n"
                    "Please revise the content to strictly incorporate this feedback."
                )
                continue

            if decision.action == ApprovalAction.REJECT:
                # Regeneration loop: ask agent to re-attempt with explicit guidance
                current_input = (
                    f"Prior attempt was rejected with reason: {decision.feedback}.\n"
                    f"Original objective: {initial_input}\n"
                    "Please regenerate a completely fresh approach addressing the rejection."
                )
                continue

        # If loop cap exceeded, proceed with warning
        print(f"  [!] Maximum modification iterations ({max_iter}) reached. Auto-advancing with latest draft.")
        sugg, rsn = self.suggest_next_agent(step_name)
        return last_output, CheckpointDecision(
            action=ApprovalAction.APPROVE,
            feedback="Cap reached; auto-approved.",
            suggested_next_agent=sugg,
            reason=rsn,
        )

    @property
    def scripted_queue(self) -> list[dict[str, Any]]:
        return self._scripted_queue

    def set_scripted_decisions(self, decisions: list[dict[str, Any]]) -> None:
        """Inject scripted decisions for automated tests or demonstrations."""
        self._scripted_queue = list(decisions)

    async def run_async(self, ctx: InvocationContext) -> AsyncIterator[Event]:
        """Default BaseAgent implementation emitting approval status."""
        yield Event(
            author=self.name,
            kind=EventKind.MESSAGE,
            message=Message.assistant("ApprovalAgent ready for HITL coordination."),
            is_final=True,
        )
