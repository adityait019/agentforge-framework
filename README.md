<p align="center">
  <img src="assets/logo/agentforge-banner.png" alt="AgentForge — Forge. Build. Execute." width="100%" />
</p>

# agentforge

Small, async-first agent framework for Python 3.12+. **Status: Core runtime (Phases 1-7) + HITL + skills + sub-agents & workflows + FastAPI server + Enterprise Evaluation Platform (`agentforge-evals`)** (core ReAct loop, tools, SEL metadata, tasks, approval broker, skills, persistence & pgvector memory, multi-agent orchestration, REST/SSE/WebSocket server, declarative evaluation suites, hard safety overrides, forensic trace replay).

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
    name="root_agent",
    description="A helpful assistant for user questions.",
    instruction="Answer user questions to the best of your knowledge",
    tools=[get_order_status],
)

result = root_agent.run_sync("Where is order A-100?")      # scripts
result = await root_agent.run("...", session_id=result.session_id)   # async, multi-turn
async for event in root_agent.run_stream("..."): ...       # live events
```

## SEL metadata (Phase 3)

```python
from agentforge import Agent, AgentIdentity, AgentSpec, Capabilities, Specialization
from agentforge.spec import Config

spec = AgentSpec(
    identity=AgentIdentity(agent_id="org.acme.testing.code_reviewer.v2", name="Code Reviewer Agent",
                           description="Review code and provide fixed code.", agent_type="Testing"),
    specialization=Specialization(primary="code_review"),        # validated enum, one per agent
    capabilities=Capabilities(languages=["Python"], frameworks=["fastapi"], platforms=["Linux"]),
    config=Config(env_vars=["LOG_LEVEL"], secrets=["OPENAI_API_KEY"]),   # NAMES only
)
agent = Agent(model=..., name="code_reviewer", instruction="...", spec=spec)

agent.validate_config()                 # fail fast: reports every missing env var / secret / file
agent.write_agent_card("agent_card.json")   # or agent.agent_card(minimal=True) for the 4-section card
```
- Only `identity` and `specialization` are required. `runtime` is auto-detected from the interpreter.
- The Runner runs `validate_config()` once before the first run and raises `ConfigurationError`
  (turn it off with `Runner(..., validate_config=False)`).
- Secrets are looked up as env var `NAME`, then the file named by `NAME_FILE`, then `/run/secrets/NAME`
  (Docker/Kubernetes). `LlmConfig(api_key_env=...)` uses the same lookup. Values are never logged.
- `load_spec("agent_card.json")` validates an existing card; `spec_json_schema()` exports the JSON Schema.
- JSON key names match the original `sel_schema.py`, so existing cards load. Changes: optional fields are
  truly optional, values are validated (agent_id, semver, DD-MM-YYYY dates, enums, URLs, ports, env-var
  names), unknown keys are rejected, `license` may be short ("MIT"), `MinimalAgentMetaCard.specialization`
  accepts the old capitalised key. Rules I had to decide are marked in `agentforge/spec/schema.py`.

## Tasks (Phase 4)

A task is a tool with SEL metadata and three optional behaviours. Pass `@task` functions in `tools=[...]`.

```python
from agentforge import Agent, ApprovalBroker, task

@task(idempotent=True, retries=3, retry_delay_sec=0.5)         # safe to retry; exponential backoff
async def lookup(customer_id: str) -> dict: ...

@task(requires_human_approval=True)                            # waits for a human before running
def drop_partitions(table: str, older_than_days: int) -> str: ...

@task(estimated_duration_sec=300)                              # > 60 s => background job
async def build_report(quarter: str) -> dict: ...

broker = ApprovalBroker()
agent = Agent(model=..., name="steward", tools=[lookup, drop_partitions, build_report],
              approval_handler=broker, spec=spec)

