# How-To: Debugging, Logging & Distributed Tracing

This guide covers diagnostic techniques, structured logging, distributed tracing, and event streaming for applications built on `agentforge-framework`.

---

## 1. Structured & Contextual Logging

`agentforge` provides high-performance, structured logging with automatic context propagation via `contextvars` and secret redaction.

### Quick Setup

Configure logging in one line with `configure_logging`:

```python
import logging
from agentforge.logging import configure_logging

# Human-friendly colored terminal output with correlation tags
configure_logging(level=logging.INFO, fmt="console")

# Or production JSON output for Datadog / CloudWatch / ELK
configure_logging(level=logging.INFO, fmt="json")
```

### Contextual Correlation

Contextual fields (`session_id`, `user_id`, `agent_name`, `trace_id`, `span_id`) are stored in `contextvars` and automatically stamped on all log records produced across async coroutines and threadpools:

```python
from agentforge.logging import log_context

with log_context(session_id="sess_123", user_id="usr_abc", agent_name="finance_agent"):
    # Any logging call within this scope automatically contains the context!
    logger.info("Executing transaction check")
```

JSON output example:
```json
{
  "timestamp": "2026-10-26T01:15:30.123456Z",
  "level": "INFO",
  "name": "agentforge",
  "message": "Executing transaction check",
  "session_id": "sess_123",
  "user_id": "usr_abc",
  "agent_name": "finance_agent",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "span_id": "00f067aa0ba902b7"
}
```

Console output example:
```text
2026-10-26 01:15:30.123 [INFO] [agent:finance_agent sess:sess_123 trc:4bf92f35] agentforge: Executing transaction check
```

### Built-in Secret Redaction

The logging subsystem automatically redacts sensitive tokens, API keys, passwords, bearer tokens, and secrets from both messages and dictionary arguments.

---

## 2. Distributed Tracing

`agentforge` includes a zero-dependency distributed tracing subsystem aligned with **OpenTelemetry GenAI Semantic Conventions**.

### Architecture Overview

- **Automatic Span Emission**:
  - `SpanKind.AGENT`: Root turn span (`agent.run <name>`) with session and user metadata.
  - `SpanKind.LLM`: Model invocation (`llm.generate <model>`) tracking prompt/completion tokens and model IDs.
  - `SpanKind.TOOL`: Function tool executions (`tool.<name>`) tracking duration, redacted arguments, and errors.
  - `SpanKind.WORKFLOW`: Workflow pipeline steps (`workflow.sub_agent <name>`).
  - `SpanKind.HITL`: Human-in-the-loop checkpoints (`hitl.approval <tool>`).
  - `SpanKind.SERVER`: FastAPI HTTP requests with W3C `traceparent` extraction.
- **Trace Context Propagation**:
  - Automatically linked across parent/child spans via async `contextvars`.
  - Automatically injected into `Event.trace_id` and `Event.span_id`.
  - Serialized to and parsed from W3C Trace Context `traceparent` headers (`00-{trace_id}-{span_id}-01`).

### Using the Tracer

```python
from agentforge.tracing import tracer, trace, SpanKind

# Global trace context manager
with trace("custom_operation", kind=SpanKind.INTERNAL, attributes={"query": "test"}) as span:
    span.add_event("stage_1_completed", {"items": 5})
    # Do work...
```

### Exporters

`agentforge` supports pluggable exporters that can be registered on `tracer`:

```python
from agentforge.tracing import (
    tracer,
    ConsoleSpanExporter,
    InMemorySpanExporter,
    JsonSpanExporter,
    OpenTelemetryBridge,
)

# 1. Console exporter (logs human-readable traces to stderr / logger)
tracer.add_exporter(ConsoleSpanExporter())

# 2. JSON Lines file exporter
tracer.add_exporter(JsonSpanExporter("traces.jsonl"))

# 3. In-memory exporter (ideal for testing, assertions, and evals)
memory_exporter = InMemorySpanExporter()
tracer.add_exporter(memory_exporter)

# 4. OpenTelemetry SDK bridge (for Datadog, Honeycomb, Jaeger, New Relic)
# Zero external dependency required: forwards spans if opentelemetry is installed
tracer.add_exporter(OpenTelemetryBridge())
```

### W3C Traceparent Header Propagation

In distributed microservices, incoming HTTP headers containing `traceparent` automatically correlate agent runs with upstream API gateways:

```python
# Client request:
# GET /sessions/{id}/runs HTTP/1.1
# traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01

# Response headers:
# traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-5d41402abc4b2a76-01
```

---

## 3. Event Stream Inspection

Rather than waiting for the final output string, stream events to observe the exact sequence of reasoning, tool executions, and trace IDs:

```python
from agentforge import EventKind

async for event in runner.run_stream("Calculate balance for account ACC-42"):
    print(f"[{event.timestamp.strftime('%H:%M:%S')}] {event.kind.value.upper()} (trace={event.trace_id}):")
    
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

## 4. Isolating Logic with `MockLlm`

If an agent behaves unexpectedly, determine whether the issue is caused by non-deterministic reasoning or a bug in your tool logic by replacing the model with `MockLlm`:

```python
from agentforge import Agent, MockLlm, tool_call

mock_llm = MockLlm([
    tool_call("my_tool", param_a="test_value"),
    "Final synthetic response after tool execution.",
])

agent = Agent(model=mock_llm, name="debugger", tools=[my_tool])
result = await agent.run("Trigger test")
```

If this succeeds, the issue is with the LLM prompt or parameters; if it fails, the bug is inside `my_tool`.

---

## 5. Recovering from Cut-Off Turns (`needs_recovery`)

If a worker node crashes mid-turn after an LLM requested tools but before the tool results could be persisted:

```python
if await runner.needs_recovery(session_id="ses_abc"):
    print("Session was cut off mid-turn. Calling resume({}) to close unanswered calls...")
    # Resuming with empty responses reports 'unknown outcome' to the model safely
    await runner.resume({}, session_id="ses_abc")
```

---

## 6. Inspecting the Audit Trail

The audit log maintains an append-only summary of decisions with credentials redacted:

```python
records = await audit_log.query(session_id="ses_abc", limit=20)

for rec in records:
    print(f"[{rec.ts}] Agent: {rec.agent} | Kind: {rec.kind} | Summary: {rec.summary}")
```

---

## 7. Interactive Debugging with `agentforge dev`

To inspect sessions, span waterfalls, and evaluations visually in your browser:

```bash
pip install "agentforge[devui]"
agentforge dev examples/devui_demo.py
```

See the [Developer Web UI Guide](../devui.md) for Playground forking, Trace Viewer diffing, Eval Console debugging, and `agentforge traces prune`.
