from dataclasses import dataclass

from agentforge.hitl.requests import ApprovalDecision, InputResponse, PendingRequest
from agentforge.sessions.base import BaseSessionService, Session


@dataclass
class InvocationContext:
    """Everything an agent needs for one run. Created by the Runner.

    Contract: the Runner appends each event the agent yields to `session` *before* resuming the
    agent, so the agent can rebuild the model's view from `session.history()` on every step.

    `resume` is set when continuing a paused run: it maps pending request ids to the human's answer.
    `resume_requests` lists every request that was pending when the run was resumed. The Runner has
    already saved the answers as events (that write is what claims them), so the agent must not.
    """

    app_name: str
    user_id: str
    session: Session
    session_service: BaseSessionService
    resume: dict[str, ApprovalDecision | InputResponse] | None = None
    resume_requests: dict[str, PendingRequest] | None = None
