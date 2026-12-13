# Project Structure

This document outlines the codebase layout of `agentforge-framework`, detailing the role of each directory, module, and file.

---

## 1. Top-Level Directory Tree

```
agentforge-framework/
├── .env.example               # Example environment variable template
├── .github/workflows/         # CI/CD workflows (PR evaluation gate, nightly regression)
├── agent_card.json            # Reference SEL Agent card metadata
├── docker-compose.yml         # Local Postgres (pgvector) and Redis infrastructure
├── pyproject.toml             # Package metadata, dependencies, and tool settings
├── README.md                  # Quick framework overview
├── eval_plan.md               # Enterprise evaluation architecture & roadmap
├── agentforge/                # Main framework source package
├── benchmarks/                # Core YAML evaluation benchmark datasets
│   ├── agent_core/
│   ├── hitl/
│   ├── safety/
│   ├── semantic/
│   └── workflows/
├── developer-guide/           # Complete developer documentation portal
├── examples/                  # Reference applications, demo scripts, and example evals
│   └── evals/                 # Example-specific eval datasets (e.g. dominos_assistant.yaml)
├── schemas/                   # Generated JSON schemas for tasks
└── tests/                     # Automated test suite
```

---

## 2. Core Package Breakdown (`agentforge/`)

```
agentforge/
├── __init__.py                # Top-level API exports and version (__version__ = "0.8.5")
├── _ids.py                    # Nanoid / prefixed random identifier generator
├── audit.py                   # AuditLog ABC, InMemoryAuditLog, redaction, summarize
├── errors.py                  # Standard exception hierarchy (agentforgeError and subclasses)
├── events.py                  # Event dataclass and EventKind enumeration
├── runner.py                  # Runner engine, RunResult, turn lifecycle, and resume logic
├── secret_sources.py          # Multi-path secret resolver (env, _FILE, /run/secrets/)
│
├── agents/                    # Agent implementations and abstractions
│   ├── __init__.py
│   ├── base.py                # BaseAgent: shared run/stream wrappers, spec & card logic
│   ├── context.py             # InvocationContext passed to agent execution loops
│   ├── llm_agent.py           # Agent: Autonomous ReAct loop with tools, HITL, skills, memory
│   ├── sub.py                 # AgentTool & as_tool: Wrap any agent as a tool
│   └── workflow.py            # SequentialAgent, ParallelAgent, LoopAgent, RouterAgent
│
├── tools/                     # Tool definitions and reflection
│   ├── __init__.py
│   ├── base.py                # BaseTool ABC and ToolContext
│   └── function_tool.py       # FunctionTool, @tool decorator, Google docstring parser
│
├── tasks/                     # Enterprise tasks and background jobs
│   ├── __init__.py
│   ├── approval.py            # ApprovalRequest and ApprovalDecision models
│   ├── executor.py            # TaskExecutor: exponential backoff retries and timeouts
│   ├── jobs.py                # Job, JobStatus, TaskManager, and JobStore ABC
│   └── task_tool.py           # TaskTool, @task decorator, schema generator
│
├── hitl/                      # Human-in-the-Loop subsystem
│   ├── __init__.py
│   ├── ask.py                 # AskHumanTool implementation
│   ├── gate.py                # HumanGate: approval policies and interceptors
│   ├── handlers.py            # ApprovalBroker, InputBroker, pause_for_human, auto_approve
│   ├── pending.py             # find_pending helper and event generators
│   └── requests.py            # PendingRequest, ApprovalRequest, InputRequest models
│
├── skills/                    # File-based prompt instruction catalog
│   ├── __init__.py
│   ├── skill.py               # Skill and SkillSet models, SKILL.md YAML front matter parser
│   └── tools.py               # make_skill_tools: load_skill and read_skill_file
│
├── memory/                    # User-scoped semantic long-term memory
│   ├── __init__.py
│   ├── base.py                # BaseMemory ABC, MemoryRecord, cosine similarity helper
│   ├── in_memory.py           # InMemoryMemory: volatile vector store
│   └── tools.py               # make_memory_tools: save, search, forget tools
│
├── models/                    # Model provider abstraction layer
│   ├── __init__.py
│   ├── base.py                # BaseLlm ABC, LlmRequest, LlmResponse, Message, ToolCall
│   ├── config.py              # LlmConfig: declarative model configuration
│   ├── custom_adapter.py      # CustomLlm: Direct HTTP adapter for Azure OpenAI & Gemini
│   ├── litellm_adapter.py     # LiteLlmAdapter: Bridge to optional litellm package
│   ├── mock.py                # MockLlm: Deterministic scripted responses for testing
│   └── settings.py            # LlmSettings & load_llm_config: pydantic-settings loader
│
├── embeddings/                # Vector embedding engine
│   ├── __init__.py
│   ├── base.py                # BaseEmbedder ABC and registry
│   ├── config.py              # EmbeddingConfig loader
│   ├── hash_embedder.py       # HashEmbedder: Offline word-overlap embedder for tests
│   ├── litellm_embedder.py    # Cloud embeddings via LiteLLM
│   ├── ollama.py              # Local Ollama embedding provider
│   └── sentence_transformers_embedder.py # Hugging Face Sentence Transformers
│
├── sessions/                  # Conversation session models and stores
│   ├── __init__.py
│   ├── base.py                # Session, SessionSummary, and BaseSessionService ABC
│   ├── in_memory.py           # InMemorySessionService: Volatile thread-safe store
│   └── serialize.py           # State and event serialization helpers
│
├── storage/                   # Production persistent backends
│   ├── __init__.py
│   ├── redis_sessions.py      # RedisSessionService: Distributed caching with TTL
│   └── postgres/              # PostgreSQL backend suite
│       ├── __init__.py
│       ├── __main__.py        # CLI migration entrypoint (python -m agentforge.storage.postgres)
│       ├── audit.py           # PostgresAuditLog: Append-only immutable audit trail
│       ├── db.py              # PostgresDatabase connection pool & migration runner
│       ├── jobs.py            # PostgresJobStore: Durable background task state
│       ├── memory.py          # PgVectorMemory: Vector similarity memory via pgvector
│       ├── sessions.py        # PostgresSessionService: Sequential event store
│       └── migrations/        # Raw SQL migration scripts
│           ├── 001_core.sql   # Tables for sessions, jobs, audit_log, and triggers
│           └── 002_memory.sql # Tables for pgvector memory and vector extensions
│
├── spec/                      # Standardized Extension Language (SEL) metadata
│   ├── __init__.py
│   ├── card.py                # build_card and write_card helpers
│   ├── schema.py              # Pydantic models for AgentSpec, Capabilities, Config, Task
│   └── validate.py            # Config validation and environment verification logic
│
├── evals/                     # Evaluation platform (agentforge-evals)
│   ├── __init__.py
│   ├── __main__.py            # python -m agentforge.evals entrypoint
│   ├── cli.py                 # agentforge-evals CLI
│   ├── gates.py               # Shared CI gate and report comparison logic
│   ├── adapters/              # Agent, workflow, and gated approval test adapters
│   ├── graders/               # Multi-tier grading engine (deterministic, safety, judge)
│   ├── reporters/             # Markdown, JSON, and JUnit XML reporters
│   ├── runner/                # Execution engine, trace recorder, and trace replayer
│   └── schemas/               # Pydantic schemas for cases, traces, results, provenance
│
└── server/                    # FastAPI microservice layer
    ├── __init__.py
    ├── app.py                 # create_app factory, lifespan hooks, serve & serve_async
    ├── auth.py                # Authenticator ABC, Principal, ApiKeyAuth, DevAuth
    ├── config.py              # ServerConfig dataclass (concurrency, rate limits, CORS)
    ├── deps.py                # FastAPI dependency injection helpers
    ├── models.py              # Pydantic request/response schemas for REST API
    ├── ws.py                  # WebSocket connection and bidirectional event streamer
    └── routes/                # Modular route controllers
        ├── __init__.py
        ├── approvals.py       # GET /v1/approvals (approver inbox)
        ├── card.py            # GET /agent-card
        ├── health.py          # GET /health and /ready
        ├── jobs.py            # GET /v1/jobs, POST /v1/jobs/{id}/cancel
        ├── requests.py        # POST /v1/sessions/{id}/requests/{rid}
        ├── resume.py          # POST /v1/sessions/{id}/resume
        ├── sessions.py        # /v1/sessions CRUD, message turns, SSE streams
        └── tasks.py           # GET /v1/tasks, POST /v1/tasks/{name}
```