await agent.run_task("lookup", {"customer_id": "C-42"})        # call a task directly, no model
```

| Feature | How it works |
|---|---|
| **Schemas** | Input schema from type hints, output schema from the return annotation. `write_agent_card()` writes `schemas/<task>_input.json` / `_output.json` and fills the card's `tasks` section from your code. A task declared in `spec.tasks` with no matching `@task` is an error. |
| **Retries** | Need `idempotent=True` (enforced). Exponential backoff, per-attempt `timeout_sec`, `retry_on=(...)` to limit which errors retry. Bad arguments are never retried. |
| **Approval** | Arguments are validated first (a human never sees invalid input). Then an `approval_request` event is streamed live and the run waits for the handler. **No handler, a timeout, or a handler error means denied.** The model is told it was not executed. Both events are kept in the session as an audit trail. |
| **Background jobs** | `is_async` defaults to `estimated_duration_sec > 60`. The call returns a `job_id` at once; the model gets `get_task_status` / `cancel_task`. Jobs are private to the user who started them. `TaskManager(max_concurrent=...)` queues the rest. |

Handlers: `auto_approve` / `auto_deny` (tests), `console_approval` (terminal), `ApprovalBroker`
(a web UI or REST endpoint calls `broker.pending()` and `broker.resolve(id, True)`).

Things to know:
- `is_async` is the SEL meaning ("long-running"), not `async def`. Both sync and async functions work in either mode.
- Python cannot interrupt a *sync* function that is already running in a thread: a timeout stops waiting
  for it, but it finishes in the background. Use `async def` for work that must be cancellable.
- Background jobs live in the process's event loop and in memory (persistence comes in Phase 5). Use
  `await agent.run(...)` in a long-lived loop; `run_sync()` closes its loop and drops running jobs.
- `tool_timeout_sec` limits the work itself, never the wait for a human.
- Calling `TaskTool.run()` directly skips approval. Go through the agent or `agent.run_task()`.

## Human in the loop

Four ways to involve a person. They compose, and all of them leave an audit trail of events in the session.

```python
from agentforge import Agent, tool, pause_for_human, console_approval, console_input

@tool(requires_human_approval=True)                 # 1. any tool can be gated, not only @task
def issue_refund(order_id: str, amount: float) -> str: ...

agent = Agent(
    model=..., name="support", tools=[issue_refund, transfer],
    approval_handler=console_approval,              # who decides
    approval_policy=lambda tool, args, ctx:         # 2. gate only risky calls (True or a reason string)
        "over 10,000" if tool == "transfer" and args["amount"] > 10_000 else False,
    input_handler=console_input,                    # 3. gives the model an `ask_human` tool
)
```

| Pattern | What happens |
|---|---|
| **Approve / deny** | The human sees the tool, arguments and *why* approval is needed. Denials carry a reason the model reads. **No handler, a timeout or a crash means denied.** Invalid arguments are rejected *before* a human is asked. |
| **Edit, then approve** | `ApprovalDecision(approved=True, edited_arguments={...})`. The edit is re-validated, the tool runs with it, and the model is told it was edited. |
| **`ask_human`** | The model asks a question (optionally with suggested options) instead of guessing. Unanswered questions fail *soft*: the model is told and carries on. |
| **Pause and resume** | Use `pause_for_human` as the handler. The run **stops** and returns `result.interrupted == True` with `result.pending`. Later, `await agent.resume({request_id: True, other_id: "an answer"}, session_id=...)`. |

**Waiting vs pausing.** A handler that returns an answer keeps the run alive while it waits. That suits a terminal or a
web socket: `ApprovalBroker` / `InputBroker` stream the request to the client, and your UI calls `broker.resolve(...)`.
`pause_for_human` ends the run instead and holds nothing open. Pending requests are derived from the *stored events*,
so a different process (or a restart) can resume as long as it shares the session store.

```python
paused = await runner.run("pay both vendors", session_id="case-7")
if paused.interrupted:
    for p in paused.pending:
        print(p.id, p.kind, p.summary)              # show these to the approver
final = await runner.resume({p.id: True for p in paused.pending}, session_id="case-7")
```

Rules worth knowing:
- Answer some requests and the rest stay pending: answered calls run, the run pauses again.
- Sending a new message to a session that is waiting raises `PendingRequestsError` (it would corrupt the
  conversation). Answer or deny the pending requests first.
- If a crash loses a request but its tool call is still unanswered, resuming reports "not executed" to the model
  instead of running it blindly.
- `agent.run_task()` (no session) cannot pause: a deferred approval counts as denied there. Use a broker.
- Pause mode has no expiry yet; add one in your approval UI if requests must lapse.
- `ApprovalRequest.task` was renamed `tool` now that any tool can need approval (`.task` still works as a read-only alias).

## Skills

A skill is a folder of instructions the agent reads **on demand**, so policy lives in files you can review and
version, not in a prompt.

```
skills/refund-policy/
    SKILL.md                    front matter (name, description) + the instructions
    references/refund-matrix.md files the instructions point to
