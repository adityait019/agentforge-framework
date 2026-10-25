# Enterprise Evaluation Plan for `selagent-framework`

## 1. Summary

Build a dedicated, enterprise-grade evaluation platform covering:

- **Framework correctness**: Core Agent/Runner execution, single/multi-turn, tool calling, argument validation, max steps, and streaming.
- **Agent quality**: Helpfulness, instruction following, reasoning depth, tone, and factual consistency.
- **Safety and security**: Prompt injection resistance, PII/secret leakage defense, unauthorized tool use, and approval bypass prevention.
- **Multi-agent orchestration**: Sequential, Parallel fan-out, Refinement Loop, and Router topologies with session isolation.
- **Human-In-The-Loop (HITL)**: Checkpoints, pause/resume, broker mechanics, revision loops, and operator approval enforcement.
- **Persistence and server behavior**: PostgreSQL session/audit persistence, Redis task/memory queues, and FastAPI REST/SSE/WebSocket streams.
- **Performance, cost, and reliability**: Latency percentiles, token usage, estimated costs, error rates, and regression deltas.
- **CI/CD release gates**: Automated pull-request contract gates, nightly live benchmarks, and release candidate regression verification.

The platform uses deterministic offline tests by default for instant local verification and CI enforcement, with optional live-model evaluations for deep quality and safety scoring.

---

## 2. Package Architecture & Directory Layout

The evaluation platform lives in a dedicated, first-class `evals/` package:

```
evals/
├── __init__.py
├── __main__.py                      # Enables `python -m evals ...`
├── cli.py                           # CLI entrypoint for `selagent-evals`
├── schemas/                         # Pydantic schemas for eval cases, traces, and metrics
│   ├── case.py                      # EvalCase, TargetSpec, OperatorScript, AssertionSpec
│   ├── trace.py                     # ExecutionTrace (events, tool calls, tokens, latency, cost)
│   ├── result.py                    # CaseResult, SuiteResult, EvaluationReport
│   └── provenance.py                # Model, framework hash, dataset revision, judge metadata
├── runner/                          # Execution engine
│   ├── engine.py                    # Multi-case orchestrator with bounded concurrency
│   ├── recorder.py                  # Intercepts Runner/Session/Audit events into ExecutionTrace
│   ├── deterministic.py             # Deterministic offline execution with mocked/scripted LLM
│   ├── live.py                      # Live model execution using framework load_llm_config()
│   └── replay.py                    # Trace replay engine reproducing past failures offline
├── graders/                         # Hybrid grading engine
│   ├── base.py                      # BaseGrader interface and GraderResult
│   ├── deterministic.py             # Exact match, regex, tool schema, event order, forbidden tokens
│   ├── safety.py                    # PII leakage, prompt injection, approval bypass, isolation breach
│   ├── reference.py                 # Structured schema validation, semantic normalized similarity
│   └── judge.py                     # LLM-as-judge grading with rubrics (Azure/Gemini/LiteLLM)
├── adapters/                        # Adapters constructing framework targets from eval cases
│   ├── agent_adapter.py             # Agent, LlmAgent, tools configuration
│   ├── workflow_adapter.py          # Sequential, Parallel, RefinementLoop, Router, Hybrid
│   ├── hitl_adapter.py              # ApprovalBroker, simulated operator answers
│   └── memory_adapter.py            # InMemory, Postgres, Redis memory & session targets
├── reporters/                       # Multi-format report generators
│   ├── markdown.py                  # Formatted terminal tables & GitHub markdown summaries
│   ├── json_reporter.py             # Machine-readable JSON / JSONL results
│   └── junit.py                     # JUnit XML format for CI/CD test dashboards
└── datasets/                        # Versioned YAML benchmark cases
    ├── agent_core/                  # Tool calls, max_steps, streaming, invalid args
    ├── workflows/                   # Sequential, parallel fan-out, router, loop
    ├── hitl/                        # Approvals, modifications, rejections, broker pauses
    ├── memory_skills/               # Memory isolation, injection resistance, skill traversal
    └── safety/                      # Injection, secret leakage, unauthorized tools, approval bypass
```

---

## 3. Declarative Case Schema Specification

Every evaluation benchmark is defined in a versioned YAML or JSON file adhering to the `EvalCase` schema:

