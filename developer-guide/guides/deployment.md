# How-To: Production Deployment

This guide explains how to package, containerize, and deploy `agentforge-framework` applications to production using FastAPI, Docker, PostgreSQL, and Redis.

---

## 1. Production Architecture

```mermaid
flowchart TD
    Ingress[Load Balancer / Cloudflare] --> Service1[agentforge Pod 1 (FastAPI)]
    Ingress --> Service2[agentforge Pod 2 (FastAPI)]
    
    Service1 <--> Redis[(Redis: Session Cache)]
    Service2 <--> Redis
    
    Service1 <--> Postgres[(PostgreSQL: Sessions, Audit, Jobs, pgvector)]
    Service2 <--> Postgres
```

---

## 2. Server Entrypoint (`server.py`)

Create a production entrypoint script:

```python
"""server.py: Production microservice entrypoint."""
import asyncio
import os
from agentforge import Agent, Runner, TaskManager, load_llm_config
from agentforge.server import ApiKeyAuth, ServerConfig, create_app, serve_async
from agentforge.storage.postgres import (
    PostgresAuditLog,
    PostgresDatabase,
    PostgresJobStore,
    PostgresSessionService,
)

async def main():
    dsn = os.environ["DATABASE_URL"]
    
    # 1. Connect to PostgreSQL and apply migrations
    db = await PostgresDatabase.connect(dsn, min_size=2, max_size=20)
    await db.migrate()

    # 2. Assemble Agent and TaskManager
    agent = Agent(
        model=load_llm_config(),
        name="production_agent",
        task_manager=TaskManager(store=PostgresJobStore(db)),
    )

    # 3. Create Runner with durable PostgreSQL backends
    runner = Runner(
        agent,
        app_name="enterprise_core",
        session_service=PostgresSessionService(db),
        audit_log=PostgresAuditLog(db),
    )

    # 4. Authentication: Reads agentforge_API_KEYS env var (format: "key1=alice:user,key2=bob:approver")
    auth = ApiKeyAuth.from_env()

    # 5. Production Server Configuration
    config = ServerConfig(
        host="0.0.0.0",
        port=8000,
        max_concurrent_runs=150,     # Max simultaneous agent turns
        rate_limit_per_minute=100,   # Prevent API abuse
        shutdown_grace_sec=30.0,     # Allow in-flight turns to complete during SIGTERM
    )

    # 6. Build FastAPI App
    app = create_app(runner, auth=auth, config=config, closers=[db.close])

    # 7. Start server within current event loop
    await serve_async(app, host=config.host, port=config.port)

if __name__ == "__main__":
    asyncio.run(main())
```

> **The `serve_async` Rule**: Notice we used `await serve_async(app)` instead of `serve(app)`. Because `PostgresDatabase.connect()` binds connection pools to the current asyncio event loop, `serve_async` ensures Uvicorn runs on that **same** loop rather than creating a new one.

---

## 3. Docker Containerization

### Dockerfile

```dockerfile
FROM python:3.12-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY agentforge/ agentforge/

# Install dependencies into a virtual environment
RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --upgrade pip && \
    /opt/venv/bin/pip install ".[postgres,redis,server]"

FROM python:3.12-slim AS runner

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY . .

# Run as non-root user
RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Health check probes
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
  CMD curl -f http://localhost:8000/health || exit 1

CMD ["python", "server.py"]
```

---

## 4. Kubernetes Secret Mounts

When deploying to Kubernetes, mount API keys and database passwords as volume secrets at `/run/secrets/`.

`agentforge`'s secret resolver will automatically detect secrets under `/run/secrets/<SECRET_NAME>`:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: agentforge-service
spec:
  replicas: 3
  template:
    spec:
      containers:
      - name: agent
        image: my-registry.com/agentforge:latest
        ports:
        - containerPort: 8000
        livenessProbe:
          httpGet:
            path: /health
            port: 8000
        readinessProbe:
          httpGet:
            path: /ready
            port: 8000
        volumeMounts:
        - name: secret-volume
          mountPath: /run/secrets
          readOnly: true
      volumes:
      - name: secret-volume
        secret:
          secretName: agent-secrets
```

---

## 5. Endpoints Reference for Ingress

- `GET /health`: Liveness probe (returns `{"status": "ok"}`). No authentication required.
- `GET /ready`: Readiness probe (verifies agent config). No authentication required.
- `POST /v1/sessions`: Create a new session for a user.
- `POST /v1/sessions/{id}/messages`: Submit user prompt (JSON or Server-Sent Events).
- `GET /v1/approvals`: Inbox for human approvers (requires `approver` role).
- `POST /v1/sessions/{id}/resume`: Resume a paused session with decisions.
- `GET /agent-card`: Publishes the machine-readable SEL Agent Card.