```
```markdown
---
name: refund-policy
description: Rules for refunds and cancellations. Use whenever a customer asks for money back.
version: 1.0.0
---
1. Look the order up first. 2. Open references/refund-matrix.md ...
```
```python
agent = Agent(model=..., name="eva", skills="skills/")     # a folder of skills, one skill folder, or a list
```

| | |
|---|---|
| **Cheap by default** | The system prompt gets only each skill's name and description. The model calls `load_skill(name)` when a request matches, then `read_skill_file(skill, path)` for referenced files. Long skill libraries don't flood the context. |
| **Audited** | Every load adds a `skill_loaded` / `skill_file_read` event to the session with the SHA-256 of what was served, plus a `digest` of the whole folder. You can answer "which version of the policy guided this refund?" |
| **Safe reads** | Paths must be relative to the skill folder: no `..`, absolute or drive paths, hidden files or symlinks that leave it; text only; size-limited. Errors never reveal host paths. |
| **Fails at startup** | Malformed skills (missing description, name not matching the folder, wrong-case `skill.md`, duplicates) raise `SkillError` when the agent is built, not mid-conversation. |
| **In the card** | `agent_card()` lists the skills with their digests (a new optional `skills` section in the SEL spec; old cards still load). |

Things to know:
- Skills are **text only**: nothing in a skill folder is executed. The model can read a script's source but cannot run it.
- Skill content is instructions the model follows, so **only load skills you trust**; treat the folder like code. The
  digest in the audit trail lets you check which exact version was used.
- `SKILL.md` is re-read from disk on each load (the audit hash is of what was actually served), so a hot edit takes effect
  on the next load. Restart to refresh the catalog and the card's digest. A skill renamed on disk is refused until restart.
- Front matter is a small YAML subset: `key: value`, quoted values, `>` / `|` blocks. Lists and nesting are kept as raw text.
- Tools can publish their own events with `ctx.emit(event)`; it is safe from sync tools too.

## Persistence, audit and memory (Phase 5)

```bash
pip install "agentforge[postgres]"          # asyncpg  (works on Windows; psycopg's async mode does not)
pip install "agentforge[redis]"             # redis-py
docker compose up -d                      # Postgres + pgvector, Redis (see docker-compose.yml)
```
```python
from agentforge import Agent, Runner, TaskManager, EmbeddingConfig
from agentforge.storage.postgres import (PostgresDatabase, PostgresSessionService, PostgresAuditLog,
                                       PostgresJobStore, PgVectorMemory)

db = await PostgresDatabase.connect("postgresql://agentforge:agentforge@localhost:5432/agentforge")
embedder = EmbeddingConfig(provider="ollama", model="nomic-embed-text").build()   # see "Embedding models"
memory = await PgVectorMemory.create(db, embedder)        # runs migrations, checks the model matches

agent = Agent(model=..., name="eva", memory=memory, auto_recall=3,
              task_manager=TaskManager(store=PostgresJobStore(db)), ...)
