# Agents

The `Agent` class (inheriting from `BaseAgent`) is the primary engine for creating autonomous, tool-using, multi-turn AI assistants in `agentforge-framework`.

---

## 1. Responsibilities & Internal Architecture

An `Agent` coordinates:
1. **Prompt Management**: Injects static instructions or dynamic context-aware system prompts, skill catalogs, and auto-recalled memories.
2. **The ReAct Loop**: Invokes the configured LLM, captures internal reasoning / chain-of-thought tokens (emitting `EventKind.THINKING`), parses requested tool calls, evaluates human-in-the-loop gates, runs tools concurrently, and repeats until the model produces a final answer or reaches `max_steps`.
3. **Task & Job Dispatch**: Detects `@task(is_async=True)` tools and delegates them to the `TaskManager` as background jobs.
4. **Resumption & Crash Handling**: Recovers interrupted turns, processes resumed human decisions, and reports tool execution outcomes back to the model.

```mermaid
flowchart TD
    Start([run_async Invocation]) --> MemRecall{auto_recall > 0?}
    MemRecall -->|Yes| FetchMem[Fetch nearest semantic memories]
    MemRecall -->|No| BuildPrompt[Assemble system prompt & skills catalog]
    FetchMem --> BuildPrompt
    
    BuildPrompt --> ModelCall[Call LLM with message history]
    ModelCall --> CheckThinking{Thinking Tokens?}
    CheckThinking -->|Yes & emit_thinking_events| EmitThinking[Emit THINKING event]
    CheckThinking -->|No| CheckOutput
    EmitThinking --> CheckOutput{Output Type}
    
    CheckOutput -->|Final Text| FinalEvent[Emit MESSAGE event is_final=True]
    CheckOutput -->|Tool Calls| GateCheck{Needs Approval?}
    
    GateCheck -->|Yes & Paused| Interrupt[Emit INTERRUPT event & halt turn]
    GateCheck -->|Yes & Approved| ExecuteTools[Execute tools concurrently]
    GateCheck -->|No| ExecuteTools
    
    ExecuteTools --> FormatResults[Format tool results as messages]
    FormatResults --> LoopCheck{steps < max_steps?}
    LoopCheck -->|Yes| ModelCall
    LoopCheck -->|No| MaxStepError[Emit ERROR: max_steps exceeded]
```

---

## 2. Constructor Reference

```python
Agent(
    *,
    model: LlmConfig | BaseLlm | str,
    name: str,
    description: str = "",
    instruction: str | Callable[[InvocationContext], str] = "",
    tools: Sequence[ToolLike] = (),
    max_steps: int = 10,
    tool_timeout_sec: float | None = None,
    spec: AgentSpec | None = None,
    approval_handler: ApprovalHandler | None = None,
    approval_policy: ApprovalPolicy | None = None,
    approval_timeout_sec: float | None = 600.0,
    input_handler: InputHandler | None = None,
    input_timeout_sec: float | None = 600.0,
    task_manager: TaskManager | None = None,
    skills: Any = None,
    memory: BaseMemory | None = None,
    auto_recall: int = 0,
    memory_min_score: float = 0.0,
    rerun_idempotent_jobs: bool = True,
)
```

### Parameter Details