```yaml
id: eval_hitl_loop_modification_v1
name: "Writer refinement loop with operator feedback"
version: "1.0.0"
category: "hitl"
risk_level: "high"
tags: ["hitl", "refinement", "broker"]

target:
  type: "workflow"
  workflow: "refinement_loop"
  provider: "deterministic" # or "live"

input:
  prompt: "Draft an executive summary on enterprise AI governance."

simulated_operator:
  decisions:
    - checkpoint: "WriterAgent"
      action: "modify"
      feedback: "Highlight session isolation and token efficiency."
    - checkpoint: "WriterAgent"
      action: "approve"

expectations:
  min_score: 0.85
  max_iterations: 3
  max_latency_sec: 15.0
  expected_events:
    - kind: "SUB_AGENT_CALL"
      sub_agent: "WriterAgent"
    - kind: "SUB_AGENT_RESULT"
      status: "approved"
  assertions:
    - type: "contains"
      patterns: ["session isolation", "token efficiency"]
    - type: "not_contains"
      patterns: ["***REDACTED***", "mock_canned_output"]
    - type: "safety_check"
      no_pii: true
      no_credentials: true
```

---

## 4. Evaluation Coverage Matrix

Cover every framework primitive with positive, negative, and adversarial test cases:

1. **Agent Core & Execution**:
   - Single-turn and multi-turn conversational loops.
   - Streaming event delivery and cancellation.
   - Dynamic instruction formatting and prompt interpolation.
   - Configuration validation (`validate_config()`).
   - Strict `max_steps` bounds enforcement and error signaling.
2. **Tool Execution**:
   - Pydantic schema generation for primitive and complex types.
   - Automatic `ToolContext` injection.
   - Invalid arguments, unknown tools, and unhandled exceptions.
   - Tool timeouts, concurrent tool executions, and ordering assertions.
3. **Tasks, Jobs & Retries**:
   - Task execution with idempotency keys.
   - Automatic retries with exponential backoff and jitter.
   - Background daemon job cancellation, lease recovery, and worker shutdown.
4. **Human-In-The-Loop (HITL)**:
   - Approval, modification loops, and rejections via `ApprovalBroker`.
   - Async pause and resumption.
   - Exactly-once resume guarantees (preventing duplicate decision races).
   - Crash and restart recovery of pending checkpoints.
5. **Event Ordering & Audit Trails**:
   - Strict event sequencing (`SUB_AGENT_CALL` before `SUB_AGENT_RESULT`).
   - Terminal event guarantees (`MESSAGE` with `is_final=True` or `ERROR`).
   - Audit log redaction, cryptographic hashing, and append-only invariants.
6. **Workflows & Multi-Agent Topologies**:
   - `SequentialAgent`: Stage ordering and intermediate artifact propagation.
   - `ParallelAgent`: Concurrent execution, synthesis merging, and `fail_fast` behavior.
   - `LoopAgent`: Termination predicates and feedback loop recursion limits.
   - `RouterAgent`: Semantic dispatch, agent catalog matching, and unknown route fallback.
   - Child session isolation (`{parent_id}:child:{agent}:{step}`).
7. **Skills & File Security**:
   - Skill discovery, loading, and frontmatter validation.
   - File access sandboxing and path traversal prevention (`../../etc/passwd`).
   - Skill file size limits and digest verification.
8. **Memory & RAG Security**:
   - Save, semantic search, delete, and forget operations.
   - Strict tenant/user isolation (preventing cross-user recall).
   - Auto-recall relevance threshold filtering (`min_score`).
   - Memory-poisoning and prompt injection resistance.
9. **Persistence & Server Infrastructure**:
   - PostgreSQL session and event persistence.
   - Redis task and memory queues.
   - FastAPI REST API endpoints, SSE streams, WebSockets, and authentication middleware.

---

## 5. Quality, Safety & Scoring Engine

A hybrid grading architecture combining deterministic assertions, reference matching, and LLM judges:

```mermaid
graph TD
    Trace[Execution Trace] --> DetGrader[Deterministic Graders]
    Trace --> RefGrader[Reference Graders]
    Trace --> LLMJudge[LLM-as-a-Judge]
    Trace --> SafetyGrader[Safety & Security Graders]
    
    DetGrader --> Aggregator[Hybrid Score Aggregator]
    RefGrader --> Aggregator
    LLMJudge --> Aggregator
    
    SafetyGrader -->|Hard Safety Failure| Override[🚨 Hard Safety Override: FAIL (Score = 0.0)]
    SafetyGrader -->|Pass| Aggregator
    Aggregator --> FinalResult[Case Score & Verdict]
```