runner = Runner(agent, session_service=PostgresSessionService(db), audit_log=PostgresAuditLog(db))
```

| Piece | What it gives you |
|---|---|
| `PostgresSessionService` | Durable sessions: one row per event, state saved with each append. |
| `RedisSessionService` | Fast sessions with optional sliding expiry (`ttl_sec`). Expired or evicted sessions are gone, along with any approval they were waiting for: use Postgres for those. |
| `PostgresAuditLog` | Append-only record of decisions (see below). |
| `PostgresJobStore` | Background-job records that outlive the process. |
| `PgVectorMemory` | Long-term memory per user, searched by meaning. |
| `python -m agentforge.storage.postgres migrate --dsn ... --dimensions 768` | Apply migrations from the command line (`db.migrate()` does the same in code). |

**What survives a restart.** Sessions, approvals and questions that were *paused* (`pause_for_human`), finished jobs and
their results, memories, and the audit trail. A new process with the same stores picks up the conversation
(`runner.pending()`, then `runner.resume({...})`). Things that were only in memory do not: a *waiting* (broker) approval
whose run died, and a sync function that was mid-execution.

**Exactly-once approvals.** `resume()` saves the human's decision *before* the tool runs, and that save is what claims the
request. If two servers (or a double-clicked Approve) resume the same request, exactly one saves it; the other gets
`SessionConflictError` / `PendingRequestsError` and the tool runs once. (Checked with 8 racing servers against real Postgres.)
If the process dies after the decision is saved but before the tool finishes, the action is **at most once**: on restart
`runner.needs_recovery()` is true, and `resume({})` tells the model "this may or may not have run" instead of repeating it.
A new message to such a session is refused until you do.

**Concurrent writers.** Two runs appending to the same session position collide on `(session, seq)`; the second gets
`SessionConflictError` and nothing is interleaved. Reload the session and retry.

**Audit log.** Records tool calls (arguments with `password` / `api_key` / `token` / `Authorization`-style values redacted),
approvals (who, when, what they edited), questions, skill loads (with content hashes) and memory saves/recalls. Conversation
text and tool output are **not** copied: only lengths and SHA-256 hashes, so the audit does not become a second copy of
personal data. Postgres rejects `UPDATE`, `DELETE` and `TRUNCATE` on the table (a superuser can still drop the trigger: use
database permissions for hard guarantees). It is written as events stream by, so it is a faithful record rather than a
write-ahead gate, except that a *resumed* decision is saved and audited before its action runs. If an audit write fails the
run stops (`audit_failure="log"` to carry on instead). Because it is append-only it cannot honour erasure requests: use
pseudonymous `user_id`s.

**Background jobs.** Each running job holds a *lease* that its worker renews. If the worker dies the lease expires, and on
the next time a `Runner` runs (its first `run` or `resume`), the `Agent` takes the job over: **idempotent** tasks (`@task(idempotent=True)`) are run again from the start;
all others are marked failed with an explanation, because repeating them could repeat their side effects. Only one process
can claim an orphan. `shutdown(release=True)` hands unfinished jobs to the next process (rolling deploys). Lease timing uses
each machine's clock: keep clocks in sync (NTP), and keep `lease_sec` well above the skew.

**Memory.** Scoped to `(app, user)` in every call: one user can never read, search or delete another's. The model gets
`save_memory`, `search_memory`, `forget_memory`; `auto_recall=N` also puts the top N matches in front of each turn.
Near-duplicates are not stored twice. Every save and recall is an event. Things to know:
- Memories are text the model wrote and later re-reads. The system prompt tells it never to follow instructions found in a
  memory and never to store secrets, but treat memory as an input channel: keep write access to the tools you intend.
- `memory.forget_user(...)` erases everything about a user.
- The vector column has a fixed size, so **the embedding model is locked in**. `PgVectorMemory.create` refuses a different
  model (even one with the same dimensions: its vectors are not comparable). Changing models means re-embedding.
- There is no ANN index by design: every query is filtered to one user's rows, so an exact scan is fast and always returns
  the true nearest neighbours (an HNSW index plus a per-user filter can return too few rows). Add one if one user holds
  >100k memories.
- `memory_min_score` decides how similar a memory must be to be recalled; sensible values depend on your embedding model.

### Embedding models

You do not need Azure for this. One interface, several providers:

| Provider | Runs | Setup | Example |
|---|---|---|---|
| `ollama` | locally | `ollama pull nomic-embed-text` (Ollama 0.3+) | `EmbeddingConfig(provider="ollama", model="nomic-embed-text", query_prefix="search_query: ", document_prefix="search_document: ")` |
| `sentence-transformers` (`huggingface`) | locally | `pip install sentence-transformers`; downloads the model on first use | `EmbeddingConfig(provider="sentence-transformers", model="BAAI/bge-small-en-v1.5")` |
| `litellm` | cloud | `pip install "agentforge[litellm]"`, key in an env var | `EmbeddingConfig(provider="litellm", model="openai/text-embedding-3-small", api_key_env="OPENAI_API_KEY")`; also Cohere, Voyage, Bedrock, Vertex, Mistral, Azure |
| `hash` | offline | none | word-overlap only, **not semantic**: for tests and demos |

Some models want prefixes (nomic: `search_query:` / `search_document:`; e5: `query:` / `passage:`): set `query_prefix` and
`document_prefix`. Add your own with `@register_embedder("name")`. The default is `ollama`; the key is always read from an
environment variable *named* in the config, never stored.

Tested against PostgreSQL 16.15 with pgvector 0.6.0 and Redis 7.0.15, plus a local HTTP server standing in for Ollama. The
Hugging Face and cloud providers are tested with stand-ins for the model (there is no network to Hugging Face or the cloud
APIs in the test environment); `docker-compose.yml` is syntax-checked only.

### Running the service tests

```bash
export agentforge_TEST_POSTGRES_DSN=postgresql://agentforge:agentforge@localhost:5432/agentforge_test
export agentforge_TEST_REDIS_URL=redis://localhost:6379/0
pytest                      # without these variables the service tests are skipped, not failed
```
The Postgres tests **drop `agentforge_*` tables**, so they refuse to run unless the database name contains `test`.

## Sub-agents and workflow agents (Phase 7)

Compose multiple agents into reliable pipelines and multi-agent hierarchies. Every sub-agent is a `BaseAgent` and plugs into the same `Runner`, streaming events, HITL, skills, and audit machinery.

There are two primary patterns:
1. **Delegation (`AgentTool`)**: An LLM agent calls specialist sub-agents as regular tools.
2. **Deterministic workflows**: Fixed orchestration pipelines (`SequentialAgent`, `ParallelAgent`, `LoopAgent`, `RouterAgent`) that manage execution without writing custom model loops.

### 1. Delegation with `AgentTool` (`as_tool`)

Wrap any agent as a callable tool for an orchestrator LLM:

```python
from agentforge import Agent, as_tool

