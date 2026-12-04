# API Reference

This document provides a comprehensive technical reference for all public classes, functions, and interfaces in `agentforge-framework` (version `0.8.0`).

---

## 1. Agent Primitives

### `Agent`

Inherits from `BaseAgent`. Orchestrates multi-turn conversational reasoning, tool dispatch, HITL gates, skills, and memory.

#### Signature
```python
class Agent(
    *,
    model: LlmConfig | BaseLlm | str,
    name: str,
    description: str = "",
    instruction: str | Callable[[InvocationContext], str] = "",
    tools: Sequence[ToolLike] = (),
    max_steps: int = 10,
    tool_timeout_sec: float | None = None,
    spec: AgentSpec | None = None,
    approval_handler: ApprovalHandler | None = None,
    approval_policy: ApprovalPolicy | None = None,
    approval_timeout_sec: float | None = 600.0,
    input_handler: InputHandler | None = None,
    input_timeout_sec: float | None = 600.0,
    task_manager: TaskManager | None = None,
    skills: Any = None,
    memory: BaseMemory | None = None,
    auto_recall: int = 0,
    memory_min_score: float = 0.0,
    rerun_idempotent_jobs: bool = True,
)
```

#### Parameters

| Name | Type | Required | Description |
|---|---|---|---|
| `model` | `LlmConfig \| BaseLlm \| str` | Yes | Model configuration, provider string, or adapter instance. |
| `name` | `str` | Yes | Identifier matching regex `^[A-Za-z_][A-Za-z0-9_]*$`. |
| `description` | `str` | No | Description of the agent's specialization and role. |
| `instruction` | `str \| Callable` | No | Static system prompt, or `(ctx: InvocationContext) -> str`. |
| `tools` | `Sequence[ToolLike]` | No | Functions or `BaseTool` objects the model may invoke. |
| `max_steps` | `int` | No | Cap on model turns per user message (default: `10`). |
| `tool_timeout_sec` | `float \| None` | No | Timeout per tool execution attempt. |
| `spec` | `AgentSpec \| None` | No | Standardized Extension Language metadata. |
| `approval_handler` | `ApprovalHandler` | No | Human approver callable (`pause_for_human`, `ApprovalBroker`). |
| `approval_policy` | `ApprovalPolicy` | No | Dynamic policy: `(tool, args, ctx) -> bool \| str`. |
| `input_handler` | `InputHandler` | No | Enables `ask_human` tool and provides user responses. |
| `task_manager` | `TaskManager \| None`| No | Coordinates background execution of async tasks. |
| `skills` | `Any` | No | Path to skill folders or `SkillSet` catalog. |
| `memory` | `BaseMemory \| None` | No | Long-term semantic memory backend. |
| `auto_recall` | `int` | No | Number of top matching memories to inject automatically. |
| `memory_min_score` | `float` | No | Minimum similarity threshold for recalled memories. |

#### Methods

- `run(message: str, *, user_id: str = "default", session_id: str | None = None) -> RunResult`
- `run_sync(message: str, *, user_id: str = "default", session_id: str | None = None) -> RunResult`
- `run_stream(message: str, *, user_id: str = "default", session_id: str | None = None) -> AsyncIterator[Event]`
- `resume(responses: Mapping[str, HumanAnswer], *, session_id: str, user_id: str = "default") -> RunResult`
- `pending(*, session_id: str, user_id: str = "default") -> list[PendingRequest]`
- `validate_config(...) -> ConfigCheck`
- `write_agent_card(path: str | Path, *, minimal: bool = False) -> Path`
- `run_task(task_name: str, arguments: dict[str, Any]) -> TaskOutcome`

#### Example
```python
from agentforge import Agent, load_llm_config

agent = Agent(
    model=load_llm_config(),
    name="analyst",
    instruction="Analyze quarterly earnings reports.",
)
result = agent.run_sync("What was Q3 revenue?")
```

---

## 2. Execution & Lifecycle

### `Runner`

Coordinates session state, single-flight locking, turn execution, audit logs, and pause/resume mechanics.

#### Signature
```python
class Runner(
    agent: BaseAgent,
    *,
    app_name: str = "agentforge",
    session_service: BaseSessionService | None = None,
    validate_config: bool = True,
    audit_log: AuditLog | None = None,
    audit_failure: str = "raise",
)
```

#### Parameters

