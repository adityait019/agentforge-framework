"""agentforge: a small, async-first agent framework for Python 3.12+."""
from agentforge.agents.base import BaseAgent
from agentforge.agents.context import InvocationContext
from agentforge.agents.llm_agent import Agent
from agentforge.agents.sub import AgentTool, as_tool
from agentforge.agents.workflow import LoopAgent, ParallelAgent, RouterAgent, SequentialAgent
from agentforge.audit import AuditLog, AuditRecord, InMemoryAuditLog, redact
from agentforge.embeddings import BaseEmbedder, EmbeddingConfig, HashEmbedder
from agentforge.errors import (
    AgentRunError,
    ConfigurationError,
    EmbeddingError,
    LlmError,
    PendingRequestsError,
    agentforgeError,
    SessionConflictError,
    SessionError,
    SkillError,
    SubAgentError,
    TaskTimeoutError,
    ToolDefinitionError,
    UnknownRequestError,
    UnknownTaskError,
)
from agentforge.events import Event, EventKind
from agentforge.hitl import (
    DEFER,
    ApprovalPolicy,
    AskHumanTool,
    InputBroker,
    InputRequest,
    InputResponse,
    PendingRequest,
    console_input,
    find_pending,
    pause_for_human,
)
from agentforge.memory import BaseMemory, InMemoryMemory, MemoryRecord
from agentforge.models import (
    BaseLlm,
    CustomLlm,
    LlmConfig,
    is_reasoning_model,
    Message,
    MockLlm,
    register_provider,
    tool_call,
    tool_calls,
    LlmSettings,
    load_llm_config,
)
from agentforge.runner import Runner, RunResult
from agentforge.sessions import BaseSessionService, InMemorySessionService, Session, SessionSummary
from agentforge.skills import Skill, SkillSet, load_skills
from agentforge.spec import (
    AgentIdentity,
    AgentSpec,
    Capabilities,
    ConfigCheck,
    PrimarySpecialization,
    Specialization,
    check_config,
    load_spec,
)
from agentforge.tasks import (
    ApprovalBroker,
    ApprovalDecision,
    ApprovalRequest,
    InMemoryJobStore,
    Job,
    JobStatus,
    JobStore,
    OutcomeStatus,
    TaskManager,
    TaskOutcome,
    TaskTool,
    auto_approve,
    auto_deny,
    console_approval,
    task,
)
from agentforge.logging import (
    clear_log_context,
    configure_logging,
    get_log_context,
    get_logger,
    log_context,
    set_log_context,
)
from agentforge.tools import BaseTool, FunctionTool, ToolContext, tool
from agentforge.tracing import (
    BaseSpanExporter,
    ConsoleSpanExporter,
    InMemorySpanExporter,
    JsonSpanExporter,
    OpenTelemetryBridge,
    Span,
    SpanEvent,
    SpanKind,
    SpanStatus,
    Tracer,
    current_span,
    current_span_id,
    current_trace_id,
    get_tracer,
    trace,
)

__version__ = "0.8.0"
    
__all__ = [
    "AuditLog", "AuditRecord", "BaseEmbedder", "BaseMemory", "EmbeddingConfig", "EmbeddingError",
    "HashEmbedder", "InMemoryAuditLog", "InMemoryJobStore", "InMemoryMemory", "JobStore",
    "MemoryRecord", "SessionConflictError", "SessionSummary", "redact",
    "Skill", "SkillError", "SkillSet", "load_skills",
    "DEFER", "ApprovalPolicy", "AskHumanTool", "InputBroker", "InputRequest", "InputResponse",
    "PendingRequest", "PendingRequestsError", "UnknownRequestError", "console_input",
    "find_pending", "pause_for_human",
    "ApprovalBroker", "ApprovalDecision", "ApprovalRequest", "Job", "JobStatus", "OutcomeStatus",
    "TaskManager", "TaskOutcome", "TaskTimeoutError", "TaskTool", "UnknownTaskError",
    "auto_approve", "auto_deny", "console_approval", "task",
    "AgentIdentity", "AgentSpec", "Capabilities", "ConfigCheck", "PrimarySpecialization",
    "Specialization", "check_config", "load_spec",
    # Phase 7: sub-agents and workflow agents
    "AgentTool", "as_tool",
    "LoopAgent", "ParallelAgent", "RouterAgent", "SequentialAgent", "SubAgentError",
    # Core
    "Agent", "AgentRunError", "BaseAgent", "BaseLlm", "BaseSessionService", "BaseTool",
    "ConfigurationError", "CustomLlm", "Event", "EventKind", "FunctionTool", "InMemorySessionService",
    "InvocationContext", "LlmConfig", "is_reasoning_model", "LlmError", "Message", "MockLlm", "RunResult", "LlmSettings", "load_llm_config", "Runner",
    "agentforgeError", "Session", "SessionError", "ToolContext", "ToolDefinitionError",
    "register_provider", "tool", "tool_call", "tool_calls",
    # Logging
    "configure_logging", "get_logger", "log_context", "set_log_context", "get_log_context", "clear_log_context",
    # Tracing
    "Tracer", "Span", "SpanKind", "SpanStatus", "SpanEvent", "get_tracer", "current_span",
    "current_trace_id", "current_span_id", "trace", "BaseSpanExporter", "InMemorySpanExporter",
    "ConsoleSpanExporter", "JsonSpanExporter", "OpenTelemetryBridge",
]
