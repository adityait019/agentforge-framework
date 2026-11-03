# agentforge-framework Developer Documentation

Welcome to the official developer documentation portal for **agentforge-framework** (`agentforge`), a small, async-first agent framework designed for Python 3.12+.

Whether you are building simple command-line scripts, deterministic multi-agent pipelines, human-in-the-loop approval workflows, or enterprise microservices backed by PostgreSQL and Redis, this guide provides complete architecture breakdowns, API references, tutorials, and production best practices.

---

## Documentation Navigation

```mermaid
flowchart TD
    Start([Developer Portal]) --> Foundation[1. Foundations]
    Start --> CoreConcepts[2. Core Concepts]
    Start --> Orchestration[3. Multi-Agent & Orchestration]
    Start --> Advanced[4. Advanced Capabilities]
    Start --> Practical[5. Guides & Reference]

    Foundation --> GS[Getting Started](getting-started.md)
    Foundation --> Inst[Installation](installation.md)
    Foundation --> Arch[Architecture Overview](architecture-overview.md)
    Foundation --> Struct[Project Structure](project-structure.md)
    Foundation --> Conf[Configuration & Secrets](configuration.md)

    CoreConcepts --> CC[Core Concepts](core-concepts.md)
    CoreConcepts --> Agents[Agents](agents.md)
    CoreConcepts --> Tools[Tools & Tasks](tools.md)
    CoreConcepts --> Events[Events & Streaming](events.md)

    Orchestration --> Workflows[Workflow Agents](workflows.md)
    Orchestration --> Orch[Sub-Agents & Orchestration](orchestration.md)

    Advanced --> Memory[Semantic Memory](memory.md)
    Advanced --> Deploy[Deployment & Server](guides/deployment.md)
    Advanced --> Evals[Evaluation Platform](evaluations.md)

    Practical --> API[API Reference](api-reference.md)
    Practical --> Examples[Examples](examples/simple-agent.md)
    Practical --> Guides[How-To Guides](guides/creating-an-agent.md)
    Practical --> FAQ[FAQ & Troubleshooting](faq.md)
```

---

## Table of Contents

### 1. Getting Started & Foundations
- **[Getting Started](getting-started.md)**: Build your first functional agent in under 5 minutes using mock or live LLM providers.
- **[Installation](installation.md)**: System requirements, package extras (`postgres`, `redis`, `server`, `ollama`, `huggingface`), and development environment setup.
- **[Architecture Overview](architecture-overview.md)**: High-level architectural pillars, execution lifecycle, event flows, and concurrency models.
- **[Project Structure](project-structure.md)**: Detailed breakdown of the repository layout, modules, and file responsibilities.
- **[Configuration & Secrets](configuration.md)**: Safe environment variable management, secret resolution paths, and SEL metadata validation.
- **[Framework Analysis](framework-analysis.md)**: In-depth technical architecture analysis of the codebase.

### 2. Core Concepts & Building Blocks
- **[Core Concepts](core-concepts.md)**: Mental models for agents, runners, sessions, events, tools, and the ReAct execution loop.
- **[Agents](agents.md)**: Deep dive into the `Agent` class, parameter options, system instructions, and lifecycle hooks.
- **[Tools & Tasks](tools.md)**: Converting Python functions into LLM tools with `@tool`, adding `@task` metadata, timeouts, retries, and background execution.
- **[Events & Streaming](events.md)**: Inspecting typed events (`EventKind`), real-time streaming with `run_stream()`, and immutable audit logs.

### 3. Orchestration & Multi-Agent Systems
- **[Sub-Agents & Orchestration](orchestration.md)**: Multi-agent hierarchies, delegation via `AgentTool` (`as_tool`), and session namespacing.
- **[Workflow Agents](workflows.md)**: Code-driven, deterministic execution graphs: `SequentialAgent`, `ParallelAgent`, `LoopAgent`, and `RouterAgent`.

### 4. Advanced Capabilities & Safety
- **[Semantic Memory](memory.md)**: User-scoped long-term memory, vector embeddings (`pgvector`, Ollama, Sentence Transformers), and auto-recall.
- **[Human-in-the-Loop (HITL)](core-concepts.md#human-in-the-loop-hitl)**: Approval gates, inline parameter editing, questions with `AskHumanTool`, and zero-resource pause/resume.
- **[Evaluation & Safety Platform](evaluations.md)**: Declarative YAML datasets, dataset authoring rules, application entrypoints, multi-tier graders, trace replay, and CI/CD gates.

### 5. API Reference
- **[Complete API Reference](api-reference.md)**: Detailed signatures, parameter tables, exceptions, and usage examples for all public symbols.

### 6. Practical Examples
- **[Simple Agent](examples/simple-agent.md)**: Single-file synchronous and asynchronous conversational agents.
- **[Multi-Agent System](examples/multi-agent-system.md)**: Orchestrator delegating domain-specific questions to specialized sub-agents.
- **[Custom Tool](examples/custom-tool.md)**: Creating advanced sync and async tools with parameter validation and session state access.
- **[Custom Memory](examples/custom-memory.md)**: Implementing a custom vector or key-value memory backend using `BaseMemory`.
- **[Complete Project](examples/complete-project.md)**: Full-scale Domino's ordering assistant showcasing tasks, HITL, skills, database persistence, and FastAPI serving.

### 7. Step-by-Step Guides
- **[Creating an Agent](guides/creating-an-agent.md)**: End-to-end walkthrough of defining instructions, selecting models, and running sessions.
- **[Registering Tools](guides/registering-tools.md)**: Best practices for docstrings, Google-style parameter docs, and schemas.
- **[Debugging](guides/debugging.md)**: Inspecting event streams, using `MockLlm`, verbose tracing, and session inspection.
- **[Testing](guides/testing.md)**: Writing unit and integration tests with `pytest`, `pytest-asyncio`, and mock providers.
- **[Deployment](guides/deployment.md)**: Deploying the built-in FastAPI server with Docker, PostgreSQL, Redis, and API key authentication.

### 8. Troubleshooting & FAQ
- **[FAQ & Troubleshooting](faq.md)**: Solutions to common pitfalls, concurrency conflicts, missing secrets, and timeout handling.

---

## Key Highlights of agentforge

| Capability | What It Delivers |
|---|---|
| **Async-First Core** | Native `asyncio` architecture with streaming event generation via Python async generators. |
| **Deterministic Workflows** | Built-in pipelines (`SequentialAgent`, `ParallelAgent`, `LoopAgent`) that eliminate unnecessary LLM calls. |
| **Session Isolation** | Sub-agents run in isolated child sessions (`parent:child:name:step`) without polluting the primary dialogue history. |
| **Zero-Resource Pausing** | `pause_for_human` stops execution without holding open event loops or database locks; resumes cleanly across restarts. |
| **Secure Secret Management** | Holds env-var *names*, not credentials. Seamlessly resolves secrets from env vars, `_FILE` suffixes, or `/run/secrets/`. |
| **Enterprise Auditability** | Automatic redaction of sensitive credentials and SHA-256 content hashing in tamper-resistant PostgreSQL logs. |
| **Evaluation & Safety Benchmarks** | Native `agentforge-evals` CLI with declarative YAML datasets, deterministic mock LLMs, hard safety overrides, trace replay, and CI/CD gates. |
| **Production Ready** | Turnkey FastAPI server (`create_app`) with REST endpoints, SSE, WebSockets, and strict API key authentication. |

---

*Need immediate help? Check out the [Getting Started Guide](getting-started.md) or explore the [Frequently Asked Questions](faq.md).*

