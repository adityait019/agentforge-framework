# Configuration & Secrets Guide

`agentforge-framework` adheres to strict security and configuration hygiene:

1. **Configurations hold variable *names*, never raw secrets.**
2. **Missing configuration fails fast at startup**, preventing half-executed runs mid-conversation.
3. **Secrets are resolved via standard cloud and container hierarchy** (environment variables, file pointers, or Kubernetes/Docker secret volumes).

---

## 1. Multi-Path Secret Resolution

Whenever a component needs an API key or sensitive token (such as `LlmConfig.api_key_env="OPENAI_API_KEY"`), `agentforge` searches three locations in priority order:

```mermaid
flowchart TD
    Start([Resolve Secret: NAME]) --> CheckEnv{1. Is env var NAME set?}
    CheckEnv -->|Yes| ReturnEnv[Return value from env var]
    CheckEnv -->|No| CheckFileEnv{2. Is env var NAME_FILE set?}
    CheckFileEnv -->|Yes| ReadFileEnv[Read secret from file path]
    CheckFileEnv -->|No| CheckK8s{3. Does /run/secrets/NAME exist?}
    CheckK8s -->|Yes| ReadK8s[Read secret from container mount]
    CheckK8s -->|No| Error[Raise ConfigurationError]
```

1. **Direct Environment Variable**: `os.environ[NAME]`
2. **File Pointer Variable**: `os.environ[NAME + "_FILE"]` (e.g. `OPENAI_API_KEY_FILE=/secrets/api.txt`)
3. **Container Mount**: `/run/secrets/NAME` (standard Docker and Kubernetes secret volume mount)

This ensures seamless deployment across local workstations, Docker containers, and Kubernetes clusters without changing code.

---

## 2. LLM Configuration (`LlmConfig` & `LlmSettings`)

### Declarative Model Settings (`LlmConfig`)

`LlmConfig` defines the execution parameters for direct HTTP LLM providers. `agentforge` has **no LiteLLM dependency**, using lightweight `httpx` requests directly:

```python
from agentforge import LlmConfig

# Direct HTTP adapter for Azure OpenAI, Gemini, or OpenAI
config = LlmConfig(
    model="gpt-4o-mini",
    provider="custom_azure",         # "custom_azure" (default), "custom_gemini", "custom_openai"
    api_key_env="AZURE_OPENAI_API_KEY", # Variable NAME only!
    api_base="https://my-resource.openai.azure.com/",
    temperature=0.2,                 # Float between 0.0 and 2.0
    max_tokens=1000,                 # Maximum tokens in response
    timeout_sec=60.0,                # Per-request HTTP timeout
    extra={"api_version": "2024-08-01-preview"},
)
```

> **Zero LiteLLM Dependency**: Unlike other agent frameworks, `agentforge` does not require `litellm` or heavy vendor SDKs. Direct HTTP calls run over `httpx>=0.27`, ensuring minimal dependencies, fast startup times, and full control over payload formats.

### Native Environment Settings (`LlmSettings`)

`agentforge` includes a native `pydantic-settings` loader that automatically parses `.env` files and environment variables for Azure OpenAI and Google Gemini:

```python
from agentforge import load_llm_config

# Automatically loads and validates from environment or .env
model_config = load_llm_config()
```

#### Azure OpenAI Configuration Options

Set these in your `.env` or system environment:

```env
LLM_PROVIDER=azure
AZURE_OPENAI_ENDPOINT=https://my-resource.openai.azure.com/
AZURE_OPENAI_API_KEY=your-secret-api-key
AZURE_OPENAI_DEPLOYMENT=gpt-4o-mini
AZURE_OPENAI_API_VERSION=2024-08-01-preview
AZURE_OPENAI_EVAL_DEPLOYMENT=gpt-4o-eval   # Optional separate model for evals
```

#### Google Gemini Configuration Options

```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-2.5-flash-lite
GEMINI_API_BASE=https://generativelanguage.googleapis.com  # Optional custom base
```

---

## 3. SEL Metadata & Configuration Validation (`AgentSpec`)

To ensure microservice reliability, agents can declare their operational requirements using SEL (Standardized Extension Language) specifications:

```python
from agentforge import Agent, AgentIdentity, AgentSpec, Capabilities, Specialization
from agentforge.spec import Config

spec = AgentSpec(
    identity=AgentIdentity(
        agent_id="org.acme.billing.refund_assistant.v1",
        name="Billing Refund Assistant",
        description="Assists customers with invoice refunds and tracking.",
        agent_type="CustomerService",
    ),
    specialization=Specialization(primary="customer_support"),
    capabilities=Capabilities(
        languages=["Python"],
        frameworks=["fastapi"],
        platforms=["Linux", "Windows"],
    ),
    config=Config(
        env_vars=["LOG_LEVEL", "APP_ENV"],
        secrets=["DATABASE_PASSWORD", "OPENAI_API_KEY"],
        files=["./config/rules.json"],
    ),
)

agent = Agent(
    model=load_llm_config(),
    name="refund_bot",
    instruction="Handle refund requests.",
    spec=spec,
)
```

### Fail-Fast Startup Validation

The `Runner` automatically calls `agent.validate_config()` before processing its first turn:

```python
# Manually test configuration at system boot
check = agent.validate_config()

# If any variable, secret, or file is missing, ConfigurationError is raised:
# ConfigurationError: Agent 'refund_bot' missing required configuration:
#   - Environment variables: LOG_LEVEL
#   - Secrets: DATABASE_PASSWORD
```

### Exporting `agent_card.json`

You can publish the agent's complete specification (including automatically detected `@task` signatures and skill digests) to disk:

```python
agent.write_agent_card("agent_card.json")
```

---

## 4. Server Configuration (`ServerConfig`)

When deploying the agent via FastAPI, use `ServerConfig` to control operational limits:

```python
from agentforge.server import ServerConfig

config = ServerConfig(
    host="0.0.0.0",
    port=8000,
    max_concurrent_runs=100,         # Global semaphore across all users
    rate_limit_per_minute=120,       # Per-user IP/token rate limit
    shutdown_grace_sec=15.0,         # Grace period for in-flight requests during SIGTERM
    cors_origins=["https://myfrontend.com"],
)
```

---

## 5. Embedding Model Configuration (`EmbeddingConfig`)

Semantic memory relies on `EmbeddingConfig` to vectorize queries and stored facts:

| Provider | Configuration Example | Setup Requirements |
|---|---|---|
| **Ollama** (Local) | `EmbeddingConfig(provider="ollama", model="nomic-embed-text")` | `ollama pull nomic-embed-text` |
| **Sentence Transformers** | `EmbeddingConfig(provider="sentence-transformers", model="BAAI/bge-small-en-v1.5")` | `pip install sentence-transformers` |
| **LiteLLM** (Cloud) | `EmbeddingConfig(provider="litellm", model="openai/text-embedding-3-small", api_key_env="OPENAI_API_KEY")` | `OPENAI_API_KEY` env var |
| **Hash** (Offline) | `EmbeddingConfig(provider="hash")` | None (word-overlap for unit tests) |

```python
from agentforge import EmbeddingConfig

# Create embedder instance
embedder = EmbeddingConfig(
    provider="ollama",
    model="nomic-embed-text",
    query_prefix="search_query: ",
    document_prefix="search_document: ",
).build()
```
