# Phase 7: Sub-Agents & Workflow Agents — Design Plan

## Overview

Phase 7 adds a **composition layer** to agentforge: agents that orchestrate other agents.
The pattern stays true to the framework's core rules:
- Every sub-run produces the same `Event` stream as a top-level run.
- Sessions are **namespaced** by sub-agent so the parent's history never blurs with the child's.
- Events from child runs are promoted to the parent's stream as `SUB_AGENT_CALL` / `SUB_AGENT_RESULT` events (keeping the audit trail complete).
- All existing HITL, skills, memory and audit machinery works unchanged in every sub-agent.

---

## New Event Kinds (agentforge/events.py)

| Kind | When |
|---|---|
| `SUB_AGENT_CALL` | Parent dispatches to a sub-agent (name, input) |
| `SUB_AGENT_RESULT` | Sub-agent returns (name, output, events count) |

---

## New Module: agentforge/agents/sub.py

### 1. `AgentTool`
Wraps any `BaseAgent` as a `BaseTool` the parent LLM can call.

```python
@dataclass
class AgentTool(BaseTool):
    agent: BaseAgent
    name: str         # defaults to agent.name
    description: str  # forwarded to LLM schema
    # run(arguments, ctx) → invokes agent.run() in a child session
```

**Child session key**: `{parent_session_id}:{agent.name}:{call_id}` — keeps parent session uncontaminated.
**Events bridge**: SUB_AGENT_CALL before, SUB_AGENT_RESULT after.

### 2. `as_tool(agent, *, name=None, description=None, input_param="input") → AgentTool`
One-liner helper:
```python
reviewer = as_tool(code_reviewer, description="Review code for bugs.")
agent = Agent(model=..., name="orchestrator", tools=[reviewer])
```

---

## New Module: agentforge/agents/workflow.py

All workflow agents extend `BaseAgent` and override `run_async()`.
They **do not** use an LLM themselves; they manage a fixed pipeline.

### 3. `SequentialAgent`
```python
agent = SequentialAgent(
    name="pipeline",
    agents=[extract, transform, load],   # list[BaseAgent]
    description="Run ETL in order."
)
```
- Runs each sub-agent in turn, feeding the output of step N as the input of step N+1.
- Stops and propagates the error event if any step fails.

### 4. `ParallelAgent`
```python
agent = ParallelAgent(
    name="fan_out",
    agents=[summarizer, classifier, tagger],
    description="Enrich a document with three views in parallel.",
    merge_fn=lambda results: "\n---\n".join(results)
)
```
- Runs all sub-agents concurrently via `asyncio.gather()`.
- Calls `merge_fn` to combine their outputs into one final message.
- First failure cancels siblings and propagates error (configurable: `fail_fast=True/False`).

### 5. `LoopAgent`
```python
agent = LoopAgent(
    name="refiner",
    agent=writer,
    stop_condition=lambda text, n: "DONE" in text or n >= 5,
    description="Keep improving until satisfied."
)
```
- Runs the same sub-agent repeatedly, feeding previous output as the next input.
- Calls `stop_condition(output, iteration)` after each step.
- Safety cap: `max_iterations` (default 10).

### 6. `RouterAgent`
```python
agent = RouterAgent(
    name="triage",
    model=LlmConfig(...),
    agents=[billing, shipping, returns],
    description="Route to the right specialist."
)
```
- Uses a lightweight LLM call to pick a sub-agent by name given the sub-agents' descriptions.
- Runs the chosen sub-agent once and returns its output.
- Falls back to `default_agent` if routing fails or the LLM picks nothing valid.

---

## Session Namespacing

Child sessions are stored in the same `BaseSessionService` as the parent under:
```
app_name : "{parent_app}:{child_agent_name}"
user_id  : same
session_id: "{parent_session_id}:child:{child_agent_name}:{call_seq}"
```

This means:
- Child sessions appear in `list_sessions()` for the user and are auditable.
- The parent never sees or mixes child messages in its own history.
- Resuming a paused parent naturally resumes any HITL inside the child.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `agentforge/agents/sub.py` | New — `AgentTool`, `as_tool` |
| `agentforge/agents/workflow.py` | New — `SequentialAgent`, `ParallelAgent`, `LoopAgent`, `RouterAgent` |
| `agentforge/events.py` | Add `SUB_AGENT_CALL`, `SUB_AGENT_RESULT` to `EventKind` |
| `agentforge/agents/__init__.py` | New — re-exports |
| `agentforge/__init__.py` | Export new public surface |
| `agentforge/errors.py` | Add `SubAgentError` |
| `tests/test_sub_agents.py` | New — full async test suite (MockLlm) |
| `tests/test_workflow_agents.py` | New — all four workflow agents |
| `examples/workflow_demo.py` | New — offline demo with MockLlm |

---

## What Does NOT Change

- `BaseAgent.run_async()` contract
- `Runner`, sessions, HITL, skills, memory, audit, tasks
- `Agent` (LLM agent) — unchanged; the new workflow agents simply wrap it

---

## Behaviour Guarantees (matching README style)

| Question | Answer |
|---|---|
| Does a sub-agent failure crash the parent? | No. Parent gets an `error` tool result, can recover. |
| Does HITL work inside sub-agents? | Yes. Approvals/pauses bubble through if the same handlers are passed. |
| Are child runs audited? | Yes. SUB_AGENT_CALL/RESULT events appear in the parent session; the child's own events appear in the child session. |
| Can a child share the parent's session state? | No by default (safe). Pass `shared_state=True` to `AgentTool` for opt-in sharing. |
| Can workflow agents nest? | Yes. Every workflow agent is a `BaseAgent`, so it can be nested in any other. |
