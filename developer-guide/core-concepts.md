# Core Concepts

Understanding the core abstractions of `agentforge-framework` allows you to design scalable, testable, and robust AI applications.

---

## 1. Mental Model: Agents, Runners, and Sessions

In `agentforge`, responsibilities are strictly separated between **what the agent thinks** (`Agent`), **how conversations are driven and audited** (`Runner`), and **what happened over time** (`Session`).

```mermaid
graph LR
    User([User Prompt]) --> Runner[Runner]
    Runner <--> Session[(Session Store)]
    Runner --> Agent[BaseAgent / Agent]
    Agent --> Tools[Tools & Tasks]
    Agent --> LLM[Model Provider]
    Runner --> Audit[(Audit Log)]
```

### The Three Core Actors

1. **`BaseAgent` / `Agent`**: Encapsulates instructions, available tools, HITL policies, memory connections, and the model reasoning loop. An `Agent` is completely stateless with respect to individual conversations.
2. **`Session`**: The persistent record of a single conversation thread. It holds an ordered sequence of `Event` objects (messages, tool calls, results, approvals) and arbitrary dictionary `state`.
3. **`Runner`**: The coordinator. The `Runner` loads or creates the session, validates that the session is not locked or waiting for an approval, drives the agent turn by turn, appends new events to storage, and writes append-only audit records.

---

## 2. Event Sourcing Architecture

Unlike frameworks that store conversations as raw lists of OpenAI-style messages, `agentforge` treats every turn as an append-only stream of typed **`Event`** objects:

| EventKind | Description | What It Contains |
|---|---|---|
| `MESSAGE` | Text from the user or assistant | Text content, role, token usage |
| `THINKING` | Reasoning / chain-of-thought tokens from reasoning models | Reasoning content (ephemeral, not saved in session history) |
| `TOOL_CALL` | Model decided to invoke one or more tools | Tool name, parameters, call ID |
| `TOOL_RESULT` | Tool execution output | Serialized return value, execution error (if any) |
| `APPROVAL_REQUEST`| Tool execution blocked for a human decision | Tool name, arguments, justification |
| `APPROVAL_DECISION`| Human approved, denied, or edited arguments | Decision, approver notes, edited parameters |
| `INPUT_REQUEST` | Agent asked the human a clarifying question | Prompt question, suggested options |
| `INPUT_RESPONSE`| Human responded to the question | Human answer string |
| `SKILL_LOADED` | Agent read a `SKILL.md` instruction file | Skill name, SHA-256 digest |
| `SKILL_FILE_READ`| Agent read a referenced policy file | File path, SHA-256 digest |
| `MEMORY_SAVED` | Agent recorded a long-term user memory | Memory ID, content snippet |
| `MEMORY_RECALLED`| Relevant memories injected into context | Query text, recalled memory records |
| `INTERRUPT` | Turn stopped because human action is required | List of pending request IDs |
| `ERROR` | Fatal runtime error (model down, step limit) | Error message |
| `SUB_AGENT_CALL` | Parent dispatched work to a sub-agent | Sub-agent name, input, child session ID |
| `SUB_AGENT_RESULT`| Sub-agent finished execution | Sub-agent name, output summary |

---

## 3. Tools vs. Tasks

`agentforge` differentiates between lightweight utility functions and enterprise-grade tasks:

```mermaid
classDiagram
    class BaseTool {
        +name: str
        +description: str
        +spec(): ToolSpec
        +run(args, ctx): Any
    }
    class FunctionTool {
        +func: Callable
        +run(args, ctx): Any
    }
    class TaskTool {
        +estimated_duration_sec: int
        +is_async: bool
        +idempotent: bool
        +retries: int
        +timeout_sec: float
        +write_schemas(path)
    }
    BaseTool <|-- FunctionTool
    FunctionTool <|-- TaskTool
```

- **`@tool` (`FunctionTool`)**: Best for fast, synchronous or asynchronous utility functions (e.g. math calculations, database lookups). Automatically generates JSON schemas from type hints and docstrings.
- **`@task` (`TaskTool`)**: Designed for production operations. Adds SEL task metadata, automated exponential backoff retries (enforcing `idempotent=True`), execution timeouts, schema export (`write_schemas()`), and automatic background job queuing if `estimated_duration_sec > 60`.

---

## 4. Human-in-the-Loop (HITL)

Human oversight is a first-class citizen in `agentforge`. There are four primary HITL patterns:

```mermaid
flowchart TD
    ToolCall[Model Calls Tool] --> CheckGate{Requires Approval?}
    CheckGate -->|No| Execute[Execute Tool]
    CheckGate -->|Yes| DecideMode{Handler Mode}
    
    DecideMode -->|Broker / Web UI| BrokerWait[ApprovalBroker: Stream Request to UI & Wait]
    DecideMode -->|Pause Mode| PauseRun[pause_for_human: Halt turn, save state, return RunResult.interrupted]
    
    BrokerWait --> AdminDecide[Admin: Approve / Deny / Edit]
    PauseRun --> HumanLater[Admin calls runner.resume() minutes or hours later]
    
    AdminDecide --> Apply[Apply Decision & Continue]
    HumanLater --> Apply
    Apply --> Execute
```

1. **Approval Gates**: Require a human to explicitly approve sensitive tools before execution.
2. **Inline Parameter Editing**: Approvers can edit arguments (e.g. lowering a refund amount from \$500 to \$250) before allowing execution.
3. **Clarifying Questions (`AskHumanTool`)**: Agents can invoke `ask_human` when a request is ambiguous, asking clarifying questions with optional multiple-choice options.
4. **Pause and Resume (`pause_for_human`)**: Instead of keeping threads or WebSocket connections open, the run terminates with `RunResult.interrupted=True`. Hours later, a different process can resume execution via `Runner.resume()`.

---

## 5. Skills: On-Demand Prompt Architectures

Hardcoding business rules and standard operating procedures directly into system prompts wastes context window tokens and degrades reasoning.

`agentforge` introduces **Skills**: directories containing a `SKILL.md` instruction file and optional reference files.
- The system prompt receives **only** the skill's name and description (a few dozen tokens).
- The model autonomously calls `load_skill("refund-policy")` only when relevant.
- Every skill load emits a `SKILL_LOADED` event with the folder's SHA-256 digest, providing an immutable audit trail of which policy version guided an action.

---

## 6. Semantic Memory

Long-term user memory outlives individual sessions:
- Always partitioned strictly by `(app_name, user_id)`.
- Accessible via model tools: `save_memory`, `search_memory`, `forget_memory`.
- Configurable **Auto-Recall** (`auto_recall=3`): Before each user turn, the top-3 most semantically similar memories are automatically retrieved and placed into the model's system context as reference facts.
