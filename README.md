<p align="center">
  <img src="assets/logo/agentforge-banner.png" alt="AgentForge — Forge. Build. Execute." width="100%" />
</p>

<h1 align="center">AgentForge</h1>

<p align="center">
  <strong>Async-first Python framework for building AI agents that take real actions safely—with human approvals, written policy skills, durable memory, audit trails, and a built-in Dev Console.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.12%2B-ff6b00?style=flat-square" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/version-0.8.5-1f2937?style=flat-square" alt="Version 0.8.5" />
  <img src="https://img.shields.io/badge/runtime-async--first-1f2937?style=flat-square" alt="Async-First" />
  <img src="https://img.shields.io/badge/observability-OpenTelemetry--aligned-1f2937?style=flat-square" alt="OpenTelemetry-Aligned" />
</p>

<p align="center">
  <a href="#overview">Overview</a> &bull;
  <a href="#how-it-works">How It Works</a> &bull;
  <a href="#quick-start">Quick Start</a> &bull;
  <a href="#core-capabilities">Capabilities</a> &bull;
  <a href="#installation">Install</a> &bull;
  <a href="#examples">Examples</a> &bull;
  <a href="#documentation">Docs</a>
</p>

---

## Overview

Ordinary chatbots only generate text. **AgentForge** gives teams the runtime and safety harness to build **AI agents**—assistants that call business APIs, coordinate specialist agents, follow written company policies, remember user context, and pause for human sign-off before executing risky actions.

- **For Product Owners, Managers & Operations:** Keep humans in control of high-stakes steps (like refunds or data changes), manage rules in plain Markdown policy files rather than buried code, and inspect every decision through a visual timeline and append-only audit trail.
- **For Developers & Platform Teams:** Get a lightweight Python 3.12+ SDK with `@tool` / `@task` decorators, multi-agent workflows, PostgreSQL/Redis persistence, an authenticated FastAPI server (`/v1` REST, SSE, WebSockets), an interactive Web UI (`agentforge dev`), an offline CI evaluation suite (`agentforge-evals`), and OpenTelemetry-aligned tracing.

---

## How It Works

Every request passes through a structured, audited execution loop rather than unchecked model output:

```mermaid
flowchart LR
    U["User / App"] --> S["FastAPI Server or Dev UI"]
    S --> A["Agent Runtime (Runner + Rules)"]
    A -->|"Policy lookup"| K["Skills (SKILL.md)"]
    A -->|"Action call"| T["Validated Tools & Tasks"]
    T -->|"Sensitive step"| H["Human Approval / Input"]
    H -->|"Approved / Edited"| T
    A --> M["Postgres / Redis / Memory / Audit"]
    A --> O["Structured Logs & Trace Spans"]
```

In plain terms:
1. **Receive & Route:** A user prompt arrives through Python (`Runner`), the authenticated HTTP/WebSocket API, or the local Dev Console.
2. **Consult Policies & Memory:** The agent recalls per-user long-term memory and loads only relevant policy folders (`SKILL.md`) on demand.
3. **Validate & Gate Actions:** Tool arguments are checked against strict schemas before execution. Risky actions pause for a human to approve, edit, or deny.
4. **Record & Observe:** Every model turn, skill read, approval, and tool result is logged into the session history, tamper-evident audit trail, and trace waterfall.

---

## Quick Start

### 1. Try the Interactive Web UI (Offline, Zero API Key)

Launch the local Developer Console with a built-in scripted demo (`MockLlm` + live Human-in-the-Loop approvals):

```bash
pip install "agentforge[devui]"
agentforge dev examples/devui_demo.py
```

Open the URL printed in your terminal to test the **Playground** (chat, approve/reject actions, fork sessions), inspect **Trace** waterfalls, and view **Evaluations**. See [developer-guide/devui.md](developer-guide/devui.md).

### 2. Minimal Python Agent

```python
from agentforge import Agent, LlmConfig, tool

@tool
def get_order_status(order_id: str) -> dict:
    """Look up an order.

    Args:
        order_id: The order id, e.g. A-100.
    """
    return {"order_id": order_id, "status": "shipped"}

root_agent = Agent(
    model=LlmConfig(model="openai/gpt-4o-mini", api_key_env="OPENAI_API_KEY"),
    name="support_agent",
    description="Answers customer order questions.",
    instruction="Use tools to verify order status before replying.",
    tools=[get_order_status],
)

result = root_agent.run_sync("Where is order A-100?")                # scripts
# result = await root_agent.run("...", session_id=result.session_id) # async multi-turn
# async for event in root_agent.run_stream("..."): ...               # streaming events
```