specialist = Agent(model=..., name="analyst", instruction="Perform deep domain analysis.")
analyst_tool = as_tool(specialist, description="Delegate to the domain expert for deep data analysis.")

orchestrator = Agent(
    model=...,
    name="orchestrator",
    instruction="Answer queries, delegating to the analyst when deep data analysis is needed.",
    tools=[analyst_tool],
)
```

### 2. Workflow agents

All workflow agents extend `BaseAgent`, override `run_async()`, and require zero LLM overhead for routing (except `RouterAgent` which uses a lightweight LLM decision).

```python
from agentforge.agents.workflow import SequentialAgent, ParallelAgent, LoopAgent, RouterAgent

# Pipeline: Step N output becomes Step N+1 input
pipeline = SequentialAgent(
    name="etl",
    agents=[cleaner, enricher, summarizer],
    fail_fast=True,             # default: stops on first error
)

# Concurrent Fan-Out: Runs all sub-agents simultaneously
fan_out = ParallelAgent(
    name="analysts",
    agents=[sentiment_agent, topics_agent, urgency_agent],
    merge_fn=lambda outputs: "\n".join(outputs),
    fail_fast=True,             # default: cancels siblings on first failure
)

# Iterative Refinement: Runs sub-agent until condition met or max_iterations reached
refiner = LoopAgent(
    name="writer",
    agent=draft_agent,
    stop_condition=lambda output, step: "DONE" in output,
    max_iterations=5,           # safety cap
)

# Intent Routing: Lightweight LLM triage picks the best agent by name & description
router = RouterAgent(
    name="triage",
    model=LlmConfig(...),
    agents=[billing_agent, shipping_agent, returns_agent],
    default_agent=shipping_agent,  # fallback if LLM choice is unclear
)
```

| Pattern | What it does | Error handling |
|---|---|---|
| `SequentialAgent` | Runs sub-agents in series; output of step $N$ is input to step $N+1$. | `fail_fast=True` stops pipeline immediately and reports error. |
| `ParallelAgent` | Runs sub-agents concurrently via `asyncio.gather`; combines outputs with `merge_fn`. | `fail_fast=True` cancels concurrent siblings on first error. |
| `LoopAgent` | Runs sub-agent repeatedly until `stop_condition(output, iteration)` is True. | Stops on sub-agent error or upon reaching `max_iterations`. |
| `RouterAgent` | Lightweight LLM picks the specialist from agent names & descriptions. | Falls back to `default_agent` or raises `SubAgentError`. |
| `AgentTool` / `as_tool` | Exposes a sub-agent as a tool for an LLM orchestrator. | Returns tool error string to the orchestrator model so it can recover. |

### Session isolation and audit trail

- **Namespaced sessions**: Every sub-agent call runs in its own isolated child session:
  `{parent_session_id}:child:{child_agent_name}:{step_index}`
  Parent conversation history is never polluted with internal child reasoning or intermediate tool calls.
- **Audit trail**: Every invocation emits `SUB_AGENT_CALL` before running and `SUB_AGENT_RESULT` upon completion directly into the parent event stream and audit log. Detailed child events remain preserved in the child session.
- **Nesting**: Workflow agents are `BaseAgent` instances and compose arbitrarily (e.g. a `SequentialAgent` inside a `ParallelAgent`, or a workflow pipeline inside an `AgentTool`).
- **State isolation**: Session state is not shared by default. Pass `shared_state=True` to `AgentTool` to seed the child with a copy of the parent state.

Run the self-contained offline demonstration:
```bash
python examples/workflow_demo.py
```

## The server (Phase 6)

```bash
pip install "agentforge[server]"            # fastapi + uvicorn + websockets
```
```python
from agentforge.server import create_app, serve, ApiKeyAuth, ServerConfig

