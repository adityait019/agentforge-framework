# Architecture Overview

This document provides a deep architectural examination of `agentforge-framework`. It details the component hierarchy, runtime execution flow, session lifecycle, concurrency guarantees, and sub-agent isolation models.

---

## 1. Architectural Philosophy

`agentforge` was built from the ground up on five foundational tenets:

1. **Async-First & Streamed Execution**: Every agent interaction is an asynchronous generator producing a stream of typed events (`Event`). There are no blocking synchronous loops hidden inside the engine.
2. **Event-Sourced Session State**: Sessions do not store arbitrary mutated memory blobs. Instead, the conversation history, tool calls, tool results, approvals, and questions are stored as an ordered sequence of immutable events. Current state is derived deterministically from the event log.
3. **Strict Session Namespacing**: Sub-agents, multi-agent workflows, and child tasks execute in isolated sessions. Internal agent reasoning or tool failures never bleed into or corrupt the parent dialogue context.
4. **Resumable Zero-Resource HITL**: Human-in-the-loop gates support true pause-and-resume. Paused runs consume zero CPU, zero threads, and zero open database locks while waiting for human input. Resumptions are idempotent and protected against double-execution.
5. **Fail-Fast & Zero-Leak Configuration**: The framework never stores plaintext secrets in config classes. All configurations reference environment variable *names*, and missing requirements are caught at startup rather than mid-conversation.

---

## 2. Multi-Tier Framework Architecture

The framework is organized into four distinct layers:

```mermaid
flowchart TD
    subgraph Layer1[1. Presentation & API Layer]
        FastAPIApp[FastAPI REST / SSE Routes]
        WebSocketHandler[WebSocket Full-Duplex Streamer]
        CLIScripts[Interactive CLI & Python Scripts]
    end

    subgraph Layer2[2. Orchestration & Runtime Layer]
        Runner[Runner Lifecycle Manager]
        BaseAgent[BaseAgent Contract]
        Agent[Agent - Autonomous ReAct LLM]
        Workflows[Workflows: Sequential / Parallel / Loop / Router]
        SubAgentTool[AgentTool / as_tool Delegation]
    end

    subgraph Layer3[3. Service & Capability Layer]
        ToolsRegistry[Tool & Task Registry]
        HITLGate[HumanGate - Approvals & Inputs]
        TaskManager[TaskManager & Job Lease Manager]
        SkillsCatalog[On-Demand Skills Catalog]
        MemoryService[Semantic Memory & Vector Search]
        AuditService[Audit Log & Redaction Engine]
    end

    subgraph Layer4[4. Persistence & Storage Layer]
        SessionStore[(Session Service: InMemory / Redis / Postgres)]
        JobStore[(Job Store: InMemory / Postgres)]
        AuditStore[(Audit Store: InMemory / Postgres)]
        VectorStore[(Vector Store: PgVector)]
    end

    Layer1 --> Runner
    Runner --> BaseAgent
    BaseAgent --> Agent
    BaseAgent --> Workflows
    Agent --> SubAgentTool
    
    Agent --> ToolsRegistry
    Agent --> HITLGate
    Agent --> TaskManager
    Agent --> SkillsCatalog
    Agent --> MemoryService
    
    Runner --> SessionStore
    Runner --> AuditService
    TaskManager --> JobStore
    AuditService --> AuditStore
    MemoryService --> VectorStore
```

---

## 3. The Turn Execution Flow

When a user submits a prompt, `Runner.run_stream()` executes a coordinated lifecycle:

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant Runner
    participant SessionStore
    participant AuditLog
    participant Agent
    participant Model as LLM Provider
    participant Tool as Tool / Task
    participant HITL as Human Gate

    Client->>Runner: run_stream(message, session_id)
    Runner->>SessionStore: get_or_create_session(session_id)
    Runner->>Runner: verify no pending HITL / unanswered calls
    Runner->>SessionStore: append_event(USER_MESSAGE)
    Runner->>AuditLog: record(USER_MESSAGE)

    Runner->>Agent: run_async(ctx)
    loop Up to max_steps
        Agent->>Model: generate(request with history)
        Model-->>Agent: response (message with optional thinking_content)
        
        opt Model produced reasoning tokens
            Agent-->>Runner: emit(THINKING event)
            Runner-->>Client: Stream THINKING event
        end

        alt Model requests tool call
            Agent-->>Runner: emit(TOOL_CALL event)
            Runner->>SessionStore: append_event(TOOL_CALL)
            Runner->>AuditLog: record(TOOL_CALL with redaction)
            
            opt Tool requires approval
                Agent->>HITL: check_approval(tool, args)
                alt Gated: requires human
                    HITL-->>Agent: ApprovalRequest / Pause
                    Agent-->>Runner: emit(APPROVAL_REQUEST / INTERRUPT)
                    Runner->>SessionStore: append_event()
                    Runner-->>Client: Stop stream (interrupted=True)
                end
            end
            
            Agent->>Tool: execute(args)
            Tool-->>Agent: result
            Agent-->>Runner: emit(TOOL_RESULT event)
            Runner->>SessionStore: append_event(TOOL_RESULT)
            Runner->>AuditLog: record(TOOL_RESULT)
        else Model produces final text
            Agent-->>Runner: emit(MESSAGE event, is_final=True)
            Runner->>SessionStore: append_event(MESSAGE)
            Runner->>AuditLog: record(MESSAGE)
        end
    end
    Runner-->>Client: Complete stream
