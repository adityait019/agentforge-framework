# FAQ & Troubleshooting

This document addresses frequently asked architectural questions, common errors, and resolution strategies for `agentforge-framework`.

---

## 1. Frequently Asked Questions

### What is the difference between `run()` and `run_sync()`?
- `await agent.run(...)` is an asynchronous coroutine designed for `asyncio` applications, FastAPI web servers, and event loops.
- `agent.run_sync(...)` is a blocking helper for standalone CLI scripts and quick experiments. It internally calls `asyncio.run()`.
> **Caution**: Calling `run_sync()` inside an already active event loop (e.g. inside a FastAPI route or Jupyter notebook) will raise `RuntimeError: This event loop is already running`. Always use `await agent.run(...)` in async environments.

---

### What causes `SessionConflictError`?
`agentforge` enforces sequential event ordering per session. If two concurrent requests attempt to append events to the same `session_id` at the same time:
- The first write succeeds.
- The second write is rejected with `SessionConflictError` to prevent interleaved, corrupted dialogue histories.
**Resolution**: Do not fire concurrent `run()` calls against the same `session_id`. If multiple turns must occur, serialize them or assign unique session IDs.

---

### What does `PendingRequestsError` mean?
`PendingRequestsError` is raised when you call `runner.run()` with a new message on a session that is currently paused waiting for human approval or an answer to an `ask_human` question.
**Resolution**: A paused conversation cannot accept new user prompts until pending requests are resolved. Call `runner.resume({"req_id": True}, session_id=...)` to approve or deny the pending requests first.

---

### Can I pause a run and resume it days later from a different server?
**Yes.** When using `approval_handler=pause_for_human` with a persistent backend (`PostgresSessionService`), the run terminates immediately with `RunResult.interrupted=True`. No threads, memory handles, or database locks are held open. Days later, any server instance with access to the database can call `runner.resume()` to continue execution.

---

### How does `agentforge` handle API keys and secrets securely?
1. Config models (`LlmConfig`, `AgentSpec`) store only environment variable **names** (e.g. `"OPENAI_API_KEY"`), never plaintext secret values.
2. The audit logging engine automatically redacts sensitive parameter values matching keys like `password`, `token`, `secret`, `authorization`, `api_key`, `card_number`, etc.
3. Secrets can be injected via standard environment variables, `_FILE` paths, or Kubernetes `/run/secrets/` mounts.

---

### Why does my `@task` fail with `ToolDefinitionError` when setting `retries > 0`?
Retrying an operation that has side effects (such as charging a credit card or dropping a database partition) can cause catastrophic duplicate executions. `agentforge` strictly enforces that `retries > 0` requires `idempotent=True`:
```python
# CORRECT
@task(idempotent=True, retries=3)
async def query_endpoint(): ...

# INCORRECT (raises ToolDefinitionError)
@task(retries=3)
async def charge_customer(): ...
```

---

### Can sub-agents see the parent agent's conversation history?
**No.** By design, each sub-agent invocation runs inside an isolated namespaced child session:
```
{parent_session_id}:child:{sub_agent_name}:{call_sequence}
```
The child agent only sees the prompt provided to it in its `input` parameter. This prevents context window bloat and keeps internal reasoning isolated.

---

### Why must I use `serve_async` instead of `serve` when using PostgreSQL?
In `asyncpg`, a connection pool is bound to the specific `asyncio` event loop in which it was opened.
- `serve(app)` calls `uvicorn.run()`, which creates a brand-new event loop, rendering pre-opened database connections unusable.
- `await serve_async(app)` runs Uvicorn on the **current** event loop where you opened your database pool.

---

### What happens if a worker node crashes during a background job?
Background jobs hold an expiring lease (`lease_until`). If the worker node dies, the lease expires. When another worker node boots or runs:
- Tasks marked `idempotent=True` are automatically restarted.
- Tasks that are **not** idempotent are marked `FAILED` with an explanation to prevent accidental duplicate side effects.

---

## 2. Troubleshooting Common Errors

| Error Message | Root Cause | Resolution |
|---|---|---|
| `ConfigurationError: API key 'OPENAI_API_KEY' not found` | The variable named in `api_key_env` is not defined in the environment. | Set `export OPENAI_API_KEY=...` or define it in your `.env` file. |
| `ToolDefinitionError: 'ask_human' is reserved for a built-in tool` | Attempted to define a tool with a reserved framework name. | Choose a different name; reserved names include `ask_human`, `get_task_status`, `load_skill`, `save_memory`. |
| `PendingRequestsError: Session is waiting for a human on N request(s)` | Sent a new prompt to a paused session. | Call `runner.resume({request_id: True}, session_id=...)` before sending new turns. |
| `AgentRunError: max_steps exceeded` | The agent executed `max_steps` tool calls without producing a final answer. | Increase `max_steps=15` or refine tool outputs so the model understands when the task is complete. |
| `SkillError: SKILL.md must start with a '---' front matter block` | Skill file lacks valid YAML front matter. | Add YAML front matter enclosed in `---` at the very top of `SKILL.md`. |
| `SessionError: No session 'ses_123' for user 'default'` | Attempted to access a session belonging to another user. | Verify the `user_id` parameter matches the session owner. |
| `MemoryError: memory text is empty` | Tried to save blank or whitespace-only memory. | Provide non-empty string content up to 2,000 characters. |