| Name | Type | Required | Description |
|---|---|---|---|
| `agent` | `BaseAgent` | Yes | The agent instance to execute. |
| `app_name` | `str` | No | Application namespace (default: `"agentforge"`). |
| `session_service` | `BaseSessionService` | No | Storage backend (defaults to `InMemorySessionService`). |
| `validate_config` | `bool` | No | If `True`, validates `spec.config` at startup. |
| `audit_log` | `AuditLog \| None` | No | Audit storage backend (`PostgresAuditLog`, etc.). |
| `audit_failure` | `str` | No | `"raise"` (halt run) or `"log"` (warn and carry on). |

#### Methods

- `run(message: str, *, user_id: str = "default", session_id: str | None = None) -> RunResult`
- `run_stream(message: str, *, user_id: str = "default", session_id: str | None = None) -> AsyncIterator[Event]`
- `resume(responses: Mapping[str, HumanAnswer], *, session_id: str, user_id: str = "default") -> RunResult`
- `pending(*, user_id: str = "default", session_id: str) -> list[PendingRequest]`
- `needs_recovery(*, user_id: str = "default", session_id: str) -> bool`

#### Exceptions
- `AgentRunError`: Model or runtime turn failure.
- `PendingRequestsError`: New message sent to a session currently awaiting human input.
- `SessionConflictError`: Concurrent turn collision on the same session position.

### `Event` & `EventKind`

Point-in-time state transition recorded in session history and yielded during streaming execution.

#### Signature
```python
class Event(BaseModel):
    id: str = Field(default_factory=lambda: new_id("evt_"))
    author: str                              # "user" or agent name
    kind: EventKind                          # Enum value
    message: Message | None = None           # Present for LLM turns
    is_final: bool = False                   # True if last event of turn
    error: str | None = None                 # Error details
    data: dict[str, Any] | None = None       # Structured metadata
    usage: Usage | None = None               # Token usage counts
    timestamp: datetime                      # UTC timestamp
    trace_id: str | None = None
    span_id: str | None = None

    @property
    def text(self) -> str:
        """Returns message content, or thinking_content for THINKING events."""
```

#### `EventKind` Values
- `MESSAGE`: Text content from user or assistant.
- `THINKING`: Chain-of-thought tokens from reasoning models (`o1`, `o3-mini`, `o4`, DeepSeek-R1, Gemini Thinking).
- `TOOL_CALL`: Model turn invoking one or more tools.
- `TOOL_RESULT`: Tool or task output returned to model.
- `APPROVAL_REQUEST`: Tool execution paused awaiting human approval.
- `APPROVAL_DECISION`: Approver's decision on a tool call.
- `INPUT_REQUEST`: Model asking human a question.
- `INPUT_RESPONSE`: Human response to question.
- `SKILL_LOADED`: On-demand skill instruction loaded.
- `SKILL_FILE_READ`: Skill file accessed.
- `MEMORY_SAVED`: Long-term fact saved to memory.
- `MEMORY_RECALLED`: Memories injected into turn context.
- `INTERRUPT`: Execution paused awaiting human action.
- `ERROR`: Unrecoverable runtime or execution error.
- `SUB_AGENT_CALL`: Work delegated to sub-agent.
- `SUB_AGENT_RESULT`: Output returned from sub-agent.

---

## 3. Tool & Task Decorators

### `@tool`

Decorator turning a sync or async function into a `FunctionTool`.

#### Signature
```python
def tool(
    func: Callable | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    requires_human_approval: bool = False,
) -> Callable | FunctionTool
```

#### Example
```python
from agentforge import tool, ToolContext

@tool
def lookup_user(email: str, ctx: ToolContext) -> dict:
    """Find user profile by email address.

    Args:
        email: The customer's email address.
    """
    return {"user_id": "U-1", "email": email, "app": ctx.app_name}
```

### `@task`

Decorator turning a function into an enterprise `TaskTool` with retries, timeouts, and optional background execution.

#### Signature
```python
def task(
    func: Callable | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    estimated_duration_sec: int | None = None,
    is_async: bool | None = None,
    requires_human_approval: bool = False,
    idempotent: bool = False,
    retries: int = 0,
    retry_delay_sec: float = 0.5,
    retry_backoff: float = 2.0,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
    timeout_sec: float | None = None,
) -> Callable | TaskTool
```

#### Exceptions
- `ToolDefinitionError`: Raised if `retries > 0` but `idempotent=False`, or if the name is reserved.