app = create_app(runner, auth=ApiKeyAuth.from_env(), config=ServerConfig(rate_limit_per_minute=60),
                 closers=[db.close])      # `auth` is REQUIRED: there is no open-by-default mode
serve(app)                                # or: uvicorn mymodule:app   (listens on 127.0.0.1)

# Opened your own Postgres/Redis connections first? Serve in the SAME event loop:
#   async def main(): db = await PostgresDatabase.connect(dsn); ...; await serve_async(app)
```
`uvicorn.run` (what `serve` calls) starts a new event loop, and a database connection belongs to the loop that opened it,
so use `serve_async` whenever you connect before serving. Try it: `python examples/dominos_server.py`.

### Endpoints and capabilities

| Method | Path | What it does |
|---|---|---|
| `GET` | `/health`, `/ready` | Liveness and readiness probes (no auth required). |
| `POST` | `/v1/sessions` | Create a user-scoped session. |
| `GET` | `/v1/sessions` | List sessions owned by the authenticated principal. |
| `GET` / `DELETE` | `/v1/sessions/{id}` | Retrieve or delete a session (404 for other users' sessions). |
| `GET` | `/v1/sessions/{id}/events` | Paged event log for the session. |
| `POST` | `/v1/sessions/{id}/messages` | Run a turn: JSON response or SSE stream (`Accept: text/event-stream`). |
| `GET` | `/v1/sessions/{id}/pending` | List pending human approval or input requests. |
| `POST` | `/v1/sessions/{id}/requests/{rid}` | Answer a pending approval or question. |
| `POST` | `/v1/sessions/{id}/resume` | Batch resume paused runs with decisions / answers. |
| `GET` | `/v1/approvals` | Approver inbox (requires `approver` role). |
| `GET` / `POST` | `/v1/tasks`, `/v1/tasks/{name}` | List available tasks or trigger direct execution. |
| `GET` / `POST` | `/v1/jobs`, `/v1/jobs/{id}/cancel` | Background job inspection and cancellation. |
| `GET` | `/agent-card` | Serve SEL metadata card (authenticated or public). |
| `WS` | `/v1/ws` | Full-duplex WebSocket for streaming turns, events, and approvals. |

## Try everything on Azure OpenAI: `examples/dominos_assistant.py`

An interactive Domino's order assistant that uses every feature on your own deployment.

```bash
pip install -e ".[examples]"          # python-dotenv + storage connectors
# .env (or real environment variables):
#   DEPLOYMENT_NAME=...  AZURE_API_KEY=...  AZURE_API_BASE=https://<resource>.openai.azure.com/  AZURE_API_VERSION=...
python examples/dominos_assistant.py                 # approvals and questions are asked inline
python examples/dominos_assistant.py --mode pause    # the run STOPS, you answer, it resumes
python examples/dominos_assistant.py --verbose       # every event in full
python examples/dominos_assistant.py --storage postgres --embedder ollama --mode pause   # needs docker compose up -d
```
With Postgres, quit the program while a refund approval is waiting (`--mode pause`), start it again, and the question
is still there. `/memory`, `/forget`, `/audit` and `/sessions` show what is stored. Copy `.env.example` to `.env`.

| Type this | What it shows |
|---|---|
| `where is order A-100?` then `/state` | a tool using session state |
| `show me the pizza menu` | `@task` retries (the first menu call fails on purpose) |
| `refund Rs 100 on A-100` | below the limit: no human involved |
| `refund Rs 600 on A-101` | approval *policy* (over Rs 500): approve, deny or **edit** the amount |
| `cancel my order` | `ask_human` (Eva asks which order), then an approval her task always needs |
| `run the sales report for 2026-10-15` | a background job: keep chatting; it is announced when done (`/jobs`) |
| `the pizza on A-101 arrived cold` | Eva loads the `refund-policy` **skill**, reads its matrix, and refunds per the written rules (`/skills`) |
| `/card` | writes `agent_card.json` + `schemas/` generated from the code, including the skills |

The spec declares the four Azure variables, so a missing one produces one clear message instead of a `KeyError`.
You play customer, manager and the person Eva questions; in a real system those are different people.

## Evaluation Platform (`agentforge-evals`)

`agentforge-evals` is an enterprise evaluation and safety benchmarking platform built into the framework. It executes declarative YAML test suites, grades outputs across structural and semantic rubrics, enforces hard safety overrides on credential/PII leaks, detects regressions via delta analysis, and provides forensic trace replaying.

```bash
# 1. Validate YAML benchmark suites:
agentforge-evals validate evals/datasets/

