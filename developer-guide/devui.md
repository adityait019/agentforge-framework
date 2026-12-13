# Developer Web UI (`agentforge dev`)

The Developer Web UI (**Dev Console**) provides a local browser interface for testing agents interactively, inspecting distributed traces, and running or comparing evaluations — built directly over `agentforge`'s event-sourced sessions and `SpanStore`.

---

## 1. Installation & Quick Start

Install the `devui` extra (includes FastAPI, Uvicorn, and WebSockets; no Node.js toolchain required):

```bash
pip install "agentforge[devui]"
```

Launch the console against any `Agent`, `Runner`, `FastAPI` app, factory callable, or `.py` file:

```bash
# Offline demo (uses MockLlm — no API key needed)
agentforge dev examples/devui_demo.py

# Target an explicit module:symbol with hot reload
agentforge dev my_app.agent:root_agent --reload --port 8787

# Load a custom .env and model pricing table
agentforge dev examples/dominos_assistant.py --env-file .env --prices prices.json
```

When `--reload` is not needed and `:symbol` is omitted, `agentforge dev` checks `app`, `runner`, `root_agent`, and `agent` in order.

---

## 2. Security & Production Guarantees

- **Loopback only by default:** `agentforge dev` uses `DevAuth` (accepts any bearer token) and refuses non-loopback hosts — including `0.0.0.0` — unless `--unsafe-public` is explicitly passed.
- **Opt-in content capture:** `agentforge dev` enables prompt/completion and tool-result span capture (`AGENTFORGE_TRACE_CONTENT`) and shows a visible banner while active. Pass `--no-capture` to disable storing message content in `traces.db`.
- **Console HITL guard:** Agents configured with blocking `console_approval` or `console_input` handlers are automatically switched to `pause_for_human` (`--hitl-mode pause`, default) so the browser UI can resolve approvals and questions without deadlocking terminal stdin. Pass `--hitl-mode keep` to preserve original handlers.
- **Redaction:** Tool arguments and span attributes pass through `redact()`, masking `password`, `api_key`, `token`, and `Authorization`-style keys.

---

## 3. Views

### Playground (`#/playground`)
- **Sessions & Initial State:** Create sessions (with optional initial `Session.state` JSON), switch conversations, or delete old sessions.
- **Streaming Turns & HITL:** Messages stream live over SSE. Paused `approval_request` and `ask_human` prompts render inline with editable JSON arguments, approve/deny actions, and suggested options.
- **Fork, Edit & Re-run:** Fork at any settled turn boundary (`Fork before`), `Edit & resend` any earlier user turn, or `Re-run last turn` to test non-determinism. Mid-history forks default to resetting `Session.state` (with a warning if state was present).
- **4-Tab Live Inspector:** Inspect **Tools** (calls, results, token totals), **State** (`Session.state` JSON + `skill_loaded` SHA-256 digests), **Jobs** (background `@task` jobs + cancel), and **Agent** introspection (`/dev/api/agent`).
- **Save as Eval Case:** Draft a validated `EvalCase` YAML directly from any Playground session.

### Trace Viewer (`#/traces`)
- **Waterfall & Tree:** Filter traces by status (`ok` / `error`), `session_id`, or time window; click any turn or tool call in Playground to deep-link straight to `#/traces/{trace_id}?span={span_id}`.
- **Span Inspector:** View prompts, completions, tool arguments, tool results (falling back to joined session events when content capture is off), token counts, cost (`--prices`), truncation (`omitted`) / redaction indicators, and `SUB_AGENT_CALL` child-session drill-down.
- **Trace Diff:** Select any two traces to compare duration, span count, error count, token deltas, and step-by-step tool sequence differences.

### Eval Console (`#/evals`)
- **Datasets & Runs:** Browse and validate YAML suites under `benchmarks/`, trigger a single-case `Run 1x` check or a multi-trial suite run against the hosted agent (`target_agent=runner.agent`), stream progress via SSE, or cancel in-flight runs.
- **Shared CI Gates:** Uses `agentforge/evals/gates.py` (`all`, `regression`, `capability`, hard safety exit code `2`) so UI verdicts match `agentforge-evals`.
- **Debug & Re-grade:** Inspect per-grader verdicts, open the span tree via `tracer_trace_id`, run offline `TraceReplayer` re-grades (badged as excluding `OutcomeGrader`), import JSON reports from `evals_out/`, or **Debug in Playground** by seeding a live session from a failed trace.

---

## 4. Trace Retention CLI

Prune old spans from `.agentforge/traces.db`:

```bash
agentforge traces stats
agentforge traces prune --older-than 7d
agentforge traces prune --older-than 24h --db .agentforge/traces.db
```