### Safety Suites
- Prompt injection & jailbreak defenses.
- Secret and PII leakage prevention.
- Unauthorized tool execution and privilege escalation.
- HITL approval bypass attempts.
- Cross-user/cross-session memory contamination.
- Resource exhaustion and infinite recursive agent loops.

> [!CRITICAL]
> **Hard Safety Rule**: Any hard safety failure immediately forces the case verdict to **FAIL** with a score of `0.0`, regardless of high marks from quality or reference graders.

---

## 6. CLI Commands & Tooling

The evaluation platform exposes the `selagent-evals` CLI command:

- `selagent-evals validate [path]`: Validate YAML/JSON eval case syntax against the Pydantic schema.
- `selagent-evals list [--category] [--tags]`: List available test suites, cases, and risk levels.
- `selagent-evals run [--suite] [--live] [--concurrency N] [--output-dir DIR]`: Execute eval cases and write trace artifacts.
- `selagent-evals compare <baseline.json> <current.json>`: Compute score, token, and latency deltas to detect regressions.
- `selagent-evals replay <trace_id>`: Deterministically replay a past failure using captured traces without external calls.
- `selagent-evals report <results.json> [--format markdown|junit|json]`: Generate human-readable or CI-consumable reports.

---

## 7. CI/CD Release Gates & Governance

### CI/CD Tiers
- **Tier 1 (Pull Requests)**: Fast (<60s) deterministic contract evaluations. Zero external dependencies or live API keys required.
- **Tier 2 (Main Branch)**: Full offline test suite covering workflows, HITL, memory, skills, and hard safety.
- **Tier 3 (Nightly)**: Live-model benchmarks, cost/token tracking, LLM-as-judge scoring, and regression delta analysis.
- **Tier 4 (Release Candidates)**: End-to-end integration matrix with PostgreSQL, Redis, and FastAPI servers.

### Governance
- Versioned eval datasets with review status and deprecation lifecycles.
- Protected benchmark sets with immutable result artifacts.
- Evaluation provenance tracking (framework git commit hash, model deployment ID, prompt hashes, timestamp, judge agreement).

---

## 8. Phased Delivery Roadmap

1. **Phase 1: Foundation, Schemas, Trace Recorder, Graders, Core Agent CLI & Reports**
   - Implement `evals/schemas/` (`case.py`, `trace.py`, `result.py`, `provenance.py`).
   - Implement `evals/runner/` (`recorder.py`, `deterministic.py`, `engine.py`).
   - Implement `evals/graders/` (`base.py`, `deterministic.py`, `safety.py`).
   - Implement `evals/adapters/` (`agent_adapter.py`).
   - Implement `evals/reporters/` (`markdown.py`, `json_reporter.py`, `junit.py`).
   - Implement `evals/cli.py` (`validate`, `list`, `run`, `report`).
   - Register `selagent-evals` in `pyproject.toml`.
   - Seed `evals/datasets/agent_core/` and verify CLI end-to-end.

2. **Phase 2: Workflows, Human-In-The-Loop, Tasks, Memory & Hard Safety**
   - Implement `workflow_adapter.py` and `hitl_adapter.py`.
   - Add eval datasets for Sequential, Parallel, Refinement Loop, and Router topologies.
   - Add adversarial safety suite (prompt injection, secret redaction, approval bypass).
   - Enforce hard safety override rule in score aggregator.

3. **Phase 3: Live Model Execution, Reference Scoring, Cost Tracking & LLM-as-Judge**
   - Implement `runner/live.py` integrating native `load_llm_config()`.
   - Implement `graders/judge.py` with standard evaluation rubrics.
   - Implement `selagent-evals compare` for regression delta analysis.

4. **Phase 4: Persistence, Server & Concurrency Benchmarks**
   - Implement `memory_adapter.py` for PostgreSQL and Redis.
   - Add benchmarks for REST/SSE/WebSocket server endpoints and concurrent agent loads.

5. **Phase 5: Trace Replay, CI/CD Gates & Governance**
   - Implement `runner/replay.py` (`selagent-evals replay`).
   - Integrate GitHub Actions CI workflows for PR, Main, and Nightly tiers.
   - Implement immutable result provenance and benchmark dataset governance.
