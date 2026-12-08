"""TaskExecutor: the one place task policy lives (validate -> approve -> run or start a job)."""

import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from agentforge.errors import ConfigurationError
from agentforge.hitl.requests import ApprovalDecision
from agentforge.tasks.jobs import TaskManager
from agentforge.tasks.task_tool import TaskTool
from agentforge.tools.base import ToolContext
from agentforge.tools.function_tool import serialize_result


class OutcomeStatus(StrEnum):
    COMPLETED = "completed"  # ran to the end; `value` holds the result
    STARTED = "started"  # background job created; `job_id` identifies it
    DENIED = "denied"  # a human (or policy) refused; the task did not run


@dataclass
class TaskOutcome:
    task: str
    status: OutcomeStatus
    value: Any = None
    job_id: str | None = None
    attempts: int | None = None
    decision: ApprovalDecision | None = None

    @property
    def error(self) -> str | None:
        if self.status is OutcomeStatus.DENIED:
            reason = (self.decision.reason if self.decision else None) or "no reason given"
            return f"Task {self.task!r} was not approved ({reason})."
        return None

    @property
    def content(self) -> str:
        """Text the model sees as the tool result."""
        if self.status is OutcomeStatus.DENIED:
            return f"Error: {self.error} It was NOT executed. Do not retry it; tell the user."
        if self.status is OutcomeStatus.STARTED:
            return json.dumps(
                {
                    "job_id": self.job_id,
                    "task": self.task,
                    "status": "started",
                    "note": "Running in the background. Use get_task_status with this job_id.",
                }
            )
        return serialize_result(self.value)

    def event_data(self) -> dict[str, Any]:
        data: dict[str, Any] = {"task": self.task, "status": self.status.value}
        if self.job_id:
            data["job_id"] = self.job_id
        if self.attempts:
            data["attempts"] = self.attempts
        return data


class TaskExecutor:
    """Runs an already-authorized task: as a background job if `is_async`, else with retries and
    timeouts. Approval is decided earlier, by the agent's HumanGate."""

    def __init__(self, *, manager: TaskManager | None = None) -> None:
        self.manager = manager

    async def execute(
        self,
        task: TaskTool,
        arguments: dict[str, Any],
        ctx: ToolContext,
        *,
        default_timeout: float | None = None,
    ) -> TaskOutcome:
        """Raises pydantic.ValidationError for bad arguments, or the task's own exception if it
        fails after its retries."""
        task.validate_arguments(arguments)
        if task.is_async:
            if self.manager is None:
                raise ConfigurationError(f"Task {task.name!r} is async but no TaskManager is configured.")
            job = await self.manager.asubmit(task, arguments, ctx)
            return TaskOutcome(task.name, OutcomeStatus.STARTED, job_id=job.id)

        value = await task.run_attempts(arguments, ctx, default_timeout=default_timeout)
        return TaskOutcome(
            task.name, OutcomeStatus.COMPLETED, value=value, attempts=int(ctx.extras.get("attempts", 1))
        )
