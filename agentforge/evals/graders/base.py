"""Base grader interface for evaluation assertions and score scoring."""

from __future__ import annotations

from abc import ABC, abstractmethod

from agentforge.evals.schemas.case import EvalCase
from agentforge.evals.schemas.result import GraderVerdict
from agentforge.evals.schemas.trace import ExecutionTrace


class BaseGrader(ABC):
    """Abstract interface implemented by all evaluation graders."""

    name: str = "BaseGrader"

    @abstractmethod
    async def grade(self, case: EvalCase, trace: ExecutionTrace) -> GraderVerdict:
        """Evaluate an execution trace against the case specifications."""
        ...
