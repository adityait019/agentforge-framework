# Getting Started with agentforge-framework

This guide gets you up and running with `agentforge-framework` in under 5 minutes. You will build, run, and interact with your first autonomous agent both offline (using `MockLlm`) and with live LLM providers.

---

## 1. Prerequisites

- **Python 3.12 or newer**
- A virtual environment tool (`venv` or `uv`)
- Optional: An API key for Azure OpenAI, Google Gemini, or OpenAI

---

## 2. Installation

Create a virtual environment and install the core framework:

```bash
# Create virtual environment
python3.12 -m venv .venv

# Activate on Linux/macOS:
source .venv/bin/activate

# Activate on Windows (PowerShell):
.venv\Scripts\Activate.ps1

# Install core framework
pip install -e .
```

For more installation options (Postgres, Redis, server dependencies), see the [Installation Guide](installation.md).

---

## 3. Your First Agent in 60 Seconds (Offline)

You don't need an API key or an internet connection to start developing. `agentforge` provides `MockLlm`, which returns deterministic text and simulated tool calls.

Create a file named `first_agent.py`:

```python
"""first_agent.py: Minimal offline agent demonstration."""
from agentforge import Agent, MockLlm, tool

# 1. Define a tool using the @tool decorator
@tool
def get_weather(city: str) -> str:
    """Get the current weather for a city.

    Args:
        city: Name of the city (e.g., London, Tokyo).
    """
    return f"The weather in {city} is sunny and 22°C."

# 2. Configure a MockLlm that simulates a tool call followed by a final answer
mock_model = MockLlm([
    # Step 1: Model requests the get_weather tool
    MockLlm.tool_call("get_weather", {"city": "Paris"}),
    # Step 2: Model uses the tool result to formulate a response
    "The weather in Paris is currently sunny and 22°C!",
])

# 3. Instantiate the agent
agent = Agent(
    model=mock_model,
    name="weather_assistant",
    instruction="You are a helpful weather assistant.",
    tools=[get_weather],
)

# 4. Run synchronously for scripts
if __name__ == "__main__":
    result = agent.run_sync("What is the weather in Paris?")
    print("Agent Response:")
    print(result.text)
```

Run the script:

```bash
python first_agent.py
```

### Expected Output

```
Agent Response:
The weather in Paris is currently sunny and 22°C!
```

---

## 4. Understanding What Happened

Under the hood, `agentforge` executed the standard **ReAct (Reason + Act)** loop:

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Runner
    participant Agent
    participant MockLlm
    participant Tool as get_weather

    User->>Runner: run_sync("What is the weather in Paris?")
    Runner->>Agent: run_async(ctx)
    Agent->>MockLlm: generate(request)
    MockLlm-->>Agent: ToolCall(get_weather, {"city": "Paris"})
    Agent->>Tool: execute(city="Paris")
    Tool-->>Agent: "The weather in Paris is sunny and 22°C."
    Agent->>MockLlm: generate(request with tool result)
    MockLlm-->>Agent: "The weather in Paris is currently sunny and 22°C!"
    Agent-->>Runner: Event(kind=MESSAGE, is_final=True)
    Runner-->>User: RunResult(text="...")
```

---

## 5. Running with a Real LLM

When you are ready to connect to a real model, `agentforge` provides direct native HTTP adapters (`CustomLlm`) for **Azure OpenAI**, **Google Gemini**, and **OpenAI**. There is **no LiteLLM or heavy SDK dependency**; all requests run directly over lightweight `httpx`.

### Option A: Azure OpenAI or Gemini via `.env` (Automated Loader)

`agentforge` features native adapters via `CustomLlm` and `LlmSettings` that require no third-party wrappers.

Create a `.env` file:

```env
# For Azure OpenAI
LLM_PROVIDER=azure
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
AZURE_OPENAI_API_KEY=your-azure-api-key
AZURE_OPENAI_DEPLOYMENT=gpt-4o-mini
AZURE_OPENAI_API_VERSION=2024-08-01-preview

# OR for Google Gemini:
# LLM_PROVIDER=gemini
# GEMINI_API_KEY=your-gemini-api-key
# GEMINI_MODEL=gemini-2.5-flash-lite
```

Write your agent script:

```python
"""live_agent.py: Agent powered by Azure OpenAI or Gemini."""
import asyncio
from dotenv import load_dotenv
from agentforge import Agent, load_llm_config, tool

load_dotenv()

@tool
def calculate_vat(amount: float, rate_percent: float = 20.0) -> dict:
    """Calculate VAT and total price.

    Args:
        amount: Net amount before tax.
        rate_percent: Tax percentage (default: 20.0).
    """
    tax = amount * (rate_percent / 100.0)
    return {"net": amount, "tax": round(tax, 2), "total": round(amount + tax, 2)}

async def main():
    # Automatically loads settings from environment/.env
    model_config = load_llm_config()

    agent = Agent(
        model=model_config,
        name="finance_bot",
        instruction="Help users calculate invoice taxes accurately.",
        tools=[calculate_vat],
    )

    result = await agent.run("Calculate the VAT on a £450 purchase at 20%.")
    print(result.text)

if __name__ == "__main__":
    asyncio.run(main())
```

### Option B: Manual Provider Configuration (`LlmConfig`)

You can also configure models programmatically using declarative `LlmConfig`:

```python
from agentforge import Agent, LlmConfig, tool

# Direct HTTP adapter for OpenAI (or use provider="custom_azure", "custom_gemini")
model = LlmConfig(
    model="gpt-4o-mini",
    provider="custom_openai",
    api_key_env="OPENAI_API_KEY",  # Variable NAME only, never the secret itself
    temperature=0.2,
)

agent = Agent(
    model=model,
    name="general_assistant",
    instruction="Provide concise answers.",
)
```

---

## 6. Multi-Turn Conversations with Sessions

Every turn in `agentforge` belongs to a session. Re-using `session_id` preserves conversation history across turns:

```python
import asyncio
from agentforge import Agent, MockLlm

async def main():
    agent = Agent(
        model=MockLlm(["Nice to meet you, Alice!", "Your name is Alice."]),
        name="greeter",
    )

    # Turn 1: Introduce user
    turn1 = await agent.run("My name is Alice.")
    print("Turn 1:", turn1.text)

    # Turn 2: Continue same conversation
    turn2 = await agent.run("What is my name?", session_id=turn1.session_id)
    print("Turn 2:", turn2.text)

asyncio.run(main())
```

---

## 7. Streaming Live Events

Instead of waiting for the full reply, stream events in real time as they are generated:

```python
import asyncio
from agentforge import Agent, MockLlm, EventKind

async def main():
    agent = Agent(model=MockLlm(["Streaming response..."]), name="streamer")

    async for event in agent.run_stream("Tell me a story"):
        if event.kind == EventKind.TOOL_CALL:
            print(f"-> Calling tool: {event.data}")
        elif event.kind == EventKind.MESSAGE and event.author != "user":
            print(f"Assistant: {event.text}")

asyncio.run(main())
```

---

## Next Steps

Now that you have your first agent running:

1. **[Architecture Overview](architecture-overview.md)**: Learn how `agentforge` manages state, concurrency, and event streams.
2. **[Tools & Tasks](tools.md)**: Explore parameter schemas, `@task` retries, and asynchronous background jobs.
3. **[Human in the Loop](core-concepts.md#human-in-the-loop-hitl)**: Learn how to pause execution for approvals and ask humans clarifying questions.
4. **[Multi-Agent Orchestration](orchestration.md)**: Build agent teams using `as_tool` and workflow graphs.
