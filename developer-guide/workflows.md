# Workflow Agents

In addition to autonomous ReAct agents, `agentforge-framework` provides four **deterministic workflow agents** in `agentforge.agents.workflow`:

1. **`SequentialAgent`**: Pipeline execution (chain of agents).
2. **`ParallelAgent`**: Concurrent fan-out execution.
3. **`LoopAgent`**: Iterative refinement loop.
4. **`RouterAgent`**: Lightweight intent-based triage.

All workflow agents extend `BaseAgent`. They produce the exact same `Event` stream as standard LLM agents and plug into `Runner`, sessions, FastAPI, and audit logging unchanged.

---

## Why Workflow Agents?

LLM-orchestrated agent loops can be non-deterministic, slow, and expensive when the sequence of tasks is already known. Workflow agents provide:

- **Zero LLM Routing Overhead**: Control flow in `SequentialAgent`, `ParallelAgent`, and `LoopAgent` is executed purely in Python code.
- **Isolated Sessions**: Every step runs in its own namespaced child session (`{parent}:child:{name}:{step}`).
- **Arbitrary Nesting**: Workflow agents are `BaseAgent` instances and can be nested (e.g. a `ParallelAgent` step inside a `SequentialAgent`).

---

## 1. `SequentialAgent` (Pipelines)

Runs sub-agents in series. The output text of step $N$ becomes the input prompt to step $N+1$.

```mermaid
flowchart LR
    Input([User Prompt]) --> Agent1[Step 1: Data Extractor]
    Agent1 -->|Cleaned Text| Agent2[Step 2: Sentiment Analyzer]
    Agent2 -->|Analysis| Agent3[Step 3: Executive Summarizer]
    Agent3 --> Output([Final Result])
```

### Code Example

```python
from agentforge.agents.workflow import SequentialAgent
from agentforge import Agent, load_llm_config

model = load_llm_config()

extractor = Agent(model=model, name="extractor", instruction="Extract key financial figures from raw text.")
analyzer = Agent(model=model, name="analyzer", instruction="Calculate profit margins and YoY growth rates.")
summarizer = Agent(model=model, name="summarizer", instruction="Format findings into a bulleted executive brief.")

pipeline = SequentialAgent(
    name="financial_pipeline",
    agents=[extractor, analyzer, summarizer],
    fail_fast=True,  # Default: abort immediately if any sub-agent fails
)

# Run with standard runner
result = pipeline.run_sync("Raw earnings call transcript for Acme Corp...")
print(result.text)
```

---

## 2. `ParallelAgent` (Concurrent Fan-Out)

Executes all sub-agents simultaneously using `asyncio.gather`. When all sub-agents finish, their text outputs are combined using a custom `merge_fn`.

```mermaid
flowchart TD
    Input([User Query]) --> FanOut{Fan Out}
    FanOut --> Sub1[Legal Reviewer]
    FanOut --> Sub2[Security Auditor]
    FanOut --> Sub3[Compliance Inspector]
    
    Sub1 --> Merge[merge_fn]
    Sub2 --> Merge
    Sub3 --> Merge
    Merge --> Output([Combined Audit Report])
```

### Code Example

```python
from agentforge.agents.workflow import ParallelAgent
from agentforge import Agent, load_llm_config

model = load_llm_config()

legal_agent = Agent(model=model, name="legal", instruction="Identify legal liabilities in the proposal.")
security_agent = Agent(model=model, name="security", instruction="Identify cybersecurity risks in the proposal.")
compliance_agent = Agent(model=model, name="compliance", instruction="Check GDPR and SOC2 compliance.")

def combine_reports(outputs: list[str]) -> str:
    sections = [
        "## Multi-Perspective Risk Review",
        "### 1. Legal Analysis\n" + outputs[0],
        "### 2. Cybersecurity Analysis\n" + outputs[1],
        "### 3. Compliance Analysis\n" + outputs[2],
    ]
    return "\n\n".join(sections)

multi_reviewer = ParallelAgent(
    name="risk_triage",
    agents=[legal_agent, security_agent, compliance_agent],
    merge_fn=combine_reports,
    fail_fast=True,  # If one fails, cancel siblings
)

result = multi_reviewer.run_sync("Architecture Proposal: Storing user tokens in local browser cookies...")
print(result.text)
```

---

## 3. `LoopAgent` (Iterative Refinement)

Executes a single sub-agent repeatedly until a `stop_condition` function returns `True` or `max_iterations` is reached.

```mermaid
flowchart TD
    Input([Draft Request]) --> ChildAgent[Critic / Refiner Agent]
    ChildAgent --> Eval{stop_condition(output, step) == True?}
    Eval -->|No & step < max| ChildAgent
    Eval -->|Yes or step == max| Done([Final Polished Output])
```

### Code Example

```python
from agentforge.agents.workflow import LoopAgent
from agentforge import Agent, load_llm_config

writer = Agent(
    model=load_llm_config(),
    name="code_refiner",
    instruction=(
        "Refine the provided Python code for readability and type safety. "
        "When completely optimized, end your response with '[PERFECT]'."
    ),
)

refiner_loop = LoopAgent(
    name="code_optimizer",
    agent=writer,
    stop_condition=lambda output, step: "[PERFECT]" in output or "def " in output,
    max_iterations=4,  # Safety cap against infinite loops
)

result = refiner_loop.run_sync("def calculate(x, y): return x + y")
print(result.text)
```

---

## 4. `RouterAgent` (Intent Triage)

Uses a single, lightweight LLM call to classify the user's intent based on sub-agent names and descriptions, then delegates execution to the chosen agent.

```mermaid
flowchart TD
    User([User Question]) --> Triage[RouterAgent - LLM Intent Classifier]
    Triage --> Choice{Triage Choice}
    Choice -->|Billing Intent| Billing[Billing Agent]
    Choice -->|Technical Intent| Tech[Technical Support Agent]
    Choice -->|Ambiguous| Fallback[Default Fallback Agent]
```

### Code Example

```python
from agentforge.agents.workflow import RouterAgent
from agentforge import Agent, load_llm_config

model = load_llm_config()

billing_agent = Agent(
    model=model,
    name="billing",
    description="Handles invoices, pricing plans, subscriptions, and refunds.",
    instruction="Resolve billing inquiries.",
)

technical_agent = Agent(
    model=model,
    name="tech_support",
    description="Handles API errors, SDK installation, bug reports, and server downtime.",
    instruction="Diagnose technical issues.",
)

router = RouterAgent(
    name="support_router",
    model=model,
    agents=[billing_agent, technical_agent],
    default_agent=technical_agent,  # Fallback if model classification is ambiguous
)

result = router.run_sync("How do I upgrade my team subscription to Enterprise?")
print(result.text)
```

---

## 5. Session Isolation & Audit Events

Every workflow step emits audit events into the parent stream:

1. **`SUB_AGENT_CALL`**: Emitted before child begins execution, containing child agent name, step index, input snippet, and `child_session_id`.
2. **`SUB_AGENT_RESULT`**: Emitted after child completes, recording event counts, status (`success` or `error`), and duration.

This guarantees complete traceability without cluttering the parent conversation history.