---

## 4. Workflow Agents

### `SequentialAgent`

Runs sub-agents in series; output of step $N$ is input to step $N+1$.

#### Signature
```python
SequentialAgent(
    *,
    name: str,
    agents: Sequence[BaseAgent],
    fail_fast: bool = True,
    description: str = "",
    spec: AgentSpec | None = None,
)
```

### `ParallelAgent`

Runs sub-agents concurrently via `asyncio.gather`; combines outputs via `merge_fn`.

#### Signature
```python
ParallelAgent(
    *,
    name: str,
    agents: Sequence[BaseAgent],
    merge_fn: Callable[[list[str]], str] | None = None,
    fail_fast: bool = True,
    description: str = "",
    spec: AgentSpec | None = None,
)
```

### `LoopAgent`

Runs sub-agent repeatedly until `stop_condition(output, step)` is `True` or `max_iterations` reached.

#### Signature
```python
LoopAgent(
    *,
    name: str,
    agent: BaseAgent,
    stop_condition: Callable[[str, int], bool],
    max_iterations: int = 10,
    description: str = "",
    spec: AgentSpec | None = None,
)
```

### `RouterAgent`

Uses an LLM to triage incoming requests to one sub-agent based on name and description.

#### Signature
```python
RouterAgent(
    *,
    name: str,
    model: LlmConfig | BaseLlm | str,
    agents: Sequence[BaseAgent],
    default_agent: BaseAgent | None = None,
    description: str = "",
    spec: AgentSpec | None = None,
)
```

---

## 5. Sub-Agent Delegation (`as_tool`)

Wraps any `BaseAgent` as a callable tool for an LLM orchestrator.

#### Signature
```python
def as_tool(
    agent: BaseAgent,
    *,
    description: str,
    name: str | None = None,
    input_param: str = "input",
    session_service: BaseSessionService | None = None,
    shared_state: bool = False,
    requires_human_approval: bool = False,
) -> AgentTool
```

---

## 6. Model & Configuration Settings

### `LlmConfig`

Declarative LLM parameters referencing environment variable names with native reasoning model support.

#### Signature
```python
class LlmConfig(BaseModel):
    model: str
    provider: str = "custom_azure"
    api_key_env: str | None = None
    api_base: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    timeout_sec: float | None = 60.0
    extra: dict[str, Any] = Field(default_factory=dict)
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    thinking_budget_tokens: int | None = Field(default=None, gt=0)
    emit_thinking_events: bool = True
```

#### Parameters

| Field | Type | Default | Description |
|---|---|---|---|
| `model` | `str` | *Required* | Model identifier (e.g. `"gpt-4o-mini"`, `"o3-mini"`, `"gemini-2.5-pro"`). |
| `provider` | `str` | `"custom_azure"` | Provider factory (`"custom_azure"`, `"custom_openai"`, `"custom_gemini"`). |
| `api_key_env` | `str \| None` | `None` | Variable NAME containing API key (never the key itself). |
| `api_base` | `str \| None` | `None` | Custom endpoint URL. |
| `temperature` | `float \| None` | `None` | Sampling temperature (automatically enforced to `1` on reasoning models). |
| `max_tokens` | `int \| None` | `None` | Token ceiling (mapped to `max_completion_tokens` on reasoning models). |
| `timeout_sec` | `float \| None` | `60.0` | Per-request HTTP timeout. |
| `extra` | `dict[str, Any]` | `{}` | Passed through to provider payload. |
| `reasoning_effort` | `Literal["low", "medium", "high"] \| None` | `None` | OpenAI o-series token effort level. |
| `thinking_budget_tokens` | `int \| None` | `None` | Reasoning token budget for Gemini Thinking / Anthropic. |
| `emit_thinking_events` | `bool` | `True` | Whether to yield `EventKind.THINKING` events during streaming turns. |

### `is_reasoning_model`

Heuristic helper to check if a model natively produces reasoning tokens.

#### Signature
```python
def is_reasoning_model(model_name: str) -> bool
```

Matches prefixes: `"o1"`, `"o3"`, `"o4"`, `"deepseek-r1"`, `"gemini-2.0-flash-thinking"`, `"gemini-2.5"`.

### `Message`

Provider-neutral conversation message model.

#### Signature
```python
class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None
    thinking_content: str | None = None
```

