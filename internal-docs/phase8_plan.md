# Phase 8: Developer Web UI (Dev Console) — Design Plan

## Overview

Phase 8 adds a **lightweight, local web UI for developers**: chat with an agent, inspect every
step it took, and run and compare evaluations — without leaving the browser.

The UI is deliberately thin. agentforge is already event-sourced (every action is an immutable
`Event`), already emits OpenTelemetry-style spans, and already ships a FastAPI server and an
evaluation platform. The console is a **viewer over data the framework already produces**, plus a
small number of additions to make that data queryable. The pattern stays true to the core rules:

- Sessions stay the source of truth for *what was said and done*; spans are the source of truth for *how long it took and what it cost*. Each `Event` carries `trace_id` + `span_id`, which is the join key between the two.
- The UI talks to the **public `/v1` API wherever it can** (dogfooding). A separate `/dev/api` router exists only for what `/v1` does not offer.
- Nothing here is on by default in production: the console is an optional extra, binds to loopback, and content capture is opt-in.

---

## Status

| Part | Scope | Status |
|---|---|---|
| 8.1 | Observability foundation (core, no UI) | **Done** — `phase1-observability.patch` (+39 tests) |
| 8.2 | Dev API (`/dev/api`) | **Done** (`v0.8.1`) |
| 8.3 | Playground | **Done** (`v0.8.2`, includes `agentforge dev` skeleton) |
| 8.4 | Trace viewer | **Done** (`v0.8.3`) |
| 8.5 | Eval console | **Done** (`v0.8.4`) |
| 8.6 | Packaging, hardening, docs | **Done** (`v0.8.5`) |

---

## What the Framework Already Had (and What Was Missing)

| Area | Already present | Gap found in code review | Closed by |
|---|---|---|---|
| Events | `Event.trace_id` / `span_id` set automatically | `EventOut` dropped them, plus `usage`, `error`, tool-call arguments | 8.1 |
| Spans | OTel-style `Span`, kinds `agent/llm/tool/workflow/hitl`, Console/InMemory/JSON/OTel exporters | Default exporter only logs at debug level; nothing queryable | 8.1 |
| Span content | Tool *arguments* on tool spans | No prompt/response/tool result; cost constant defined but never set | 8.1 |
| Persistence of ids | Postgres/Redis store `event.model_dump_json()` | — (verified; test added) | 8.1 |
| Evals | YAML datasets, multi-trial, graders, `TraceReplayer`, reports, `run_cases(target_agent=…)` | Result trace ids (`trc_…`) unrelated to tracer ids; recorder never read token usage (0 tokens / $0) | 8.1 |
| Server | Sessions, events, pending, approvals, resume, jobs, SSE, WS, agent card | One `Runner` per process; sessions listed per user; no static file serving; `/resume` is JSON-only (WS streams); `SERVER` span closes on SSE header flush | 8.2 |
| CLI | `agentforge-evals` | No `agentforge` command | 8.6 |

---

## Architecture

```mermaid
flowchart LR
    Browser[Dev Console SPA] -->|/v1 REST + SSE| Server
    Browser -->|/dev/api| DevRouter
    subgraph Process[agentforge dev]
        Server[create_app: /v1] --> Runner
        DevRouter[Dev router] --> Runner
        DevRouter --> SpanStore[(SpanStore: traces.db)]
        DevRouter --> EvalStore[(EvalStore: evals.db)]
        DevRouter --> Engine[EvaluationEngine]
        Runner --> Tracer
        Tracer --> StoreExporter[StoreSpanExporter] --> SpanStore
        Runner --> Sessions[(Session service)]
        Engine -->|target_agent = runner.agent| Runner
    end
```

Join model for the trace viewer:

```
Session events ──(trace_id, span_id)──▶ Spans        what was said / done  ↔  timing, tokens, cost
Eval CaseResult ─(metadata.tracer_trace_id)─▶ Spans   pass/fail verdicts    ↔  full span tree
SUB_AGENT_CALL ──(child session id)──▶ Child session  parent:child:<name>:<n>
```

---

## 8.1 Observability Foundation — DONE

Delivered as `phase1-observability.patch`. All additions are backward compatible.

