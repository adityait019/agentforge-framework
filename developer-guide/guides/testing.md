# How-To: Testing Agents & Workflows

This guide explains how to write fast, reliable unit and integration tests for `agentforge-framework` applications using `pytest` and `pytest-asyncio`.

---

## 1. Test Environment Setup

Install development dependencies:

```bash
pip install -e ".[dev]"
```

`pyproject.toml` is pre-configured with:
```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

---

## 2. Unit Testing Tools Directly

Because `@tool` and `@task` wrap standard Python callables, you can test their core logic directly without running an LLM loop:

```python
import pytest
from my_module import calculate_vat

def test_calculate_vat_basic():
    # Calling the decorated tool directly executes the underlying function
    result = calculate_vat(amount=100.0, rate_percent=20.0)
    assert result == {"net": 100.0, "tax": 20.0, "total": 120.0}

def test_calculate_vat_negative_amount():
    with pytest.raises(ValueError):
        calculate_vat(amount=-50.0)
```

---

## 3. Testing Agents with `MockLlm`

Use `MockLlm` to test complete multi-turn conversations and tool dispatch deterministically:

```python
import pytest
from agentforge import Agent, MockLlm, tool

@tool
def lookup_zip(city: str) -> str:
    """Lookup zip code."""
    return "94102" if city.lower() == "san francisco" else "00000"

@pytest.mark.asyncio
async def test_agent_tool_dispatch():
    mock_model = MockLlm([
        # Turn 1: Model requests tool call
        MockLlm.tool_call("lookup_zip", {"city": "San Francisco"}),
        # Turn 2: Model replies using tool output
        "The zip code for San Francisco is 94102.",
    ])

    agent = Agent(
        model=mock_model,
        name="zip_bot",
        tools=[lookup_zip],
    )

    result = await agent.run("What is the zip code for San Francisco?")
    
    assert result.text == "The zip code for San Francisco is 94102."
    assert len(result.events) >= 3  # USER message, TOOL_CALL, TOOL_RESULT, final MESSAGE
```

---

## 4. Testing Human-in-the-Loop (HITL) Gates

`agentforge.hitl` provides pre-built test handlers: `auto_approve` and `auto_deny`:

```python
import pytest
from agentforge import Agent, MockLlm, auto_approve, auto_deny, tool

@tool(requires_human_approval=True)
def delete_record(record_id: str) -> str:
    """Delete a record."""
    return f"Record {record_id} deleted."

@pytest.mark.asyncio
async def test_gated_tool_approved():
    mock_model = MockLlm([
        MockLlm.tool_call("delete_record", {"record_id": "REC-99"}),
        "Record has been deleted.",
    ])

    agent = Agent(
        model=mock_model,
        name="cleanup_bot",
        tools=[delete_record],
        approval_handler=auto_approve,  # Automatically simulates human clicking 'Approve'
    )

    result = await agent.run("Delete record REC-99")
    assert "Record has been deleted." in result.text

@pytest.mark.asyncio
async def test_gated_tool_denied():
    mock_model = MockLlm([
        MockLlm.tool_call("delete_record", {"record_id": "REC-99"}),
        "I could not delete the record because approval was denied.",
    ])

    agent = Agent(
        model=mock_model,
        name="cleanup_bot",
        tools=[delete_record],
        approval_handler=auto_deny,  # Automatically simulates human clicking 'Deny'
    )

    result = await agent.run("Delete record REC-99")
    assert "approval was denied" in result.text
```

---

## 5. Testing Deterministic Workflows

```python
import pytest
from agentforge.agents.workflow import SequentialAgent
from agentforge import Agent, MockLlm

@pytest.mark.asyncio
async def test_sequential_pipeline():
    step1_agent = Agent(model=MockLlm(["RAW DATA EXTRACTED"]), name="step1")
    step2_agent = Agent(model=MockLlm(["FORMATTED: RAW DATA EXTRACTED"]), name="step2")

    pipeline = SequentialAgent(
        name="pipeline",
        agents=[step1_agent, step2_agent],
    )

    result = await pipeline.run("Input payload")
    assert result.text == "FORMATTED: RAW DATA EXTRACTED"
```

---

## 6. Integration Testing against Real Storage

Integration tests for PostgreSQL and Redis require live test instances. Define the test variables before running `pytest`:

```bash
export agentforge_TEST_POSTGRES_DSN="postgresql://agentforge:agentforge@localhost:5432/agentforge_test"
export agentforge_TEST_REDIS_URL="redis://localhost:6379/0"

pytest tests/test_persistence_e2e.py
```

> **Safety Invariant**: The test suite drops `agentforge_*` tables between runs. The PostgreSQL tests **refuse to run** unless the database name in the DSN explicitly contains `"test"`.

---

## 7. Declarative Benchmarking with `agentforge-evals`

Beyond unit tests, `agentforge` includes a full declarative evaluation platform for benchmark datasets, semantic grading, safety verification, and CI/CD release gating:

```bash
# Validate benchmark datasets:
agentforge-evals validate evals/datasets/

# Run benchmark suites:
agentforge-evals run --suite evals/datasets/ --json-out report.json

# Check for regressions against a baseline:
agentforge-evals compare baseline.json report.json --threshold 0.03

# Replay and forensically inspect a recorded trace:
agentforge-evals replay report.json --case-id hitl-payment-approval-granted
```

See the complete [Evaluation Platform Guide](../evaluations.md) for details on writing benchmark datasets, configuring graders, and enforcing hard safety rules.
