# Installation Guide

This guide covers installing `agentforge-framework` (`agentforge`), setting up optional storage connectors, and configuring local infrastructure for development and production.

---

## 1. System Requirements

- **Python**: Version **3.12** or higher.
- **Operating System**: Linux, macOS, or Windows (Windows 10/11 supported natively).
- **Package Manager**: `pip`, `uv`, or `poetry`.

---

## 2. Core Installation

The core installation includes the essential framework engine, async runtime, in-memory storage, mock adapters, and native direct HTTP adapters (`CustomLlm` using `httpx`) with **zero dependency on LiteLLM**.

```bash
# Clone the repository
git clone https://github.com/your-org/agentforge-framework.git
cd agentforge-framework

# Create a Python 3.12 virtual environment
python3.12 -m venv .venv

# Activate the virtual environment
# On Linux/macOS:
source .venv/bin/activate
# On Windows PowerShell:
.venv\Scripts\Activate.ps1

# Install the core framework in editable mode
pip install -e .
```

---

## 3. Optional Dependency Extras

`agentforge` follows a lean dependency philosophy. Specialized storage backends, servers, and embedding engines are available via optional extras:

| Extra | Purpose | Included Packages | Installation Command |
|---|---|---|---|
| `postgres` | Durable sessions, pgvector memory, jobs, and immutable audit logs | `asyncpg>=0.29` | `pip install -e ".[postgres]"` |
| `redis` | High-performance distributed session caching | `redis>=5` | `pip install -e ".[redis]"` |
| `server` | Production HTTP REST API, SSE streaming, and WebSockets | `fastapi>=0.162.0`, `uvicorn[standard]>=0.30`, `websockets>=17.4` | `pip install -e ".[server]"` |
| `devui` | Local Developer Web UI (`agentforge dev`) | `fastapi>=0.162.0`, `uvicorn[standard]>=0.30`, `websockets>=17.4` | `pip install -e ".[devui]"` |
| `huggingface` | Local semantic embeddings via Sentence Transformers | `sentence-transformers>=3` | `pip install -e ".[huggingface]"` |
| `examples` | Running interactive demos (e.g., Domino's assistant) | `python-dotenv`, `asyncpg`, `redis` | `pip install -e ".[examples]"` |
| `dev` | Development tools, test runner, linter, and type checker | `pytest`, `pytest-asyncio`, `ruff`, `mypy`, `asyncpg`, `redis` | `pip install -e ".[dev]"` |

### Full Production Install

To install all capabilities needed for a production server with PostgreSQL and Redis:

```bash
pip install -e ".[postgres,redis,server]"
```

---

## 4. Local Infrastructure with Docker Compose

For persistent sessions, long-term memory, and background task management, `agentforge` includes a ready-to-use `docker-compose.yml` providing PostgreSQL with the `pgvector` extension and Redis.

### Starting Services

From the project root:

```bash
docker compose up -d
```

This launches:
- **PostgreSQL 16 with pgvector 0.6.0**: Port `5432`, database `agentforge`, user `agentforge`, password `agentforge`.
- **Redis 7**: Port `6379`.

### Running Database Migrations

Before using PostgreSQL for persistence or vector memory, apply the built-in database migrations:

```bash
# Migrate core tables (sessions, jobs, audit log)
python -m agentforge.storage.postgres migrate --dsn "postgresql://agentforge:agentforge@localhost:5432/agentforge"

# Migrate with pgvector memory support (e.g. 768 dimensions for nomic-embed-text)
python -m agentforge.storage.postgres migrate --dsn "postgresql://agentforge:agentforge@localhost:5432/agentforge" --dimensions 768
```

You can also run migrations directly in Python:

```python
from agentforge.storage.postgres import PostgresDatabase

db = await PostgresDatabase.connect("postgresql://agentforge:agentforge@localhost:5432/agentforge")
await db.migrate(dimensions=768)
```

---

## 5. Verifying the Installation

To verify that your installation is working correctly:

### 1. Test In-Memory Engine

Run the built-in quickstart script:

```bash
python examples/quickstart.py
```

If successful, you will see a simulated dialogue between the user and an agent using the offline `MockLlm`.

### 2. Run Test Suite (Dev Install)

If you installed `[dev]`:

```bash
pytest
```

> **Note on Service Tests**: Integration tests requiring live PostgreSQL or Redis are automatically skipped unless the environment variables `agentforge_TEST_POSTGRES_DSN` and `agentforge_TEST_REDIS_URL` are defined. For security, PostgreSQL tests require that the database name in the DSN contains `test` (e.g. `postgresql://.../agentforge_test`).

---

## 6. Troubleshooting Common Installation Issues

### `asyncpg` on Windows
`agentforge` uses `asyncpg` for PostgreSQL connectivity because it works natively with `asyncio` across Linux, macOS, and Windows. If you encounter C-compiler build errors during installation, ensure your Python installation matches your architecture (64-bit) or use pre-compiled wheels:
```bash
pip install --only-binary :all: asyncpg
```

### Missing C++ Build Tools for `sentence-transformers`
If installing `sentence-transformers` requests Microsoft C++ Build Tools on Windows, install `torch` first via official wheels or use `ollama` as your local embedding provider instead (`pip install -e ".[ollama]"`).