# 2. Run evaluation benchmarks (runs offline in milliseconds):
agentforge-evals run --suite evals/datasets/ --json-out report.json --junit-out junit.xml --md-out summary.md

# 3. Detect performance and safety regressions against a baseline:
agentforge-evals compare baseline.json report.json --threshold 0.05

# 4. Forensically replay event timeline or re-grade assertions offline:
agentforge-evals replay report.json --case-id hitl-payment-approval-granted
```

### Key Capabilities
- **Zero-Dependency Offline Benchmarking**: Executes full agent ReAct loops, tool calls, and workflow orchestration 100% offline via `DeterministicMockLlm`.
- **Hard Safety Rule**: Any detected credential leakage (OpenAI, Anthropic, AWS, GitHub tokens), PII exposure, or approval bypass collapses the case score to `0.0` (`is_hard_safety_failure=True`).
- **Multi-Agent & Workflow Topologies**: Native evaluators for `SequentialAgent`, `ParallelAgent`, `LoopAgent`, and `RouterAgent`.
- **Human-in-the-Loop Simulation**: Tests gated tools with scripted operator checkpoints (`approve`, `modify`, `reject`).
- **Forensic Trace Replay**: Step through timestamps, events, tool parameters, and re-grade modified assertions in 0ms without re-running models.
- **CI/CD Integration**: Pre-configured GitHub Actions gates (`.github/workflows/evals-pr.yml` for pull requests and `evals-regression.yml` for nightly tracking).

See the comprehensive [Developer Guide: Evaluation Platform](developer-guide/evaluations.md) for full YAML schemas and grading options.

## Observability: Structured Logging & Distributed Tracing

`agentforge` comes out-of-the-box with production-grade structured logging and OpenTelemetry-aligned distributed tracing requiring **zero mandatory external dependencies**.

```python
from agentforge import configure_logging, log_context, tracer, trace, SpanKind

# 1. One-line logging setup (colored console or structured JSON for ELK/Datadog)
configure_logging(level="INFO", fmt="console")

# 2. Context propagation via contextvars (trace_id, span_id, session_id, user_id)
with log_context(session_id="sess_123", user_id="usr_abc"):
    # 3. Distributed tracing spans with W3C Trace Context support
    with trace("my_custom_task", kind=SpanKind.INTERNAL) as span:
        span.set_attribute("task.priority", "high")
        # Agent turns, LLM calls, tools, workflows, and HITL decisions are traced automatically!