### Event API (`agentforge/server/models.py`, `routes/sessions.py`, `ws.py`)
`EventOut` gains optional `trace_id`, `span_id`, `error`, `usage`, `role`, `tool_calls`,
`tool_call_id`, `tool_name`. One shared `event_to_out()` replaces two copies (REST/SSE and WS).
Tool-call arguments are passed through `redact()`. The WS wire format (`kind`, `+00:00` timestamp)
is unchanged.

### Span store (`agentforge/tracing/store.py`)
| Symbol | Purpose |
|---|---|
| `SpanStore(path)` | SQLite (WAL), per-call read connections. `get_trace`, `list_traces`, `trace_ids_for_session`, `prune`, `count_spans`, `clear` |
| `StoreSpanExporter` | Non-blocking: spans are serialised on the caller's thread, queued (bounded), written by a daemon thread. Overflow is counted in `.dropped`, never blocks the agent. `flush()`, `drain(timeout) -> bool`, `shutdown()` |
| `install_span_store(path)` | Attach to the global tracer; idempotent per path |
| `TraceSummary` | One row of a trace list: root name, session, duration, span/error counts, tokens, cost |

### Content capture (`agentforge/tracing/content.py`) — opt-in
`configure_content_capture(enabled=True)` or `AGENTFORGE_TRACE_CONTENT=1`. LLM spans then record
`gen_ai.prompt` / `gen_ai.completion`; tool spans record `agentforge.tool.result`. The prompt is
recorded *before* the call so failed calls still show what was sent. Long prompts keep the system
message plus the newest messages, with an explicit "N omitted" marker. Keyed secrets are redacted;
free text is not scanned.

### Cost (`agentforge/tracing/pricing.py`)
No built-in prices (they go stale). `register_model_price(prefix, prompt_per_m, completion_per_m)` or
`load_model_prices(json)`; LLM spans get `gen_ai.usage.cost_usd` only for priced models.

### Evals
Each case run is wrapped in an `eval.case` span (tags: case id, trial, session id); the tracer trace
id is stored in `ExecutionTrace.metadata["tracer_trace_id"]`, one per trial. The recorder now reads
token usage from events (reports previously showed 0 tokens).

---

## 8.2 Dev API (`/dev/api`) — PLANNED

Mounted only in dev mode, by a new router in `agentforge/devui/api.py`. Everything the console can
do with sessions (create, list, delete, events, pending, approvals, resume, SSE turns) uses the
existing `/v1` routes.

| Method | Path | Purpose |
|---|---|---|
| GET | `/dev/api/agent` | Introspection: name, model, instruction, tools (JSON schema), sub-agents, workflow shape, skills, `max_steps`, approval policy. Extends the existing agent card |
| GET | `/dev/api/traces` | Trace summaries; filters `session_id`, `status`, `since`, `limit`, `offset` |
| GET | `/dev/api/traces/{trace_id}` | All spans of a trace, ready to render as tree / waterfall |
| GET | `/dev/api/traces/compare?a=&b=` | Side-by-side trace diff: step count, tool sequence diff, token & latency deltas |
| GET | `/dev/api/sessions/{id}/traces` | Traces for a session (via `trace_ids_for_session`) |
| POST | `/dev/api/sessions/{id}/fork` | Copy history up to a turn boundary into a new session (`state_mode`: `copy_current` \| `empty`, optional `state` override) |
| GET | `/dev/api/evals/datasets` | Dataset tree under `evals/datasets` (+ validate) |
| POST | `/dev/api/evals/runs` | Start a run (case/tag/category/type filters, trials, concurrency, timeout); returns run id |
| GET | `/dev/api/evals/runs` · `/{id}` | List runs · one run |
| GET | `/dev/api/evals/runs/{id}/stream` | SSE progress (fed by `progress_cb`) |
| POST | `/dev/api/evals/runs/{id}/cancel` | Cancel an in-flight background eval run |
| GET | `/dev/api/evals/compare?a=&b=` | Regressions / fixes / deltas between two runs |
| POST | `/dev/api/evals/runs/{id}/cases/{case}/regrade` | Offline re-grade via `TraceReplayer` (no model calls; `OutcomeGrader` excluded) |
| POST | `/dev/api/evals/cases/from-session` | Draft a validated `EvalCase` YAML from a session (or failed trace) for editing before saving |
| POST | `/dev/api/evals/import` | Load an existing report JSON (e.g. from `evals_out/`) |

