# Example: Simple Agent

This example demonstrates how to build and execute a standalone conversational agent that performs unit conversions using `@tool` and `Agent`.

---

## 1. Complete Code

Save this code as `simple_converter.py`:

```python
"""simple_converter.py: Standalone unit conversion agent."""
import asyncio
from agentforge import Agent, MockLlm, tool

# 1. Define tools with proper type hints and Google-style docstrings
@tool
def convert_celsius_to_fahrenheit(celsius: float) -> dict:
    """Convert a temperature from Celsius to Fahrenheit.

    Args:
        celsius: Temperature in degrees Celsius.
    """
    fahrenheit = (celsius * 9.0 / 5.0) + 32.0
    return {"celsius": celsius, "fahrenheit": round(fahrenheit, 2)}

@tool
def convert_kilometers_to_miles(km: float) -> dict:
    """Convert a distance from kilometers to miles.

    Args:
        km: Distance in kilometers.
    """
    miles = km * 0.621371
    return {"kilometers": km, "miles": round(miles, 2)}

# 2. Build mock responses (replace with load_llm_config() for live LLMs)
mock_llm = MockLlm([
    # Turn 1: Model invokes the temperature conversion tool
    MockLlm.tool_call("convert_celsius_to_fahrenheit", {"celsius": 30.0}),
    # Turn 1 response:
    "30°C is equal to 86°F.",
    # Turn 2: Model invokes the distance conversion tool
    MockLlm.tool_call("convert_kilometers_to_miles", {"km": 10.0}),
    # Turn 2 response:
    "10 kilometers is approximately 6.21 miles.",
])

# 3. Create the agent
agent = Agent(
    model=mock_llm,
    name="converter_assistant",
    instruction="You are a precise unit conversion assistant. Always use tools to calculate conversions.",
    tools=[convert_celsius_to_fahrenheit, convert_kilometers_to_miles],
)

async def main():
    # Multi-turn dialogue: preserve session_id
    turn1 = await agent.run("Convert 30 degrees Celsius to Fahrenheit.")
    print("Turn 1 Response:")
    print(turn1.text)
    print()

    turn2 = await agent.run("Now convert 10 kilometers to miles.", session_id=turn1.session_id)
    print("Turn 2 Response:")
    print(turn2.text)

if __name__ == "__main__":
    asyncio.run(main())
```

---

## 2. Code Explanation

1. **Tool Definition**: Each tool is annotated with `@tool`. The Google-style `Args:` block specifies documentation for the model. The returned dictionary is automatically serialized to JSON for the model to inspect.
2. **Deterministic Testing**: `MockLlm` simulates the exact two-step tool invocation process: first the tool call, then the synthesis of the final answer.
3. **Multi-Turn Session Continuity**: Reusing `turn1.session_id` in `turn2` allows the agent to maintain the conversation context across user prompts.

---

## 3. Expected Output

```
Turn 1 Response:
30°C is equal to 86°F.

Turn 2 Response:
10 kilometers is approximately 6.21 miles.
```

---

## 4. Common Mistakes

- **Omitting Parameter Descriptions**: Defining `@tool def convert(celsius: float)` without docstrings prevents the LLM from understanding what the parameters represent, causing malformed calls.
- **Calling `run_sync` Inside Async Loops**: Running `agent.run_sync(...)` within an existing `asyncio` event loop (such as inside a FastAPI handler or Jupyter notebook) will raise `RuntimeError: This event loop is already running`. Always use `await agent.run(...)` inside async environments.
- **Forgetting `session_id`**: If you do not pass `session_id=turn1.session_id` on subsequent turns, a new session is created and previous conversation history is lost.

---

## 5. Production Recommendations

1. **Use Live Configuration**: Replace `MockLlm` with `load_llm_config()` from `agentforge` to connect to Azure OpenAI or Gemini using environment variables.
2. **Handle Exceptions**: Wrap `await agent.run(...)` in a `try...except AgentRunError` block to catch model timeouts or step limit overruns gracefully.
