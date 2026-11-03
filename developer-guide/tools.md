# Tools & Tasks

`agentforge-framework` provides a unified tool model that bridges standard Python callables, enterprise `@task` pipelines, and asynchronous background jobs.

---

## 1. Defining Standard Tools with `@tool`

The `@tool` decorator converts any synchronous or asynchronous Python callable into a `FunctionTool`. The framework automatically inspects type annotations and Google-style docstrings to generate OpenAPI-compatible JSON schemas for the model.

```python
from agentforge import tool

@tool
def calculate_compound_interest(principal: float, rate_percent: float, years: int) -> dict:
    """Calculate compound interest over a number of years.

    Args:
        principal: Initial invested amount in dollars.
        rate_percent: Annual interest rate percentage (e.g. 5.5 for 5.5%).
        years: Number of years to compound.
    """
    total = principal * ((1 + (rate_percent / 100.0)) ** years)
    interest_earned = total - principal
    return {
        "principal": principal,
        "total_value": round(total, 2),
        "interest_earned": round(interest_earned, 2),
    }
```

### Docstring Requirements

`agentforge` parses Google-style docstrings:
1. The **first paragraph** becomes the tool description shown to the LLM.
2. The **`Args:`** (or `Parameters:`) section provides descriptions for each parameter.
3. Parameter types in schemas are derived from **Python type hints**, not the docstring text.

---

## 2. Accessing Session State with `ToolContext`

If your tool needs to read or modify session state, access the current user ID, or emit custom events, add a parameter named `ctx` (or `tool_context`) typed as `ToolContext`.

The framework injects `ToolContext` automatically; the LLM never sees `ctx` in the generated schema:

```python
from agentforge import tool, ToolContext

@tool
def remember_cart_item(item_id: str, quantity: int, ctx: ToolContext) -> str:
    """Add an item to the current customer's shopping cart.

    Args:
        item_id: The product SKU or ID.
        quantity: Number of units to add.
    """
    # Read or initialize session state
    cart = ctx.session.state.setdefault("cart", {})
    cart[item_id] = cart.get(item_id, 0) + quantity
    
    # State changes are automatically persisted to the session store
    return f"Cart updated: {quantity}x {item_id} added. Total items: {sum(cart.values())}"
```

### Available Properties on `ToolContext`:
- `ctx.session`: Current `Session` object, including `ctx.session.state` and `ctx.session.id`.
- `ctx.user_id`: Authenticated user ID.
- `ctx.app_name`: Application namespace.
- `ctx.session_service`: Active session storage backend.
- `ctx.emit(event)`: Emit a custom event into the live stream (thread-safe for sync tools).

---

## 3. Production Tasks with `@task`

The `@task` decorator extends tools with enterprise reliability primitives:

```python
from agentforge import task

@task(
    idempotent=True,              # Safe to retry without unintended side effects
    retries=3,                    # Retry up to 3 times on failure
    retry_delay_sec=1.0,          # Initial backoff delay
    retry_backoff=2.0,            # Exponential backoff factor (1s, 2s, 4s)
    timeout_sec=10.0,             # Per-attempt execution timeout
)
async def query_warehouse_inventory(sku: str) -> dict:
    """Check stock levels in the primary warehouse.

    Args:
        sku: Product SKU identifier.
    """
    # Flaky external API call
    return {"sku": sku, "in_stock": True, "quantity": 42}
```

### Key Differences: `@tool` vs. `@task`

| Feature | `@tool` | `@task` |
|---|---|---|
| **Primary Use** | Fast calculations, local queries | Network calls, mutations, long jobs |
| **SEL Metadata** | None | Full SEL task specification |
| **Retries** | Manual | Exponential backoff (requires `idempotent=True`) |
| **Timeouts** | Agent-level | Per-task attempt timeout |
| **Schema Generation** | In-memory only | Exports input/output JSON schemas to disk |
| **Background Execution**| Inline only | Automatic queuing when `estimated_duration_sec > 60` |

---

## 4. Asynchronous Background Jobs

Tasks that run for an extended duration can be flagged for background execution:

```python
@task(
    estimated_duration_sec=120,   # > 60 seconds automatically sets is_async=True
    idempotent=True,
)
async def build_sales_report(quarter: str, year: int) -> dict:
    """Compile a quarterly sales report.

    Args:
        quarter: Quarter string (Q1, Q2, Q3, Q4).
        year: Calendar year (e.g. 2026).
    """
    # Heavy computation...
    return {"quarter": quarter, "year": year, "status": "completed"}
```

### How Background Execution Works:
1. When the model calls `build_sales_report`, the agent does not block.
2. The agent immediately returns a `job_id` string to the LLM (e.g., `"Job job_abc123 started in the background"`).
3. The model receives built-in management tools:
   - `get_task_status(job_id)`: Inspect status (`queued`, `running`, `succeeded`, `failed`).
   - `cancel_task(job_id)`: Abort the task if still active.
4. The user can continue the conversation while the job executes in the background.

```mermaid
sequenceDiagram
    autonumber
    User->>Agent: "Generate the Q3 sales report"
    Agent->>Model: generate()
    Model-->>Agent: Call build_sales_report(quarter="Q3", year=2026)
    Agent->>TaskManager: enqueue_job(task, args)
    TaskManager-->>Agent: Job(id="job_99")
    Agent-->>Model: "Job job_99 started in background"
    Model-->>Agent: "I have started your Q3 report (ID: job_99). Feel free to ask other questions while it finishes!"
    Agent-->>User: Final reply
    
    Note over TaskManager: Background worker finishes job_99
```

---

## 5. Exporting Task Schemas

When using `@task`, you can write standalone JSON Schema files for CI/CD or documentation:

```python
from pathlib import Path

# Writes schemas/query_warehouse_inventory_input.json and _output.json
query_warehouse_inventory.write_schemas(Path("./schemas"))
```

---

## 6. Common Pitfalls & Best Practices

1. **Retries Require Idempotence**: `retries > 0` without `idempotent=True` raises `ToolDefinitionError` at startup. Retrying non-idempotent operations (such as credit card charges) can cause duplicate transactions.
2. **Sync vs Async Cancellation**: Python cannot terminate a synchronous tool that is running inside a worker thread. For operations that must abort strictly on timeout, implement them as `async def`.
3. **Reserved Names**: The following tool names are reserved for built-in framework systems and cannot be used:
   - `get_task_status`, `cancel_task`, `ask_human`, `load_skill`, `read_skill_file`, `save_memory`, `search_memory`, `forget_memory`.