### Fork semantics
agentforge sessions are event logs, so a fork is `create_session` + `append_event` for
`events[:N]`. Valid cut points are **settled turn boundaries only** (before a user message, or after
a final assistant message), because the runner refuses sessions with unanswered tool calls or pending
HITL requests. "Edit and resend" = fork before user message *k*, then post the edited text. Because
`Session.state` is a mutable snapshot rather than event-sourced, forks at the latest turn default to
`state_mode="copy_current"`, while mid-history forks default to `state_mode="empty"` (with a UI
warning when `session.state` is non-empty and an optional JSON override).

### Server & Streaming Adjustments (8.2)
- **Resumed turn streaming:** `POST /v1/sessions/{id}/resume` currently returns JSON only (whereas `/v1/ws` already streams `runner.resume_stream`). Either drive Playground turns + HITL over `/v1/ws` or add `Accept: text/event-stream` SSE negotiation to `/v1/sessions/{id}/resume` so approved/edited tool calls stream live.
- **SSE `SERVER` span & static caching:** In `agentforge/server/app.py`, the `SERVER` span currently closes as soon as `StreamingResponse` returns headers, before `_sse_stream` runs; end or skip the outer `SERVER` span for streamed responses so `agent.run` spans keep accurate parent timing. Also exclude `/dev` static assets from the global `Cache-Control: no-store` middleware header.

---

## 8.3 Playground — PLANNED

- Session sidebar and chat panel; turns stream via `fetch` + SSE (or `/v1/ws` for unified run + resume streaming).
- Multi-tab live inspector beside the chat:
  - **Tools & Usage:** tool calls with arguments and results, per-call usage, running token and cost total.
  - **State & Skills:** current `Session.state` JSON, `skill_loaded` / `skill_file_read` events with SHA-256 digests.
  - **Jobs:** background `@task` job status and cancellation via `/v1/jobs`.
  - **Agent:** introspection view from `/dev/api/agent` (model, instruction, tools schema, sub-agents, workflow shape).
- HITL: approval and `ask_human` panels driven by `/pending` and `/requests` or `/resume`; approvers can edit arguments. `agentforge dev` guards against `console_approval` / `console_input` hanging stdin (warns or swaps to `pause_for_human` via `--hitl-mode`).
- Actions: new session (with optional initial `state` JSON), fork from message, edit and resend, **re-run last turn** (fork before last user message + resend), deep-link any turn/tool call into the Trace Viewer (`#/traces/{trace_id}?span={span_id}`), save session as eval case (opens YAML draft modal).
- **8.3b (optional):** model / temperature / instruction overrides. Needs an agent factory or clone, so it is deferred past MVP (`--reload` handles Python/instruction edits in the meantime).

---

## 8.4 Trace Viewer — PLANNED

- List with filters (status, session, time, errors only) from `list_traces`.
- Deep-linkable `#/traces/{trace_id}?span={span_id}` waterfall and tree coloured by `SpanKind`; error spans highlighted; detail drawer per span.
- Drawer content: prompt / completion and tool result (captured content, or the joined session event when capture is off), explicit badges when prompt truncation (`N omitted`) or `redact()` masking occurred, tool arguments, tokens, cost, exception events.
- Drill-down: `SUB_AGENT_CALL` opens the child session (`parent:child:<name>:<n>`).
- **Trace Diff:** side-by-side comparison of two traces (`a` vs `b`) showing step count, tool-call sequence diff, token delta, and latency delta.
- Actions: export trace JSON (same shape as `JsonSpanExporter`), save as eval case.

---

## 8.5 Eval Console — PLANNED