#### Factory Methods
- `Message.system(text: str) -> Message`
- `Message.user(text: str) -> Message`
- `Message.assistant(text: str | None = None, tool_calls: Sequence[ToolCall] = (), thinking_content: str | None = None) -> Message`
- `Message.tool_result(call: ToolCall, content: str) -> Message`

> **Note**: `thinking_content` is captured per-turn and emitted via `EventKind.THINKING`. It is never stored in session history and never re-sent to the model.

### `load_llm_config`

Loads and validates settings from `.env` or system environment for Azure OpenAI or Google Gemini.

#### Signature
```python
def load_llm_config(*, purpose: Literal["chat", "eval"] = "chat") -> LlmConfig
```

---

## 7. Storage & Memory

### `PostgresDatabase`

Database connection pool and migration runner.

#### Methods
- `connect(dsn: str, min_size: int = 1, max_size: int = 10) -> PostgresDatabase`
- `migrate(dimensions: int | None = None) -> None`
- `close() -> None`

### `PgVectorMemory`

Vector memory store backed by PostgreSQL `pgvector`.

#### Signature
```python
@classmethod
async def create(
    cls,
    db: PostgresDatabase,
    embedder: BaseEmbedder,
    table_name: str = "agentforge_memories",
) -> PgVectorMemory
```

---

## 8. Server & API

### `create_app`

Creates a fully configured FastAPI application.

#### Signature
```python
def create_app(
    runner: Runner,
    *,
    auth: Authenticator,
    config: ServerConfig | None = None,
    closers: Sequence[Callable[[], Any]] = (),
) -> FastAPI
```

### `serve` & `serve_async`

Runs the FastAPI application using Uvicorn.

#### Signatures
```python
def serve(app: FastAPI, host: str = "127.0.0.1", port: int = 8000) -> None
async def serve_async(app: FastAPI, host: str = "127.0.0.1", port: int = 8000) -> None
```

---

## 9. Logging & Distributed Tracing

### `configure_logging`

One-line configuration for structured JSON or colored console output with secret redaction and contextvars injection.

#### Signature
```python
def configure_logging(
    level: int | str = logging.INFO,
    *,
    fmt: Literal["console", "json"] = "console",
    stream: Any = None,
    redact_secrets: bool = True,
) -> None
```

### `log_context`

Context manager and scope helper managing asynchronous correlation tags (`session_id`, `user_id`, `agent_name`, `trace_id`, `span_id`).

#### Signature
```python
@contextmanager
def log_context(
    *,
    session_id: str | None = None,
    user_id: str | None = None,
    agent_name: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
) -> Generator[None, None, None]
```

### `Tracer`

Context-propagating distributed tracer aligned with OpenTelemetry GenAI Semantic Conventions.

#### Methods
- `span(name: str, *, kind: SpanKind = SpanKind.INTERNAL, parent: Span | str | None = None, trace_id: str | None = None, attributes: dict[str, Any] | None = None) -> _SpanContextManager`
- `add_exporter(exporter: BaseSpanExporter) -> None`
- `remove_exporter(exporter: BaseSpanExporter) -> None`
- `clear_exporters() -> None`

### `Span`

Core unit of execution capturing timings, attributes, events, and exceptions with automatic secret redaction.

#### Methods
- `set_attribute(key: str, value: Any) -> Span`
- `set_attributes(attributes: dict[str, Any]) -> Span`
- `add_event(name: str, attributes: dict[str, Any] | None = None) -> Span`
- `record_exception(exc: BaseException, escaped: bool = True) -> Span`
- `to_traceparent() -> str`: Formats span as W3C Traceparent header.
- `from_traceparent(traceparent: str | None) -> tuple[str | None, str | None, bool]`: Parses W3C header.
- `to_dict() -> dict[str, Any]`: OpenTelemetry-compatible JSON dictionary.

### `SpanKind`
Enum values: `INTERNAL`, `SERVER`, `CLIENT`, `AGENT`, `LLM`, `TOOL`, `WORKFLOW`, `HITL`.

### Exporters
- `ConsoleSpanExporter(stream: Any = None, logger: logging.Logger | None = None)`
- `InMemorySpanExporter(max_spans: int = 10000)`
- `JsonSpanExporter(filepath_or_stream: Any = None)`
- `OpenTelemetryBridge(otel_tracer: Any = None)`: Bridges spans to OpenTelemetry TracerProvider if installed.