| Parameter | Type | Default | Description |
|---|---|---|---|
| `model` | `LlmConfig \| BaseLlm \| str` | *Required* | Model config, provider string (e.g. `"openai/gpt-4o"`), or `BaseLlm` instance. |
| `name` | `str` | *Required* | Alphanumeric identifier (`^[A-Za-z_][A-Za-z0-9_]*$`). |
| `description` | `str` | `""` | Description of agent purpose; used when delegating work or in SEL cards. |
| `instruction` | `str \| Callable` | `""` | Static system prompt, or a callable `(ctx: InvocationContext) -> str`. |
| `tools` | `Sequence` | `()` | List of `@tool` / `@task` functions or `BaseTool` instances. |
| `max_steps` | `int` | `10` | Maximum LLM roundtrips allowed per single turn to avoid runaway loops. |
| `tool_timeout_sec` | `float \| None` | `None` | Timeout applied to each individual tool execution. |
| `spec` | `AgentSpec \| None` | `None` | SEL metadata specification (identity, capabilities, config requirements). |
| `approval_handler` | `ApprovalHandler` | `None` | HITL handler: `console_approval`, `ApprovalBroker`, or `pause_for_human`. |
| `approval_policy` | `ApprovalPolicy` | `None` | Callable `(tool_name, args, ctx) -> bool \| str` gating risky calls. |
| `input_handler` | `InputHandler` | `None` | Provides the agent with an `ask_human` tool to query the user. |
| `task_manager` | `TaskManager` | `None` | Background job execution manager for long-running asynchronous tasks. |
| `skills` | `str \| Path \| list` | `None` | Path to skills directory, individual skill folder, or `SkillSet`. |
| `memory` | `BaseMemory \| None` | `None` | Long-term memory store (`InMemoryMemory`, `PgVectorMemory`). |
| `auto_recall` | `int` | `0` | Automatically recall top-N memories matching each user turn into context. |
| `memory_min_score` | `float` | `0.0` | Minimum cosine similarity threshold (0.0 to 1.0) for recalled memories. |

---

## 3. Dynamic Instructions

You can provide dynamic system prompts by passing a function that takes `InvocationContext`:

```python
from agentforge import Agent, InvocationContext, load_llm_config

def dynamic_prompt(ctx: InvocationContext) -> str:
    role = ctx.session.state.get("user_role", "standard")
    return f"You are a helpful assistant. The current user is {ctx.user_id} with role '{role}'."

agent = Agent(
    model=load_llm_config(),
    name="context_aware_agent",
    instruction=dynamic_prompt,
)
```

---

## 4. Execution Methods

Agents provide convenient synchronous, asynchronous, and streaming execution methods:

### Asynchronous Execution (`run`)
```python
result = await agent.run(
    "Check inventory for item SKU-99",
    user_id="alice",
    session_id="session-101",
)
print(result.text)
print("Tokens used:", result.usage.total_tokens)
```

### Streaming Events (`run_stream`)
```python
async for event in agent.run_stream("Generate quarterly report"):
    if event.kind == EventKind.TOOL_CALL:
        print(f"[Tool] Invoking: {event.data}")
    elif event.kind == EventKind.MESSAGE and event.is_final:
        print(f"[Agent] {event.text}")
```

### Synchronous Blocking Script Wrapper (`run_sync`)
```python
# For standalone scripts and testing outside an existing asyncio loop
result = agent.run_sync("Hello!")
print(result.text)
```

---

## 5. Direct Task Execution (`run_task`)

When you want to execute an agent's registered `@task` directly without involving the LLM reasoning loop:

```python
outcome = await agent.run_task("lookup_customer", {"customer_id": "C-100"})
print(outcome.result)
```

---

## 6. Best Practices & Limitations

### Best Practices
- **Set realistic `max_steps`**: The default (10) prevents runaway loops. For complex multi-step research, increase to 15-20.
- **Fail-Fast with `spec`**: Always attach an `AgentSpec` to production agents so that missing secrets or env vars prevent startup rather than causing runtime errors.
- **Isolate Sub-Agents**: If an agent performs a distinct secondary task (e.g. data analysis, translation), wrap it using `as_tool(sub_agent)` rather than bloating one agent with dozens of unrelated tools.

### Limitations
- **Thread Cancellation**: In Python, synchronous tools running in worker threads cannot be forcibly killed upon timeout; the agent loop will stop waiting for them, but the thread will run to completion. Use `async def` for cancellable tools.
- **Event Loop Binding**: Do not call `run_sync()` inside an active asyncio event loop (e.g., inside FastAPI routes); use `await run()` instead.