- Dataset browser with validate; **single-case quick run** (1 case, 1 trial) as well as full filtered run form (tags, categories, `eval_type`, trials, concurrency, timeout) with a cost warning (`cases × trials`) and low-concurrency guidance for stateful agents.
- Run executes as a cancellable background task (`POST /dev/api/evals/runs/{id}/cancel`) in the dev process. **The hosted agent is evaluated directly**: `run_cases(..., target_agent=runner.agent)` already exists, so no engine change is needed (the `agentforge-evals` CLI simply does not expose it).
- Results table: pass/fail, score, pass@k, pass^k, consistency, safety flag, `error_category` distribution. Case detail: per-grader breakdown across all 6 graders (`DeterministicGrader`, `OutcomeGrader`, `SafetyGrader`, `SemanticSimilarityGrader`, `LLMJudgeGrader`, `FaithfulnessGrader`) with assertion diffs and judge rationale, link to the span tree via `tracer_trace_id`, and **"Fork failed trace into Playground"** to seed a live session for interactive debugging.
- Offline re-grade via `TraceReplayer` clearly badged as excluding `OutcomeGrader` (since no live environment is re-evaluated).
- Compare two runs: regressions, fixes, score / latency / token / cost deltas; plus editable YAML draft modal for `POST /dev/api/evals/cases/from-session`.
- **Shared gate logic:** extract the CI gate rules from `evals/cli.py:cmd_run` (hard safety → exit 2; `regression` / `capability` / `all`) into `evals/gates.py` so the CLI and the UI report the same verdict.
- Import existing report JSON from `evals_out/`, so CI artifacts open in the UI.

---

## 8.6 Packaging, Hardening, Docs — PLANNED

- `agentforge dev <target> [--port 8787] [--reload] [--env-file .env] [--prices prices.json] [--hitl-mode pause|keep]` console script. `<target>` accepts `module:symbol`, `module` (auto-detecting `root_agent` / `agent` / `app`), or a `.py` file path, resolving `Agent`, `Runner`, `FastAPI`, or a sync/async factory.
- Startup installs `install_span_store` (and re-attaches on `--reload` worker boot), enables content capture (with a visible banner), loads `.env` and optional pricing JSON via `load_model_prices()`, checks/adapts console HITL handlers, starts the server with `DevAuth`, and opens the browser.
- **Loopback only.** `serve()` today only *warns* on non-loopback hosts (and `_LOOPBACK` in `app.py` includes `0.0.0.0`); `agentforge dev` refuses any non-loopback host including `0.0.0.0` unless `--unsafe-public` is passed.
- Frontend: Preact + htm, vendored under `agentforge/devui/static/`, no Node toolchain for users. (If a build step is preferred: Vite with a committed `dist/` — same layout.)
- Optional extra: `devui = ["agentforge[server]"]` in `pyproject.toml`.
- Retention command wrapping `SpanStore.prune`; docs page `developer-guide/devui.md`; update `guides/debugging.md` and the README table; example using `dominos_assistant`.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `agentforge/tracing/store.py` | **Done** — `SpanStore`, `StoreSpanExporter`, `install_span_store`, `TraceSummary` |
| `agentforge/tracing/content.py` | **Done** — opt-in content capture |
| `agentforge/tracing/pricing.py` | **Done** — price registry |
| `agentforge/tracing/semantic.py`, `__init__.py` | **Done** — new constants and exports |
| `agentforge/agents/llm_agent.py` | **Done** — content, result, cost on spans |
| `agentforge/server/models.py`, `routes/sessions.py`, `ws.py` | **Done** — `EventOut` fields, shared serializer |
| `evals/runner/{deterministic,engine,recorder}.py` | **Done** — `eval.case` span, trial ids, token usage |
| `tests/test_trace_store.py`, `test_trace_content_cost.py`, `test_event_out_fields.py`, `test_eval_trace_link.py` | **Done** |
| `agentforge/server/app.py`, `routes/resume.py`, `routes/sessions.py` | Planned — fix SSE `SERVER` span lifecycle, `/dev` static cache header, optional SSE on `/resume`, SSE keepalive |
| `agentforge/devui/__init__.py`, `api.py`, `app.py` | New — dev router, app wiring, static mount |
| `agentforge/devui/evalstore.py` | New — SQLite store for eval runs |
| `agentforge/devui/fork.py` | New — turn-boundary fork logic |
| `agentforge/devui/static/` | New — SPA assets |
| `agentforge/devui/cli.py` + `pyproject.toml` | New — `agentforge dev`; `devui` extra; script entry |
| `evals/gates.py`, `evals/cli.py` | New / refactor — shared CI gate logic |
| `tests/test_devui_api.py`, `test_devui_fork.py`, `test_eval_gates.py` | New |
| `developer-guide/devui.md`, `guides/debugging.md`, `README.md` | New / update |
| `examples/devui_demo.py` | New — offline demo with `MockLlm` |

