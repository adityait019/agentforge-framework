# Framework Analysis: agentforge-framework

This document provides a comprehensive architectural and codebase analysis of `agentforge-framework` (package name `agentforge`, version `0.7.2`). It serves as the analytical foundation for the developer documentation portal.

---

## 1. High-Level Architecture Summary

`agentforge` is a small, modular, **async-first agent framework** designed for Python 3.12+. It provides a complete, deterministic, and auditable runtime for building autonomous LLM agents, deterministic workflow pipelines, human-in-the-loop (HITL) gates, tool-augmented systems, persistent sessions, long-term semantic memory, and HTTP/WebSocket microservices.

### Architectural Pillars

1. **Async-First Execution Engine**: Built natively around Python's `asyncio` and `AsyncIterator[Event]`. Every turn is processed as an asynchronous stream of discrete, typed events.
2. **Deterministic Agent Runtime (`Runner`)**: The `Runner` orchestrates the lifecycle of sessions, validates declared configurations, enforces single-flight concurrency per session, drives agent execution, records events into session stores, and writes append-only audit trails.
3. **Dual Agent Paradigms**:
   - **Autonomous LLM Agents (`Agent`)**: Conversational loop that calls the LLM, parses tool calls, runs tools concurrently, handles HITL gates and background tasks, and emits events until a final response is reached.
   - **Deterministic Workflow Agents (`SequentialAgent`, `ParallelAgent`, `LoopAgent`, `RouterAgent`)**: Code-driven orchestration graphs that execute sub-agents with strict control flow, isolated session namespacing, and no LLM overhead (except `RouterAgent` triage).
4. **Sub-Agent Isolation & Composition**: Sub-agents can be encapsulated as tools using `AgentTool` (`as_tool`) or orchestrated within workflows. Each invocation runs in a namespaced child session (`{parent_session_id}:child:{child_agent_name}:{step_index}`) ensuring conversation context isolation while retaining full auditability.
5. **Human-in-the-Loop (HITL) System**: Supports interactive approvals, inline editing of tool parameters, questions to humans (`AskHumanTool`), and zero-resource pause-and-resume semantics (`pause_for_human` / `Runner.resume()`).
6. **Pluggable Persistence & Memory**: Abstract interfaces with in-memory defaults, plus production-ready PostgreSQL (sessions, jobs, immutable audit log, vector search via `pgvector`) and Redis (high-throughput session caching) backends.
7. **Production API Server**: Built-in FastAPI application factory (`create_app`) and server runner (`serve`, `serve_async`) supporting token-based authentication (`ApiKeyAuth`), REST endpoints, Server-Sent Events (SSE), full-duplex WebSockets, rate limiting, and graceful shutdown.
8. **SEL (Standardized Extension Language) Metadata**: Deep integration with SEL Agent specifications (`AgentSpec`, `AgentIdentity`, `Specialization`, `Capabilities`, `Config`). Agents can validate environment configurations fail-fast and auto-generate `agent_card.json` alongside task input/output JSON schemas.

```mermaid
flowchart TD
    Client[Client / REST / WebSocket] --> Server[FastAPI Server Layer]
    Server --> Runner[Runner Lifecycle Manager]
    Runner --> SessionStore[(Session Service\nInMemory / Redis / Postgres)]
    Runner --> AuditStore[(Audit Log\nInMemory / Postgres)]
    Runner --> BaseAgent[BaseAgent Runtime]
    
    subgraph Agent Runtime
        BaseAgent --> LLMAgent[Agent - Autonomous LLM]
        BaseAgent --> Workflows[Workflow Agents\nSequential / Parallel / Loop / Router]
        
        LLMAgent --> ModelAdapter[Model Adapters\nCustomLlm Direct HTTP / MockLlm]
        LLMAgent --> Tools[Tool Registry & Execution]
        LLMAgent --> HITL[Human-in-the-Loop Gate]
        LLMAgent --> Skills[On-Demand Skills Catalog]
        LLMAgent --> Memory[Semantic Memory System]
        LLMAgent --> Tasks[TaskManager & JobStore]
        
        Workflows --> SubAgents[Sub-Agent Namespaced Sessions]
    end
```

