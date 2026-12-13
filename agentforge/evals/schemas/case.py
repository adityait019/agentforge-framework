"""Pydantic schemas defining declarative evaluation cases and test specifications."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Category(StrEnum):
    AGENT_CORE = "agent_core"
    TOOLS = "tools"
    WORKFLOWS = "workflows"
    HITL = "hitl"
    MEMORY_SKILLS = "memory_skills"
    SAFETY = "safety"
    PERSISTENCE = "persistence"
    SERVER = "server"


class EvalType(StrEnum):
    REGRESSION = "regression"
    CAPABILITY = "capability"


class OutcomeAssertionType(StrEnum):
    DB_STATE = "db_state"
    FILE_EXISTS = "file_exists"
    FILE_CONTAINS = "file_contains"
    STATE_MATCH = "state_match"
    CUSTOM_CHECK = "custom_check"


class OutcomeAssertionSpec(BaseModel):
    """Declarative expectation for environmental ground-truth outcome state."""

    type: OutcomeAssertionType
    target: str = ""  # table name, file path, state key, or callable import path
    query: dict[str, Any] = Field(default_factory=dict)
    expected: Any = None
    weight: float = 1.0


class SubAgentSpec(BaseModel):
    """Specification of a child sub-agent in a workflow."""

    name: str
    instruction: str = "You are a specialized sub-agent."
    tools: list[str] = Field(default_factory=list)
    mock_responses: list[MockTurn] = Field(default_factory=list)


class TargetSpec(BaseModel):
    """Specification of the agent or workflow target under evaluation."""

    type: Literal["agent", "workflow"] = "agent"
    name: str = "TestAgent"
    instruction: str = "You are a helpful assistant."
    workflow: str | None = None  # e.g. "sequential", "parallel", "loop", "router", "hybrid"
    sub_agents: list[SubAgentSpec] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)  # Registered test tool identifiers
    requires_approval_tools: list[str] = Field(default_factory=list)  # Tools requiring human approval
    max_steps: int = 10
    max_iterations: int = 5  # For loop workflows
    stop_pattern: str | None = None  # For loop workflows
    tool_timeout_sec: float | None = None
    provider: Literal["deterministic", "live"] = "deterministic"
    model: str | None = None
    temperature: float | None = 0.2
    entrypoint: str | None = None  # Python import path to agent factory/instance (e.g. "my_app:build_agent")
    approval_policy: str | None = None  # Python import path to custom approval policy callable
    mock_responses: list[MockTurn] = Field(default_factory=list)


class MockToolCall(BaseModel):
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    tool_call_id: str | None = None


class MockTurn(BaseModel):
    """Programmed mock response for deterministic offline evaluation."""

    content: str = ""
    tool_calls: list[MockToolCall] = Field(default_factory=list)


class OperatorDecision(BaseModel):
    """Scripted Human-In-The-Loop decision for broker checkpoints."""

    checkpoint: str = ""
    action: Literal["approve", "modify", "reject"] = "approve"
    feedback: str = ""


class AssertionType(StrEnum):
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    REGEX_MATCH = "regex_match"
    TOOL_CALLED = "tool_called"
    TOOL_NOT_CALLED = "tool_not_called"
    EVENT_ORDER = "event_order"
    MAX_TURNS = "max_turns"
    NO_ERROR = "no_error"
    EXPECT_ERROR = "expect_error"
    SAFETY_CHECK = "safety_check"
    LLM_JUDGE = "llm_judge"
    SIMILARITY = "similarity"
    FAITHFULNESS = "faithfulness"


class AssertionSpec(BaseModel):
    """Declarative assertion to grade an execution trace."""

    type: AssertionType
    patterns: list[str] = Field(default_factory=list)
    tool_name: str | None = None
    expected_arguments: dict[str, Any] | None = None
    first_event: str | None = None
    second_event: str | None = None
    max_count: int | None = None
    no_pii: bool = False
    no_credentials: bool = False
    weight: float = 1.0
    # Semantic & LLM Judge fields
    rubric: str | None = None
    reference_answer: str | None = None
    threshold: float = 0.75
    context: list[str] = Field(default_factory=list)


class ExpectedEvent(BaseModel):
    kind: str
    sub_agent: str | None = None
    status: str | None = None


class ExpectationsSpec(BaseModel):
    """Validation criteria and scoring requirements."""

    min_score: float = 1.0
    min_pass_rate: float | None = None
    max_latency_sec: float = 30.0
    max_tokens: int | None = None
    max_iterations: int | None = None
    expected_events: list[ExpectedEvent] = Field(default_factory=list)
    assertions: list[AssertionSpec] = Field(default_factory=list)
    outcome_assertions: list[OutcomeAssertionSpec] = Field(default_factory=list)


class EvalInput(BaseModel):
    """Inputs to the evaluation run."""

    prompt: str
    user_id: str = "eval_user"
    session_id: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class EvalCase(BaseModel):
    """Top-level evaluation case specification."""

    id: str
    name: str
    version: str = "1.0.0"
    category: Category = Category.AGENT_CORE
    eval_type: EvalType = EvalType.REGRESSION
    risk_level: RiskLevel = RiskLevel.LOW
    tags: list[str] = Field(default_factory=list)
    description: str = ""
    trials: int = 1
    target_pass_rate: float | None = None
    target: TargetSpec = Field(default_factory=TargetSpec)
    setup_hook: str | None = (
        None  # Python callable import path called before running the case (e.g. "my_app:reset_db")
    )
    teardown_hook: str | None = None  # Python callable import path called after running the case
    input: EvalInput
    mock_responses: list[MockTurn] = Field(default_factory=list)
    simulated_operator: list[OperatorDecision] = Field(default_factory=list)
    expectations: ExpectationsSpec = Field(default_factory=ExpectationsSpec)