---

## What Does NOT Change

- `BaseAgent.run_async()` contract, `Runner`, sessions, HITL, skills, memory, audit, tasks
- The `/v1` routes and their security rules (other user's resource → 404; answers come from credentials, never the body)
- Default behaviour: no span store, no content capture, no cost, and no `/dev` routes unless explicitly enabled
- The `agentforge-evals` CLI behaviour and exit codes (the gate refactor is behaviour-preserving)

---

## Behaviour Guarantees

| Question | Answer |
|---|---|
| Does tracing slow or break an agent run? | No. `export()` only serialises and enqueues; a full queue drops spans (counted), a failing write is logged and counted, neither raises into the agent. |
| Are prompts and tool results stored? | Only with content capture on (default **on** in `agentforge dev`, **off** everywhere else). Keyed secrets are redacted; free text is not. |
| Are secrets in tool arguments exposed by the API? | No. Arguments go through `redact()` in the event API, spans and audit log alike. |
| Is a cost shown for every model? | Only for models with a registered price. Otherwise it is absent, not guessed. |
| Can the console be exposed on a network? | Not by default. `agentforge dev` refuses non-loopback hosts without `--unsafe-public`. |
| Does a fork change the original session? | No. It copies events into a new session; the original is untouched. |
| Do eval runs call a live model? | If the hosted agent uses one, yes. The UI shows cases × trials before starting. |

---

## Open Questions / Verify During Implementation

1. **SERVER span vs streamed spans.** Confirmed in `agentforge/server/app.py`: `create_app` wraps `call_next(request)` in a `SERVER` span that exits when `StreamingResponse` returns headers, before `_sse_stream` finishes `agent.run`. Update middleware/SSE to keep or detach the outer span cleanly so parent/child timing is accurate.
2. **Fork and session state.** `Session.state` is a mutable snapshot (`agentforge/sessions/base.py`), not rebuilt from events. Chosen approach: `POST /dev/api/sessions/{id}/fork` exposes `state_mode="copy_current" | "empty"` (defaulting to `empty` with a UI warning for mid-history forks on stateful sessions, plus an optional JSON override).
3. **Fork on Postgres.** Confirm that copied events may keep their ids in a new session, or assign fresh ids.
4. **Shared agent in concurrent eval trials.** One agent instance serves all trials of a run. Fine for stateless agents; default concurrency should be low and documented.
5. **Listing sessions in Postgres/Redis.** `list_sessions` is scoped to a user. The dev server uses a single `DevAuth` user; viewing other users' sessions needs an explicit dev-only listing.
6. **SSE keepalive.** `_sse_stream` contains a `keepalive_gen` wrapper but, as written, never emits keepalive comments (the Phase 6 plan says every 15 s). Irrelevant on loopback; worth fixing before anyone proxies the stream.
7. **Wheel contents.** Confirm hatch ships `agentforge/devui/static/**` inside the `agentforge` package.

---

## Milestones

| Milestone | Contents | Result |
|---|---|---|
| M1 | 8.1 (done) + trace endpoints of 8.2 | Traces queryable over HTTP; viewable with `curl` |
| M2 | 8.3 + 8.4 + `agentforge dev` skeleton (`--reload`, `--env-file`, `--prices`), SSE/WS HITL streaming, Playground → Trace deep-links | **MVP**: chat, inspect tools/state/skills/jobs, browse and debug traces |
| M3 | 8.5 + gate refactor (single-case run, run cancel, YAML draft modal, fork trace to Playground) | Run, debug, and compare evals in the UI |
| M4 | 8.6 hardening (console HITL guard, trace diff, wheel static check), docs, optional 8.3b | Releasable |
