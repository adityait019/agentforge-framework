# How-To: Debugging & Troubleshooting

This guide covers diagnostic techniques, event tracing, and logging tools for debugging applications built on `selagent-framework`.

---

## 1. Enabling Verbose Logging

`selagent` uses Python's standard `logging` library under the logger name `"selagent"`:

```python
import logging

# Configure standard root logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

# Set selagent logger to DEBUG to inspect tool dispatches and model turns
logging.getLogger("selagent").setLevel(logging.DEBUG)
```

### Log Levels
- **`DEBUG`**: Raw prompts, tool schema serialization, retry backoff sleep intervals, and lease renewal ticks.
- **`INFO`**: Turn start/end, session creation, and server startup/shutdown messages.
- **`WARNING`**: Lease expiration warnings, graceful shutdown timeouts, and unretried tool errors.
- **`ERROR`**: Fatal model failures, database conflicts, and unhandled exceptions.

---

## 2. Event Stream Inspection

Rather than waiting for the final output string, stream events to observe the exact sequence of reasoning and tool executions:

```python
from selagent import EventKind

async for event in agent.run_stream("Calculate balance for account ACC-42"):
    print(f"[{event.timestamp.strftime('%H:%M:%S')}] {event.kind.value.upper()}:")
    
    if event.kind == EventKind.TOOL_CALL:
        calls = event.message.tool_calls if event.message else []
        for call in calls:
            print(f"  -> Calling {call.name} with arguments: {call.arguments}")
            
    elif event.kind == EventKind.TOOL_RESULT:
        print(f"  <- Tool result: {event.text[:120]}...")
        if event.error:
            print(f"  <!> Tool error: {event.error}")
            
    elif event.kind == EventKind.APPROVAL_REQUEST:
        print(f"  [PAUSED] Waiting for approval: {event.data}")
```

---

## 3. Isolating Logic with `MockLlm`

If an agent behaves unexpectedly, determine whether the issue is caused by the model's non-deterministic reasoning or a bug in your tool logic by replacing the model with `MockLlm`:

```python
from selagent import MockLlm

# Script the exact tool call you want to test
mock_llm = MockLlm([
    MockLlm.tool_call("my_tool", {"param_a": "test_value"}),
    "Final synthetic response after tool execution.",
])

agent = Agent(model=mock_llm, name="debugger", tools=[my_tool])
result = agent.run_sync("Trigger test")
```

If this succeeds, the issue is with the LLM prompt or parameters; if it fails, the bug is inside `my_tool`.

---

## 4. Recovering from Cut-Off Turns (`needs_recovery`)

If a worker node crashes mid-turn after an LLM requested tools but before the tool results could be persisted:

```python
# Check if the session was cut off mid-turn
if await runner.needs_recovery(session_id="ses_abc"):
    print("Session was cut off mid-turn. Calling resume({}) to close unanswered calls...")
    # Resuming with empty responses reports 'unknown outcome' to the model safely
    await runner.resume({}, session_id="ses_abc")
```

---

## 5. Inspecting the Audit Trail

The audit log maintains an append-only summary of decisions with credentials redacted:

```python
# Query recent audit records for a session
records = await audit_log.query(session_id="ses_abc", limit=20)

for rec in records:
    print(f"[{rec.ts}] Agent: {rec.agent} | Kind: {rec.kind} | Summary: {rec.summary}")
```