---

## 2. Core Modules Discovered

| Package / Module | Responsibility | Primary Classes / Functions |
|---|---|---|
| `agentforge` | Package root, top-level exports, version metadata. | `Agent`, `Runner`, `tool`, `task`, `as_tool`, `load_skills`, `Event`, `LlmConfig`. |
| `agentforge.agents.base` | Abstract foundation for all agents; provides convenience wrappers (`run`, `run_sync`, `run_stream`), SEL card export, and config validation. | `BaseAgent` |
| `agentforge.agents.llm_agent` | Autonomous ReAct-style LLM agent with tool dispatch, HITL gating, background job dispatch, skills, and memory integration. | `Agent` |
| `agentforge.agents.workflow` | Deterministic multi-agent pipeline orchestrators. | `SequentialAgent`, `ParallelAgent`, `LoopAgent`, `RouterAgent` |
| `agentforge.agents.sub` | Tool adapter for embedding agents inside other agents with isolated child sessions. | `AgentTool`, `as_tool` |
| `agentforge.agents.context` | Runtime execution context passed to agent loops and tool calls. | `InvocationContext` |
| `agentforge.runner` | Orchestrator of sessions, events, turn execution, audit logging, and pause/resume logic. | `Runner`, `RunResult` |
| `agentforge.events` | Typed event definitions representing agent stream emissions and session history items. | `Event`, `EventKind` |
| `agentforge.tools.base` | Abstract base class for executable tools. | `BaseTool`, `ToolContext` |
| `agentforge.tools.function_tool` | Reflection and schema generator turning Python callables into LLM-compatible tools. | `FunctionTool`, `tool`, `serialize_result` |
| `agentforge.tasks.task_tool` | High-level tool with SEL metadata, timeouts, retries, and background async execution flags. | `TaskTool`, `task` |
| `agentforge.tasks.jobs` | Background task lifecycle manager, leases, and persistence interfaces. | `Job`, `JobStatus`, `TaskManager`, `JobStore`, `InMemoryJobStore` |
| `agentforge.tasks.executor` | Retry logic with exponential backoff and timeout enforcement for tasks. | `TaskExecutor`, `TaskOutcome`, `OutcomeStatus` |
| `agentforge.tasks.approval` | Standalone approval decision structures. | `ApprovalRequest`, `ApprovalDecision` |
| `agentforge.hitl` | Human-in-the-loop primitives: approval policies, interactive brokers, pause-and-resume. | `HumanGate`, `AskHumanTool`, `ApprovalBroker`, `InputBroker`, `pause_for_human`, `auto_approve`, `auto_deny` |
| `agentforge.skills` | Dynamic directory-based prompt instruction and reference file loader with SHA-256 auditing. | `Skill`, `SkillSet`, `load_skills`, `make_skill_tools` |
| `agentforge.memory` | User-scoped long-term semantic memory storage with cosine similarity search. | `BaseMemory`, `InMemoryMemory`, `MemoryRecord`, `make_memory_tools` |
| `agentforge.models.base` | LLM abstraction layer, request/response models, tool definitions, token usage. | `BaseLlm`, `LlmRequest`, `LlmResponse`, `Message`, `ToolCall`, `ToolSpec`, `Usage` |
| `agentforge.models.config` | Declarative model configuration holding secret *names*, never raw keys. | `LlmConfig`, `register_provider` |
| `agentforge.models.settings` | Environment / `.env` loader for native LLM providers (Azure OpenAI, Gemini). | `LlmSettings`, `load_llm_config` |
| `agentforge.models.custom_adapter` | Native HTTP adapter (`CustomLlm`) for direct REST calls to Azure OpenAI, Gemini, and OpenAI; no LiteLLM dependency. | `CustomLlm`, `register_custom_providers` |
| `agentforge.models.litellm_adapter`| Legacy/optional fallback adapter (LiteLLM is not installed by default). | `LiteLlm` |
| `agentforge.models.mock` | Mock LLM producing deterministic canned responses or tool calls for testing. | `MockLlm`, `tool_call`, `tool_calls` |
| `agentforge.embeddings` | Embedding generation abstraction with multiple backends. | `BaseEmbedder`, `EmbeddingConfig`, `HashEmbedder`, `OllamaEmbedder`, `SentenceTransformersEmbedder`, `LiteLlmEmbedder` |
| `agentforge.sessions` | Session model, history management, and storage interface. | `Session`, `SessionSummary`, `BaseSessionService`, `InMemorySessionService` |
| `agentforge.storage.redis_sessions` | Redis-backed session store with configurable TTL. | `RedisSessionService` |
| `agentforge.storage.postgres` | Enterprise PostgreSQL persistence: sessions, jobs, pgvector memory, and immutable audit logs. | `PostgresDatabase`, `PostgresSessionService`, `PostgresJobStore`, `PostgresAuditLog`, `PgVectorMemory` |
| `agentforge.audit` | Redaction and audit logging contract for tracking agent actions. | `AuditLog`, `AuditRecord`, `InMemoryAuditLog`, `redact`, `summarize` |
| `agentforge.spec` | SEL Agent metadata schema parsing, validation, and card generation. | `AgentSpec`, `AgentIdentity`, `Specialization`, `Capabilities`, `Config`, `build_card`, `write_card`, `check_config` |
| `agentforge.server` | Production-ready FastAPI web server layer with auth, rate limiting, and WebSocket support. | `create_app`, `serve`, `serve_async`, `ApiKeyAuth`, `DevAuth`, `ServerConfig` |
| `agentforge.errors` | Structured exception hierarchy. | `agentforgeError`, `ConfigurationError`, `AgentRunError`, `PendingRequestsError`, etc. |