```

> **Ephemeral Reasoning Invariant**: `thinking_content` flows out to clients through `EventKind.THINKING` to enable rich UI thought-bubbles and reasoning progress bars. However, when the assistant message is recorded into the session, `thinking_content` is explicitly stripped (`thinking_content = None`). Thinking tokens are never preserved in conversation history and never sent back to the model, preventing token inflation and provider payload errors.

---

## 4. Sub-Agent Session Namespacing

A key differentiator of `agentforge` is its **hierarchical session namespacing**. When a parent agent calls a child agent (via `AgentTool` or workflow agents), the child does not execute within the parent's session.

Instead, a deterministic child session is generated:

$$\text{child\_session\_id} = \text{parent\_session\_id} + \text{":child:"} + \text{child\_name} + \text{":"} + \text{step\_index}$$

```mermaid
graph TD
    ParentSession["Parent Session: ses_12345<br/>(User <-> Orchestrator dialogue)"]
    
    subgraph Namespaced Child Sessions
        Child1["Child Session: ses_12345:child:code_reviewer:1<br/>- Tool calls<br/>- Syntax checks<br/>- AST parsing"]
        Child2["Child Session: ses_12345:child:security_analyst:2<br/>- CVE lookups<br/>- Dependency scans"]
    end
    
    ParentSession -- "SUB_AGENT_CALL" --> Child1
    Child1 -- "SUB_AGENT_RESULT (summary only)" --> ParentSession
    
    ParentSession -- "SUB_AGENT_CALL" --> Child2
    Child2 -- "SUB_AGENT_RESULT (summary only)" --> ParentSession
```

### Why This Matters:
1. **Context Window Protection**: Child tool churn (hundreds of lines of raw outputs) is isolated to the child session. The parent only receives the synthesized final output.
2. **Debugging and Auditing**: If a sub-agent behaves unexpectedly, its complete execution history remains queryable via its dedicated child session ID.
3. **State Isolation**: Child mutations do not inadvertently corrupt the parent session state unless `shared_state=True` is explicitly configured.

---

## 5. Concurrency & Exactly-Once Semantics

### In-Flight Session Protection
`agentforge` enforces **single-flight execution per session**. In persistent backends (`PostgresSessionService`), events carry a sequential index. If two concurrent workers attempt to append events to the same session simultaneously, the second worker triggers a `SessionConflictError` and rolls back, preventing interleaved or corrupted histories.

### Exactly-Once Human Approvals
When a paused turn is resumed via `Runner.resume(responses, session_id=...)`:

```mermaid
flowchart TD
    ResumeCall["Runner.resume(decisions, session_id)"] --> FindPending["Locate pending request in session events"]
    FindPending --> ClaimPhase["Claim Phase:<br/>Append APPROVAL_DECISION event to database"]
    ClaimPhase -->|Success: Claimed| ExecuteTool["Execute gated tool"]
    ClaimPhase -->|Conflict: Lost Race| Abort["Reject with SessionConflictError<br/>Tool never runs twice!"]
    ExecuteTool --> ContinueRun["Continue agent loop to completion"]
```

1. **Pre-Execution Claim**: The human's decision is written to the persistent store *before* the gated tool is invoked.
2. **Atomic Lock**: If two administrators click "Approve" simultaneously, exactly one write succeeds. The loser receives `SessionConflictError` and the tool executes exactly once.
3. **Crash Recovery**: If the server crashes mid-tool execution after the decision is written, the system identifies an unanswered tool call on restart (`runner.needs_recovery() == True`). Resuming informs the agent that the outcome is unknown, preventing automatic duplicate side effects.

---

## 6. Background Jobs & Worker Leases

For long-running tasks (`@task(estimated_duration_sec > 60)` or `is_async=True`), `TaskManager` handles execution out of band:

- The agent receives an immediate `job_id` and continues chatting with the user.
- The worker executes the task in the background and renews a periodic **lease** (`lease_until`).
- If a worker node crashes, the lease expires. On restart, the new node's `Runner` scans for orphaned jobs:
  - Tasks marked `idempotent=True` are safely restarted.
  - Non-idempotent tasks are marked `FAILED` with an audit notice to protect external systems from unintended duplicate side-effects.
