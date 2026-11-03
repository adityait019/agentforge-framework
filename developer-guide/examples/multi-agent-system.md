# Example: Multi-Agent System

This example demonstrates how to build a multi-agent system where a primary triage orchestrator delegates tasks to specialized sub-agents using `as_tool`.

---

## 1. Complete Code

Save this code as `multi_agent_system.py`:

```python
"""multi_agent_system.py: Orchestrator delegating to specialized sub-agents."""
import asyncio
from agentforge import Agent, MockLlm, as_tool

# 1. Define Specialist Agent A: Code Reviewer
reviewer_llm = MockLlm([
    "Review complete: The function has no input validation for negative numbers and lacks type annotations.",
])
code_reviewer = Agent(
    model=reviewer_llm,
    name="code_reviewer",
    instruction="Analyze code snippets for bugs, edge cases, and performance issues.",
)

# 2. Define Specialist Agent B: Security Auditor
security_llm = MockLlm([
    "Security Review: Storing API keys in plain source code exposes credentials. Move them to environment variables.",
])
security_auditor = Agent(
    model=security_llm,
    name="security_auditor",
    instruction="Analyze code snippets for vulnerabilities, secrets leakage, and OWASP issues.",
)

# 3. Wrap specialists as tools for the orchestrator
reviewer_tool = as_tool(
    code_reviewer,
    description="Delegate code snippet to the code reviewer for syntax, performance, and bug analysis.",
)
security_tool = as_tool(
    security_auditor,
    description="Delegate code snippet to the security auditor to detect credential leaks and vulnerabilities.",
)

# 4. Define Orchestrator
orchestrator_llm = MockLlm([
    # Step 1: Orchestrator calls code_reviewer tool
    MockLlm.tool_call("code_reviewer", {"input": "def process(x): key = 'secret123'; return x * 2"}),
    # Step 2: Orchestrator calls security_auditor tool
    MockLlm.tool_call("security_auditor", {"input": "def process(x): key = 'secret123'; return x * 2"}),
    # Step 3: Orchestrator synthesizes findings
    (
        "Here is the consolidated review:\n\n"
        "1. Quality: Lacks input validation and typing.\n"
        "2. Security: Hardcoded API key detected ('secret123'); use environment variables instead."
    ),
])

orchestrator = Agent(
    model=orchestrator_llm,
    name="tech_lead",
    instruction="You are a tech lead. Coordinate code quality and security reviews, then synthesize the advice.",
    tools=[reviewer_tool, security_tool],
)

async def main():
    result = await orchestrator.run("Please review this code: def process(x): key = 'secret123'; return x * 2")
    print("Orchestrator Consolidated Output:")
    print(result.text)

if __name__ == "__main__":
    asyncio.run(main())
```

---

## 2. Code Explanation

1. **Sub-Agent Wrapping (`as_tool`)**: `as_tool(agent, description="...")` converts a `BaseAgent` into a standard `BaseTool`. The orchestrator LLM sees the sub-agent as a standard function that takes a string `input`.
2. **Session Namespacing**: Each call to a sub-agent executes in its own namespaced session (`parent_id:child:code_reviewer:1`). The internal reasoning of the code reviewer does not pollute the orchestrator's conversation context.
3. **Audit Trail**: The orchestrator's event stream emits `SUB_AGENT_CALL` before invoking each specialist and `SUB_AGENT_RESULT` when each specialist finishes.

---

## 3. Expected Output

```
Orchestrator Consolidated Output:
Here is the consolidated review:

1. Quality: Lacks input validation and typing.
2. Security: Hardcoded API key detected ('secret123'); use environment variables instead.
```

---

## 4. Common Mistakes

- **Vague Descriptions in `as_tool`**: The orchestrator relies entirely on the `description` parameter passed to `as_tool()` to decide when to delegate. If the description is ambiguous, the orchestrator may fail to call the specialist.
- **Assuming Two-Way State Sharing**: Passing `shared_state=True` to `as_tool()` seeds the child session with a copy of the parent state, but mutations in the child do not write back to the parent.
- **Circular Delegation**: Do not register Agent A as a tool for Agent B while also registering Agent B as a tool for Agent A, as this can trigger an infinite delegation loop if prompt guardrails fail.

---

## 5. Production Recommendations

1. **Enforce Approval on Sensitive Specialists**: If a sub-agent has the power to execute shell commands, deploy infrastructure, or write to production databases, set `as_tool(agent, requires_human_approval=True)`.
2. **Use Deterministic Workflows When Possible**: If the sequence of specialists is known ahead of time (e.g. Always run Lint $\to$ Security $\to$ Format), use `SequentialAgent` instead of an orchestrator LLM to save money and latency.