---

## 3. Dependency Graph

```mermaid
graph TD
    subgraph External Dependencies
        HTTPX[httpx >= 0.27]
        PYDANTIC[pydantic >= 2.7]
        PYD_SETTINGS[pydantic-settings >= 2.0]
        MCP[mcp >= 2.3.0]
        ASYNCPG[(asyncpg - optional)]
        REDIS[(redis-py - optional)]
        FASTAPI[fastapi / uvicorn - optional]
        SENTENCE_TRANS[sentence-transformers - optional]
    end

    subgraph Core Layer
        ERRORS[agentforge.errors]
        IDS[agentforge._ids]
        MODELS_BASE[agentforge.models.base]
        EVENTS[agentforge.events]
        SESSIONS_BASE[agentforge.sessions.base]
        SPEC[agentforge.spec]
    end

    subgraph Service & Integration Layer
        TOOLS[agentforge.tools]
        TASKS[agentforge.tasks]
        HITL[agentforge.hitl]
        SKILLS[agentforge.skills]
        EMBEDDINGS[agentforge.embeddings]
        MEMORY[agentforge.memory]
        AUDIT[agentforge.audit]
        MODELS_CONFIG[agentforge.models.config]
        STORAGE[agentforge.storage]
    end

    subgraph Execution Layer
        AGENTS_BASE[agentforge.agents.base]
        AGENTS_LLM[agentforge.agents.llm_agent]
        AGENTS_SUB[agentforge.agents.sub]
        AGENTS_WORKFLOW[agentforge.agents.workflow]
        RUNNER[agentforge.runner]
        SERVER[agentforge.server]
    end

    ERRORS --> Core Layer
    EVENTS --> MODELS_BASE
    EVENTS --> IDS
    SESSIONS_BASE --> EVENTS
    TOOLS --> MODELS_BASE
    TASKS --> TOOLS
    TASKS --> SPEC
    HITL --> EVENTS
    HITL --> TOOLS
    SKILLS --> ERRORS
    MEMORY --> EMBEDDINGS
    MEMORY --> TOOLS
    AUDIT --> EVENTS
    
    AGENTS_BASE --> SPEC
    AGENTS_BASE --> EVENTS
    AGENTS_LLM --> AGENTS_BASE
    AGENTS_LLM --> TOOLS
    AGENTS_LLM --> TASKS
    AGENTS_LLM --> HITL
    AGENTS_LLM --> SKILLS
    AGENTS_LLM --> MEMORY
    
    AGENTS_SUB --> AGENTS_BASE
    AGENTS_WORKFLOW --> AGENTS_BASE
    AGENTS_WORKFLOW --> AGENTS_SUB
    
    RUNNER --> AGENTS_BASE
    RUNNER --> SESSIONS_BASE
    RUNNER --> AUDIT
    RUNNER --> HITL
    
    SERVER --> RUNNER
```