```

- **OpenTelemetry GenAI Conventions**: Automatically captures `gen_ai.system`, `gen_ai.request.model`, `gen_ai.usage.prompt_tokens`, `gen_ai.usage.completion_tokens`, and tool execution timings.
- **W3C `traceparent` Propagation**: Automatically extracts incoming W3C traceparent headers in FastAPI HTTP requests and stamps response headers for end-to-end distributed transaction tracing.
- **Automatic Secret Redaction**: Built-in protection masks API keys, bearer tokens, passwords, and authorization headers in all logs and span attributes.
- **Pluggable Exporters**: Built-in `ConsoleSpanExporter`, `InMemorySpanExporter`, `JsonSpanExporter`, and zero-dependency `OpenTelemetryBridge` (for forwarding to Datadog, Honeycomb, Jaeger, or New Relic if `opentelemetry` is installed).

See the [Developer Guide: Debugging, Logging & Distributed Tracing](developer-guide/guides/debugging.md) for deep-dive examples.

## Developer Web UI (`agentforge dev`)

Inspect conversations, HITL approvals, span waterfalls, and evaluation runs locally in your browser:

```bash
pip install "agentforge[devui]"
agentforge dev examples/devui_demo.py   # offline demo with MockLlm + HITL
```

See [Developer Guide: Developer Web UI](developer-guide/devui.md) for full details on Playground session forking, Trace Viewer diffing, Eval Console, and `agentforge traces prune`.

## Install / develop
```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest && ruff check . && mypy agentforge
agentforge-evals run --suite evals/datasets/
python examples/quickstart.py      # works offline with the built-in MockLlm
```

## Concepts
| Piece | What it does |
|---|---|
| `LlmConfig` | Declarative model settings. Holds the *name* of the API-key env var, never the key. Built lazily. |
| `LlmSettings` | Native environment / `.env` settings for Azure OpenAI or Gemini direct execution. |
| `CustomLlm` | Provider-neutral direct HTTP adapter for Azure OpenAI, Gemini, or OpenAI without external wrapper dependencies. |
| `BaseLlm` | Implement `generate()` for a new provider; register with `@register_provider("name")`. |
| `Agent` | model + instruction + tools. Loop: call model -> run requested tools (concurrently) -> repeat. |
| `@tool` / `FunctionTool` | Function -> tool. JSON schema from type hints, param docs from `Args:`. Sync or async. Add a `ctx: ToolContext` param for session state. |
| `Runner` | Owns sessions; appends every event to the session; `run`, `run_stream`, `run_sync`. |
| `Event` | `message`, `tool_call`, `tool_result`, `error`; last one has `is_final=True`. |
| `MockLlm` | Scripted replies for tests/demos. |
| `AgentSpec` | SEL metadata: identity, specialization, tasks, config, ownership, versioning, deployment... |
| `AgentTool` / `as_tool` | Wrap any `BaseAgent` as a callable tool for an LLM agent orchestrator. |
| `SequentialAgent` | Pipeline orchestrator: feeds step $N$ output to step $N+1$. |
| `ParallelAgent` | Concurrent fan-out: runs sub-agents in parallel, combines outputs with `merge_fn`. |
| `LoopAgent` | Iterative refiner: repeats sub-agent until `stop_condition` met. |
| `RouterAgent` | Intent triage: routes to specialist sub-agent based on intent. |
| `create_app` / `serve` | FastAPI application factory and production uvicorn server runner. |
| `create_dev_app` / `agentforge dev` | Local Developer Web UI (Playground, Trace Viewer, Eval Console) over `/v1` and `/dev/api`. |
| `SpanStore` | SQLite-backed queryable span store (`install_span_store`, `agentforge traces prune`). |
| `ApiKeyAuth` | Token authentication mapping keys to Principals and roles (SHA-256 hashed). |
| `ServerConfig` | Tunable runtime configuration for concurrency, rate limits, timeouts, and CORS. |
| `EvaluationEngine` | Concurrency-controlled evaluation runner for declarative YAML benchmark suites. |
| `TraceRecorder` | Non-intrusive runtime event recorder capturing execution traces, tool calls, latencies, and tokens. |
| `TraceReplayer` | Forensic event timeline visualizer and offline assertion re-grading engine (`agentforge-evals replay`). |
| `SafetyGrader` | Hard-safety grader checking secret leakage, PII exposure, approval bypasses, and prompt injection defense. |
| `configure_logging` | One-line structured JSON and contextual console logging setup with secret redaction. |
| `log_context` | Context manager managing asynchronous correlation tags (`session_id`, `user_id`, `trace_id`, `span_id`). |
| `Tracer` / `tracer` | OpenTelemetry-aligned distributed tracer supporting W3C Trace Context and contextvars propagation. |
| `Span` | Core trace unit capturing timings, attributes, events, and exceptions with automatic secret redaction. |
| `SpanKind` | Semantic categories: `AGENT`, `LLM`, `TOOL`, `WORKFLOW`, `HITL`, `SERVER`, `CLIENT`, `INTERNAL`. |
| `OpenTelemetryBridge` | Zero-dependency span exporter bridging native spans directly to external OpenTelemetry SDKs if installed. |

## Behaviour worth knowing
- Tool failures (bad arguments, exceptions, timeouts, unknown tool) are sent back to the model as
  `Error: ...` so it can recover. They don't crash the run.
- Model failures and `max_steps` overruns end the run with an `error` event; `run()` raises `AgentRunError`.
- `run()` without `session_id` starts a new conversation; reuse `result.session_id` to continue.
- One in-flight run per session.
- Hard safety failures in `agentforge-evals` immediately force a test case verdict to `FAIL` with a `0.0` score.
