# Multi-Agent Orchestration

`agentforge-framework` supports sophisticated multi-agent architectures, from autonomous hierarchical delegation to hybrid deterministic-LLM pipelines.

---

## 1. Multi-Agent Architectural Paradigms

```mermaid
flowchart TD
    subgraph Delegation Pattern [1. Autonomous Delegation (AgentTool)]
        Orchestrator[Orchestrator LLM] -->|Calls Tool| Sub1[Specialist A: SQL Expert]
        Orchestrator -->|Calls Tool| Sub2[Specialist B: Python Coder]
        Sub1 -.->|Text Result| Orchestrator
        Sub2 -.->|Text Result| Orchestrator
    end

    subgraph Deterministic Pattern [2. Workflow Orchestration]
        PipelineIn([Input]) --> Step1[Clean Data]
        Step1 --> Step2[Extract Metrics]
        Step2 --> Step3[Generate Report]
        Step3 --> PipelineOut([Output])
    end

    subgraph Hybrid Pattern [3. Hybrid Orchestration]
        OrchHybrid[Orchestrator LLM] -->|Delegates to Pipeline| WorkflowSub[SequentialAgent as Tool]
    end
```

| Paradigm | How Decisions Are Made | When to Use |
|---|---|---|
| **Delegation (`AgentTool` / `as_tool`)** | The Orchestrator LLM decides when, why, and which specialist to call. | Complex, open-ended problem solving where tool order cannot be predetermined. |
| **Deterministic Workflows** | Code constructs (`SequentialAgent`, `ParallelAgent`, `LoopAgent`). | Fixed business processes (e.g., ETL, multi-stage review) requiring strict guarantees. |
| **Hybrid Orchestration** | An orchestrator LLM delegates entire sub-agent pipelines as atomic tools. | Enterprise architectures requiring both flexible routing and deterministic sub-steps. |

---

## 2. Autonomous Delegation with `as_tool` (`AgentTool`)

The `as_tool` helper wraps any `BaseAgent` into a callable `BaseTool`:

```python
from agentforge import Agent, as_tool, load_llm_config

model = load_llm_config()

# 1. Define specialist agents
sql_specialist = Agent(
    model=model,
    name="sql_expert",
    instruction="Generate, validate, and explain optimal PostgreSQL queries.",
)

python_specialist = Agent(
    model=model,
    name="python_expert",
    instruction="Write clean, PEP8-compliant, type-annotated Python scripts.",
)

# 2. Convert specialists into tools
sql_tool = as_tool(
    sql_specialist,
    description="Delegate to the SQL expert to write, optimize, or review database queries.",
)

python_tool = as_tool(
    python_specialist,
    description="Delegate to the Python expert to write or review Python scripts.",
)

# 3. Create the top-level orchestrator
orchestrator = Agent(
    model=model,
    name="tech_lead",
    instruction=(
        "You are a technical lead. Triage user requests. Delegate query tasks to "
        "the sql_expert and coding tasks to the python_expert. Synthesize their outputs."
    ),
    tools=[sql_tool, python_tool],
)

# 4. Run the orchestrator
result = orchestrator.run_sync("Create a Postgres schema for an e-commerce cart, then write a Python dataclass for it.")
print(result.text)
```

---

## 3. Session Isolation & Auditability

When an orchestrator invokes a sub-agent tool:

1. **Child Session Generation**: The child runs inside an isolated session:
   ```
   {parent_session_id}:child:{child_agent_name}:{call_sequence}
   ```
2. **Context Window Protection**: The parent LLM does not see the child's internal scratchpad, intermediate tool calls, or retry attempts. It only receives the child's final answer string.
3. **Audit Trail**: The parent's session records two key events:
   - `SUB_AGENT_CALL`: Sub-agent name, input prompt, child session ID.
   - `SUB_AGENT_RESULT`: Sub-agent name, status, event count.
   Detailed events remain preserved in the child session for compliance or forensic analysis.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Orch as Orchestrator Agent
    participant SessionStore as Session Store
    participant Child as Specialist Sub-Agent

    User->>Orch: "Write a query to find top 10 users"
    Orch->>SessionStore: append(USER_MESSAGE)
    Orch->>Orch: LLM decides to call sql_expert
    Orch->>SessionStore: append(SUB_AGENT_CALL)
    
    rect rgb(240, 245, 255)
        Note over Child,SessionStore: Isolated Child Session
        Orch->>Child: run_async(ctx)
        Child->>SessionStore: append child events
        Child-->>Orch: "SELECT user_id, count(*) FROM ..."
    end

    Orch->>SessionStore: append(SUB_AGENT_RESULT)
    Orch->>Orch: LLM synthesizes explanation
    Orch-->>User: "Here is the recommended query: ..."
```

---

## 4. State Sharing: `shared_state`

By default, child sessions start with an empty `state` dictionary to guarantee isolation. If the sub-agent needs access to context stored in the parent's session state:

```python
analyst_tool = as_tool(
    analyst_agent,
    description="Analyze data in session state.",
    shared_state=True,  # Seeds child session with a shallow copy of parent state
)
```

> **Note on State Mutation**: Child state modifications do **not** write back to the parent session. State flow is one-way (parent $\to$ child) to prevent race conditions or unexpected mutations.

---

## 5. Human-in-the-Loop on Sub-Agents

You can enforce approval on the delegation itself by setting `requires_human_approval=True`:

```python
deployer_tool = as_tool(
    deployment_agent,
    description="Deploy microservice to staging or production.",
    requires_human_approval=True,  # Human must approve before the sub-agent runs
)
```

If triggered, the parent run pauses with an `approval_request` for the sub-agent invocation, showing the arguments the orchestrator is passing to the specialist.