---

## 4. Extension Points

The framework is explicitly architected with extension points via Abstract Base Classes (ABCs) and registry decorators:

1. **Custom LLM Providers (`BaseLlm`)**:
   - Subclass `agentforge.models.base.BaseLlm` and implement `generate(request: LlmRequest) -> LlmResponse`.
   - Register using `@register_provider("provider_name")`.
2. **Custom Embedders (`BaseEmbedder`)**:
   - Subclass `agentforge.embeddings.base.BaseEmbedder` and implement `embed(texts: Sequence[str], is_query: bool = False) -> list[list[float]]`.
   - Register using `@register_embedder("embedder_name")`.
3. **Custom Session Services (`BaseSessionService`)**:
   - Subclass `agentforge.sessions.base.BaseSessionService` to connect custom storage backends (e.g. MongoDB, DynamoDB).
4. **Custom Memory Backends (`BaseMemory`)**:
   - Subclass `agentforge.memory.base.BaseMemory` to implement user-scoped persistence and semantic search (e.g. Qdrant, Pinecone, Weaviate).
5. **Custom Audit Logs (`AuditLog`)**:
   - Subclass `agentforge.audit.AuditLog` and implement `record(...)` and `query(...)`.
6. **Custom Background Job Stores (`JobStore`)**:
   - Subclass `agentforge.tasks.jobs.JobStore` to persist asynchronous tasks across distributed nodes.
7. **Custom Tools (`BaseTool`)**:
   - Subclass `agentforge.tools.base.BaseTool` or wrap callables via `@tool` or `FunctionTool`.
8. **Custom Workflow Orchestrators (`BaseAgent`)**:
   - Subclass `agentforge.agents.base.BaseAgent` and implement `run_async(ctx: InvocationContext) -> AsyncIterator[Event]`.
9. **Custom Server Authenticators (`Authenticator`)**:
   - Subclass `agentforge.server.auth.Authenticator` and implement `authenticate_token(token: str) -> Principal | None`.

---

## 5. Entry Points

### Python API Entry Points
- `Agent`: Primary class for building standalone or multi-turn conversational agents.
- `Runner`: Primary runner for production lifecycle, session persistence, and audit logging.
- `SequentialAgent`, `ParallelAgent`, `LoopAgent`, `RouterAgent`: Workflow agents.
- `as_tool(agent)` / `AgentTool(agent)`: Multi-agent delegation adapter.
- `@tool`: Decorator converting standard Python functions into model-callable tools.
- `@task`: Decorator converting functions into SEL tasks with retries, timeouts, and async background execution.

### CLI & Migration Entry Points
- `python -m agentforge.storage.postgres migrate --dsn ... [--dimensions N]`: Database migration CLI applying SQL schema versions for sessions, jobs, audit logs, and pgvector memory.
- `write_agent_card(path)`: Programmatic CLI / script entry point generating `agent_card.json` and JSON schemas from agent code.