---

## Core Capabilities

### 1. Agents, Tasks & Written Skills
- **Tools (`@tool`) & Tasks (`@task`):** Generate JSON schemas directly from Python type hints and docstrings. `@task` adds automatic exponential-backoff retries (`idempotent=True`), timeout controls, and background job execution (`TaskManager`) for long-running work (`estimated_duration_sec > 60`).
- **Skills (`SKILL.md`):** Store company procedures in versioned Markdown folders (`skills/<name>/SKILL.md`). Only names and descriptions enter the prompt; the agent loads full instructions on demand (`load_skill`, `read_skill_file`) with path-traversal protection and SHA-256 audit hashes.
- **Metadata & Config Validation (`AgentSpec`):** Declare required environment variables and secret *names* (resolved via env vars, `_FILE` paths, or `/run/secrets/`), fail fast via `validate_config()`, and export `agent_card.json` + task schemas.

> Guides: [Agents](developer-guide/agents.md) &bull; [Tools](developer-guide/tools.md) &bull; [Configuration](developer-guide/configuration.md)

---

### 2. Human-in-the-Loop & Built-In Security
- **Four Composable Controls:**
  - **Static & Conditional Gating:** Require sign-off on sensitive tools (`requires_human_approval=True`) or dynamically via `approval_policy(tool, args, ctx)`.
  - **Edit Before Running:** Approvers can approve, deny with a reason, or return modified arguments (`ApprovalDecision(approved=True, edited_arguments={...})`).
  - **Clarifying Questions (`ask_human`):** Let the agent ask a human instead of guessing when required details are missing.
  - **Live Broker vs. Durable Pause:** Stream approvals live over WebSockets (`ApprovalBroker`), or stop and persist state with `pause_for_human` so another server process can resume hours later (`runner.resume(...)`).
- **Security Guarantees:** Tool inputs are validated *before* prompting a human; missing/timed-out approval handlers **deny by default**; production APIs require `ApiKeyAuth` (no open-by-default mode); secrets are automatically redacted across logs, audit entries, and trace spans.

---

### 3. Multi-Agent Workflows & Production Persistence
- **Orchestration Topologies:** Delegate to specialist agents as tools (`AgentTool` / `as_tool`), or compose deterministic pipelines using `SequentialAgent`, `ParallelAgent`, `LoopAgent`, and `RouterAgent`. Every sub-agent executes in an isolated child session while logging `SUB_AGENT_CALL` and `SUB_AGENT_RESULT` in the parent audit trail.
- **Durable Storage (`Postgres` + `Redis`):**
  - `PostgresSessionService` & `RedisSessionService` for event-sourced multi-turn state.
  - `PostgresAuditLog` for append-only decision records (sensitive values redacted; message bodies hashed rather than copied).
  - `PostgresJobStore` with worker lease recovery across restarts and rolling deploys.
  - `PgVectorMemory` for per-user semantic memory (`save_memory`, `search_memory`, `forget_memory`, `auto_recall`) supporting `ollama`, `sentence-transformers` (`huggingface`), `litellm`, and offline `hash` embedders.
- **Production API (`agentforge.server`):** Serve any `Runner` with `create_app` / `serve` / `serve_async` over `/v1` REST, SSE streaming, and full-duplex WebSockets (`/v1/ws`), complete with user-scoped sessions, approver inboxes (`/v1/approvals`), and `/health` + `/ready` probes.

> Guides: [Orchestration](developer-guide/orchestration.md) &bull; [Workflows](developer-guide/workflows.md) &bull; [Memory](developer-guide/memory.md) &bull; [Deployment](developer-guide/guides/deployment.md)

---

