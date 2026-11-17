# Events & Streaming

`agentforge-framework` is built on a streaming, event-driven architecture. Every user interaction, model reasoning step, tool call, approval decision, and background task is emitted as a typed `Event`.

---

## 1. The `Event` Data Model

Defined in `agentforge.events`, an `Event` represents an immutable point-in-time state transition:

```python
class Event(BaseModel):
    id: str                                  # Prefixed identifier, e.g. "evt_01J..."
    author: str                              # "user" or the agent's name
    kind: EventKind                          # Specific event type
    message: Message | None = None           # Present for LLM-visible conversation turns
    is_final: bool = False                   # True if this is the final event of the turn
    error: str | None = None                 # Error details if kind == ERROR or tool failed
    data: dict[str, Any] | None = None       # Structured metadata (approvals, task IDs, etc.)
    usage: Usage | None = None               # Token usage (prompt_tokens, completion_tokens)
    timestamp: datetime                      # UTC timestamp
```

### Event Convenience Property:
- `event.text`: Helper returning `event.message.content or ""` if a message exists, or `str(event.data["thinking_content"])` for `THINKING` events.

---

## 2. EventKind Catalog

| `EventKind` Enum | Emitted By | Purpose | Payload in `data` |
|---|---|---|---|
| `MESSAGE` | User / Agent | Dialogue text from user or LLM. | None |
| `THINKING` | Agent | Captured reasoning / chain-of-thought tokens from reasoning models (`o1`, `o3`, `R1`, Gemini). | `{"thinking_content": "<reasoning text>"}` |
| `TOOL_CALL` | Agent | LLM has decided to call one or more tools. | List of tool calls |
| `TOOL_RESULT` | Tool | Output returned by a tool or task. | Tool output or error string |
| `APPROVAL_REQUEST` | HumanGate | Tool call blocked awaiting human decision. | Tool name, arguments, policy reason |
| `APPROVAL_DECISION` | Human / Broker | Approver approved, denied, or edited call. | `approved: bool`, `edited_args: dict` |
| `INPUT_REQUEST` | AskHumanTool | Model asked the human a question. | Question text, suggested options |
| `INPUT_RESPONSE` | Human / Broker | Human answered or declined the question. | Answer string |
| `SKILL_LOADED` | Agent / Skills | Agent read a `SKILL.md` instruction file. | Skill name, folder SHA-256 digest |
| `SKILL_FILE_READ` | Agent / Skills | Agent read a file referenced by a skill. | File path, SHA-256 file hash |
| `MEMORY_SAVED` | Memory | Agent stored a long-term user fact. | Memory ID, content snippet |
| `MEMORY_RECALLED` | Memory | Agent context primed with relevant memories. | Recalled memory count & IDs |
| `INTERRUPT` | Runner | Run halted due to pending approvals/questions. | List of pending request IDs |
| `ERROR` | Runner / Agent | Unrecoverable turn failure (model error, step cap). | Error message |
| `SUB_AGENT_CALL` | Workflow / Tool | Work delegated to a child sub-agent. | Sub-agent name, input, child session ID |
| `SUB_AGENT_RESULT` | Workflow / Tool | Child sub-agent completed execution. | Sub-agent name, event count, status |

> [!NOTE]
> **Ephemeral Invariant for Reasoning Tokens (`EventKind.THINKING`)**:
> `thinking_content` is streamed immediately via `EventKind.THINKING` so UIs can display collapsible reasoning blocks. However, thinking content is **never stored in session history** and **never re-sent to the model** on subsequent turns, avoiding token bloat and API errors.

---

## 3. Streaming Events Locally

Use `run_stream()` to consume events asynchronously as they are produced:

```python
import asyncio
from agentforge import Agent, EventKind, load_llm_config, tool

@tool
def lookup_sku(sku: str) -> str:
    """Lookup warehouse location for SKU."""
    return f"SKU {sku} is in Aisle 4, Shelf B."

async def main():
    agent = Agent(
        model=load_llm_config(),
        name="logistics_bot",
        tools=[lookup_sku],
    )

    print("--- Streaming Turn ---")
    async for event in agent.run_stream("Where is SKU-42 located?"):
        match event.kind:
            case EventKind.MESSAGE if event.author == "user":
                print(f"[User]: {event.text}")
            case EventKind.THINKING:
                print(f"[Thinking]: {event.text}")
            case EventKind.TOOL_CALL:
                print(f"[Model Call]: Invoking tools...")
            case EventKind.TOOL_RESULT:
                print(f"[Tool Output]: {event.text}")
            case EventKind.MESSAGE if event.is_final:
                print(f"[Assistant Response]: {event.text}")
            case EventKind.ERROR:
                print(f"[Error]: {event.error}")

asyncio.run(main())
```

---

## 4. Streaming via Server-Sent Events (SSE) and WebSockets

When serving agents via FastAPI (`create_app`), event streams are available over standard web protocols.

### Server-Sent Events (SSE)
Submit a user message via HTTP POST with `Accept: text/event-stream`:

```bash
curl -X POST http://localhost:8000/v1/sessions/ses_123/messages \
  -H "Authorization: Bearer my-secret-api-key" \
  -H "Accept: text/event-stream" \
  -H "Content-Type: application/json" \
  -d '{"content": "Calculate inventory metrics"}'
```

The response streams newline-delimited SSE chunks:
```
event: message
data: {"id":"evt_01","kind":"tool_call","author":"logistics_bot"}

event: message
data: {"id":"evt_02","kind":"message","is_final":true,"text":"Inventory is nominal."}
```

### Full-Duplex WebSockets
Connect to `/v1/ws` for bidirectional interaction:
- Receive real-time `Event` JSON packets.
- Stream human approval decisions directly over the socket.

---

## 5. Append-Only Immutable Audit Trail

In production, every emitted event is captured by the configured `AuditLog` (`PostgresAuditLog` or `InMemoryAuditLog`).

```mermaid
flowchart LR
    EventStream[Live Event Stream] --> Redaction[Redaction Engine: redact()]
    Redaction --> ContentHash[SHA-256 Hashing of Large Outputs]
    ContentHash --> PostgresTable[(PostgreSQL audit_log Table)]
    PostgresTable -.-> Rejected[UPDATE / DELETE / TRUNCATE Blocked by DB Trigger]
```

### Key Security & Compliance Guarantees:
1. **Automatic Secret Redaction**: Parameter values associated with keys like `password`, `token`, `api_key`, `secret`, `authorization`, `ssn`, `cvv`, and `otp` are replaced with `[REDACTED]`.
2. **Privacy-Preserving Content Hashes**: Large conversational texts and raw tool results are not copied into the audit log (preventing duplicate storage of PII). Only text lengths and SHA-256 cryptographic digests are recorded.
3. **Database Write-Once Invariant**: The PostgreSQL migration attaches a database trigger that rejects any `UPDATE`, `DELETE`, or `TRUNCATE` operations on `agentforge_audit_log`.
