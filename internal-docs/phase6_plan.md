# Phase 6: FastAPI REST + WebSocket Server — Implementation Plan

## Module Structure: `agentforge/server/`

```
agentforge/server/
├── __init__.py           # create_app, serve, serve_async, ApiKeyAuth, ServerConfig
├── auth.py               # Authenticator ABC, ApiKeyAuth, Principal
├── config.py             # ServerConfig dataclass
├── app.py                # FastAPI app factory (create_app), lifespan, middleware
├── deps.py               # FastAPI dependency-injection helpers (get_principal, get_runner)
├── models.py             # Request/response Pydantic models
├── routes/
│   ├── __init__.py
│   ├── health.py         # GET /health, GET /ready
│   ├── sessions.py       # CRUD on /v1/sessions, /v1/sessions/{id}/messages, events, pending
│   ├── requests.py       # POST /v1/sessions/{id}/requests/{rid} (user) + approver route
│   ├── approvals.py      # GET /v1/approvals (approver inbox)
│   ├── resume.py         # POST /v1/sessions/{id}/resume
│   ├── tasks.py          # GET/POST /v1/tasks
│   ├── jobs.py           # GET/POST /v1/jobs
│   └── card.py           # GET /agent-card
└── ws.py                 # WS /v1/ws WebSocket handler
```

## Auth Model

- `Authenticator` ABC: `authenticate_token(token: str) -> Principal | None`
- `Principal(user_id, roles: set[str])`
- `ApiKeyAuth`: maps SHA-256(key) -> Principal; keys must be ≥16 chars; keys never logged
- `DevAuth`: single-user, warning mode; `serve()` refuses to bind to `0.0.0.0` with DevAuth

## ServerConfig

```python
@dataclass
class ServerConfig:
    rate_limit_per_minute: int = 60
    max_message_chars: int = 10_000
    max_body_bytes: int = 1_048_576  # 1 MB
    max_concurrent_runs: int = 50
    shutdown_grace_sec: float = 10.0
    owner_may_approve: bool = False
    public_agent_card: bool = False
    expose_error_details: bool = False
    cors_origins: list[str] = field(default_factory=list)
    ws_max_frame_bytes: int = 256 * 1024
    ws_max_runs_per_connection: int = 5
```

## HTTP Endpoints

| Method | Path | Notes |
|--------|------|-------|
| GET | /health | No auth, always 200 |
| GET | /ready | No auth, reports dependency status |
| POST | /v1/sessions | Create session; user scoped |
| GET | /v1/sessions | List sessions; user scoped |
| GET | /v1/sessions/{id} | Get session; 404 for others' sessions |
| DELETE | /v1/sessions/{id} | Delete session |
| GET | /v1/sessions/{id}/events | Paged events list |
| GET | /v1/sessions/{id}/pending | Pending human requests |
| POST | /v1/sessions/{id}/messages | Run a turn; SSE with Accept: text/event-stream |
| POST | /v1/sessions/{id}/requests/{rid} | User answers their own question/approval |
| POST | /v1/users/{uid}/sessions/{id}/requests/{rid} | Approver answers any session |
| GET | /v1/approvals | Approver inbox (approval role required) |
| POST | /v1/sessions/{id}/resume | Answer multiple pending at once |
| GET | /v1/tasks | List available tasks |
| POST | /v1/tasks/{name} | Run a task directly; 202+Location for async |
| GET | /v1/jobs | User's background jobs |
| GET | /v1/jobs/{id} | Single job |
| POST | /v1/jobs/{id}/cancel | Cancel job |
| GET | /agent-card | SEL agent card |

## Security Rules

- Another user's resource: always **404** (not 403)
- Answers come from token credentials, never from the request body (prevents audit forgery)
- Approver edits re-validated before the request is consumed
- Runs detach from connections: disconnect does NOT cancel a turn
- Errors: generic message + `error_id` in response; real cause in server log
- X-Request-ID header on every response
- CORS off by default

## SSE Stream

Event names match EventKind values, then `done`, then `stream_error`.
Keepalive comments sent every 15s.
Format: `event: <kind>\ndata: <json>\n\n`

## WebSocket Protocol (`/v1/ws`)

Messages are JSON objects with `type` field.
- Auth: first frame `{"type": "auth", "token": "..."}` or Authorization header
- Run: `{"type": "run", "session_id": "...", "message": "...", "user_id": "..."}`
- Resume: `{"type": "resume", "session_id": "...", "responses": {...}}`
- Events streamed as `{"type": "event", "event": {...}}`
- Done: `{"type": "done", "session_id": "..."}`
- Error: `{"type": "error", "message": "...", "error_id": "..."}`

## Files to Create/Modify

| File | Action |
|------|--------|
| `agentforge/server/__init__.py` | New – public API |
| `agentforge/server/auth.py` | New – Authenticator, Principal, ApiKeyAuth, DevAuth |
| `agentforge/server/config.py` | New – ServerConfig |
| `agentforge/server/app.py` | New – create_app, serve, serve_async |
| `agentforge/server/deps.py` | New – FastAPI DI helpers |
| `agentforge/server/models.py` | New – request/response schemas |
| `agentforge/server/routes/` | New – all route modules |
| `agentforge/server/ws.py` | New – WebSocket handler |
| `agentforge/__init__.py` | Add server exports |
| `pyproject.toml` | Add `server` optional dep group |
| `examples/dominos_server.py` | New – working example |
| `tests/test_server.py` | New – HTTP + SSE + WS tests |