---

## 3. Examples Directory (`examples/`)

The `examples/` directory provides fully working reference implementations:

| File / Subdirectory | Purpose |
|---|---|
| `quickstart.py` | Minimal offline agent example using `MockLlm`. |
| `agent_with_spec.py` | Building an agent with full SEL metadata card export. |
| `workflow_demo.py` | Comprehensive demonstration of `SequentialAgent`, `ParallelAgent`, `LoopAgent`, and `RouterAgent`. |
| `hitl_demo.py` | Step-by-step demonstration of approval policies, questions, and pause/resume. |
| `tasks_demo.py` | Asynchronous background tasks, retries, and job status polling. |
| `dominos_assistant.py` | End-to-end Domino's pizza order assistant demonstrating tools, tasks, skills, memory, and database storage. |
| `dominos_server.py` | Production FastAPI server serving the Domino's assistant via REST, SSE, and WebSockets. |
| `skills/` | Sample skill directories (`refund-policy/`, `reply-style/`). |
| `sdlc_agent_colony/` | Multi-agent colony example for software engineering workflows. |

---

## 4. Test Suite (`tests/`)

The test suite covers unit and integration behaviors:

- `test_agent.py`: Agent ReAct loops, tool execution, and error handling.
- `test_tools.py`: Tool reflection, Google docstring parsing, and schema generation.
- `test_tasks.py` & `test_tasks_card.py`: Retries, backoff, async jobs, and SEL task schemas.
- `test_hitl.py`: Human-in-the-loop approvals, inline edits, and pause-and-resume.
- `test_workflow_agents.py` & `test_sub_agents.py`: Pipeline agents and session namespacing.
- `test_memory.py` & `test_embeddings.py`: Semantic memory, cosine distance, and vector lookups.
- `test_server.py`: FastAPI routes, auth validation, SSE streams, and WebSockets.
- `test_persistence_e2e.py` & `test_session_backends.py`: PostgreSQL and Redis durability tests.
- `test_evals.py`: Evaluation platform schemas, graders, runner, HITL, safety, and CLI validation.