### 4. Developer Console, Evaluations & Observability
- **Developer Web UI (`agentforge dev`):** Interactive Playground with session forking and HITL approval dialogs, a Trace Waterfall & diff viewer backed by SQLite `SpanStore`, and an Eval Console.
- **Evaluation Platform (`agentforge-evals`):** Validate and run declarative YAML suites completely offline via `DeterministicMockLlm`, compare runs against baselines (`--threshold`), replay recorded traces forensically, and enforce **hard safety fail rules** (any leaked credential, PII exposure, or approval bypass scores `0.0` / `FAIL`).
- **Observability:** Zero-dependency structured JSON/console logging (`configure_logging`, `log_context`) and OpenTelemetry-aligned spans (`Tracer`, `SpanKind`) with W3C `traceparent` HTTP propagation and `OpenTelemetryBridge`.

```bash
agentforge-evals validate evals/datasets/
agentforge-evals run --suite evals/datasets/ --json-out report.json
agentforge-evals compare baseline.json report.json --threshold 0.05
```

> Guides: [Developer Web UI](developer-guide/devui.md) &bull; [Evaluation Platform](developer-guide/evaluations.md) &bull; [Debugging & Tracing](developer-guide/guides/debugging.md)

---

## Installation

Requires **Python 3.12+**.

```bash
pip install -e .                  # Core runtime
pip install -e ".[devui]"         # Local Developer Web UI (FastAPI + uvicorn + rich)
pip install -e ".[server]"        # Production FastAPI / SSE / WebSocket server
pip install -e ".[postgres]"      # PostgreSQL + pgvector (sessions, audit log, jobs, memory)
pip install -e ".[redis]"         # Redis session store
pip install -e ".[ollama]"        # Local Ollama embeddings
pip install -e ".[huggingface]"   # Local sentence-transformers embeddings
pip install -e ".[examples]"      # Dependencies for interactive examples
pip install -e ".[dev]"           # Full development, testing, linting, and typing toolchain
```

Verify your setup:

```bash
pytest && ruff check . && mypy agentforge
agentforge-evals run --suite evals/datasets/
```

---

## Examples

| Example | What it demonstrates | Mode |
|---|---|---|
| [examples/quickstart.py](examples/quickstart.py) | Minimal agent + tool loop (`MockLlm` fallback, or OpenAI if key set) | Offline / Live |
| [examples/devui_demo.py](examples/devui_demo.py) | Interactive Web Console with `pause_for_human` approvals | Offline |
| [examples/hitl_demo.py](examples/hitl_demo.py) | All four HITL patterns: policy edit, `ask_human`, pause/resume, `ApprovalBroker` | Offline |
| [examples/tasks_demo.py](examples/tasks_demo.py) | `@task` retries, human approval gates, and background jobs | Offline |
| [examples/workflow_demo.py](examples/workflow_demo.py) | `SequentialAgent`, `ParallelAgent`, `LoopAgent`, `RouterAgent`, and nesting | Offline |
| [examples/agent_with_spec.py](examples/agent_with_spec.py) | `AgentSpec` metadata, fail-fast config validation, and `agent_card.json` export | Offline |
| [examples/dominos_assistant.py](examples/dominos_assistant.py) | Full CLI assistant combining tools, retries, HITL, skills, memory, and Postgres | Live (Azure OpenAI) |
| [examples/dominos_server.py](examples/dominos_server.py) | Domino's assistant served via `create_app` / `serve` (usable with `agentforge dev`) | Live (Azure OpenAI) |

---

## Documentation

Browse the complete developer documentation in [developer-guide/](developer-guide/README.md):

| Area | Guides |
|---|---|
| **Getting Started** | [Getting Started](developer-guide/getting-started.md) &bull; [Installation](developer-guide/installation.md) &bull; [Core Concepts](developer-guide/core-concepts.md) &bull; [Architecture Overview](developer-guide/architecture-overview.md) &bull; [FAQ](developer-guide/faq.md) |
| **Building Agents** | [Agents](developer-guide/agents.md) &bull; [Tools](developer-guide/tools.md) &bull; [Orchestration](developer-guide/orchestration.md) &bull; [Workflows](developer-guide/workflows.md) &bull; [Memory](developer-guide/memory.md) &bull; [Events](developer-guide/events.md) &bull; [Configuration](developer-guide/configuration.md) |
| **Testing & Operations** | [Developer Web UI](developer-guide/devui.md) &bull; [Evaluation Platform](developer-guide/evaluations.md) &bull; [Debugging & Tracing](developer-guide/guides/debugging.md) &bull; [Deployment](developer-guide/guides/deployment.md) &bull; [Testing](developer-guide/guides/testing.md) &bull; [API Reference](developer-guide/api-reference.md) |