### Server Entry Points
- `agentforge.server.create_app(runner, auth=..., config=...)`: FastAPI factory function.
- `agentforge.server.serve(app, host=..., port=...)`: Synchronous server entry point using Uvicorn.
- `agentforge.server.serve_async(app, host=..., port=...)`: Coroutine server entry point for running within an existing event loop.

---

## 6. Important Design Patterns Used

1. **Event Sourcing / Event Stream Pattern**: All turns are modeled as discrete events (`Event`) appended to an immutable chronological log. State, messages, tool results, and pending approvals are derived from the event history.
2. **Actor / Isolation Pattern in Sub-Agents**: Sub-agents run inside namespaced child sessions (`{parent}:child:{name}:{step}`). They cannot corrupt parent context, and events are rolled up into `SUB_AGENT_CALL` and `SUB_AGENT_RESULT` events.
3. **Lease-Based Worker Distribution**: Long-running background jobs in `TaskManager` use expiring leases (`lease_until`). If a worker process dies, orphaned jobs are safely reclaimed by surviving workers without duplicate execution of non-idempotent tasks.
4. **Two-Phase Approval Resumption**: When resuming a paused turn via `resume()`, human decisions are committed to the session store *before* the gated tool is executed. This atomic claim prevents double-execution across racing instances.
5. **Fail-Fast Secret Management**: Declarative configs (`LlmConfig`, `AgentSpec`) hold environment variable *names*, never sensitive secret values. Secrets are resolved at runtime from environment variables, files, or Docker/K8s secret mounts.
6. **Separation of Concerns in Prompts (Skills Pattern)**: System prompts remain minimal by only exposing skill metadata (name and description). The full instruction markdown and reference documentation are loaded on-demand via tool calls, minimizing token overhead.
7. **Append-Only Auditing with Redaction**: Tool arguments and configuration dictionaries pass through recursive redaction (`redact()`) before recording. Conversational text and large payloads are hashed with SHA-256 rather than duplicated.

---

## 7. Suggested Documentation Map

The following structure forms the complete documentation portal in `developer-guide/`:

```
developer-guide/
├── framework-analysis.md        # Codebase and architecture analysis (this file)
├── README.md                    # Developer guide portal home & navigation
├── getting-started.md           # 5-minute quickstart tutorial
├── installation.md              # Installation options and optional extras
├── architecture-overview.md     # Deep architecture, event flow, and component diagrams
├── project-structure.md         # Source tree layout, file breakdown, conventions
├── configuration.md             # LLM settings, secrets, env vars, SEL specs
├── core-concepts.md             # Mental model, events, sessions, runners, tools
├── agents.md                    # Agent class, lifecycle, prompts, parameters
├── tools.md                     # @tool, FunctionTool, ToolContext, state
├── workflows.md                 # SequentialAgent, ParallelAgent, LoopAgent, RouterAgent
├── memory.md                    # BaseMemory, InMemoryMemory, PgVectorMemory, embeddings
├── orchestration.md             # AgentTool, as_tool, multi-agent patterns, delegation
├── events.md                    # EventKind, Event structure, event streams, audit
├── api-reference.md             # Complete reference of all public classes and methods
├── examples/
│   ├── simple-agent.md          # Minimal standalone script with mock/live LLM
│   ├── multi-agent-system.md    # Multi-agent orchestrator with sub-agent delegation
│   ├── custom-tool.md           # Sync/async tools, ToolContext, parameter validation
│   ├── custom-memory.md         # Custom memory backend implementation
│   └── complete-project.md      # Full end-to-end Domino's style project with server & DB
├── guides/
│   ├── creating-an-agent.md     # Step-by-step agent creation guide
│   ├── registering-tools.md     # Writing, typing, and registering tools & tasks
│   ├── debugging.md             # Diagnostic techniques, mock LLM, verbose logging
│   ├── testing.md               # Unit testing agents, tools, and workflows with pytest
│   └── deployment.md            # Production deployment: FastAPI, Docker, Postgres, Redis
└── faq.md                       # Frequently asked questions and troubleshooting
```
