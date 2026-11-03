# How-To: Registering Tools & Tasks

This guide explains how to write, type-annotate, document, and register tools and tasks in `agentforge-framework`.

---

## 1. Type Annotations & Schemas

`agentforge` uses Python 3.12+ type hints to automatically build OpenAPI-compliant JSON schemas for the LLM.

### Supported Parameter Types

| Type Annotation | JSON Schema Type | Description |
|---|---|---|
| `str` | `string` | Text string |
| `int` | `integer` | Integer number |
| `float` | `number` | Floating point number |
| `bool` | `boolean` | `true` or `false` |
| `list[str]` | `array` of `string` | List of items |
| `dict[str, Any]` | `object` | Key-value dictionary |
| `Literal["A", "B"]` | `string` with `enum` | Restricted choice |
| `str \| None` or `Optional[str]` | `nullable` | Optional argument |

### Example with Complex Types

```python
from enum import StrEnum
from typing import Literal
from agentforge import tool

class Priority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

@tool
def create_ticket(
    title: str,
    priority: Priority,
    tags: list[str],
    urgency: Literal[1, 2, 3] = 2,
    notify_email: str | None = None,
) -> dict:
    """Create a new service desk ticket.

    Args:
        title: Short summary of the issue.
        priority: Ticket severity level (low, medium, high).
        tags: Categorization labels (e.g. ['vpn', 'windows']).
        urgency: Numeric score from 1 to 3.
        notify_email: Optional email address to send CC notifications.
    """
    return {"id": "TICK-101", "title": title, "priority": priority.value}
```

---

## 2. Docstring Conventions (Google Style)

The docstring parser expects Google-style format:
1. **First Paragraph**: Summary description shown to the LLM.
2. **`Args:` Section**: Each parameter must follow `param_name: Description text`.
3. Indented lines continuation is supported for multi-line parameter descriptions.

> **Pitfall**: Do not write `@tool` functions without docstrings. If the LLM does not know what an argument means, it will hallucinate invalid values.

---

## 3. Class-Based Custom Tools (`BaseTool`)

If your tool requires state, client handles, or custom schema generation, subclass `BaseTool`:

```python
from agentforge.tools.base import BaseTool, ToolContext
from agentforge.models.base import ToolSpec

class DatabaseQueryTool(BaseTool):
    def __init__(self, db_client) -> None:
        super().__init__(
            name="execute_readonly_sql",
            description="Execute a SELECT SQL query against the read-replica database.",
        )
        self.db = db_client

    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=self.description,
            parameters={
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "SELECT query to run."}
                },
                "required": ["sql"],
            },
        )

    async def run(self, arguments: dict, ctx: ToolContext | None = None) -> str:
        sql = arguments["sql"]
        if not sql.strip().upper().startswith("SELECT"):
            return "Error: Only SELECT queries are permitted."
        return await self.db.query(sql)
```

---

## 4. Retries & Idempotence with `@task`

When registering tools that make external API calls, convert them to `@task` with retry policies:

```python
from agentforge import task

@task(
    idempotent=True,              # Required when retries > 0
    retries=3,                    # Up to 3 automatic retries
    retry_delay_sec=0.5,          # Initial backoff: 0.5s, 1.0s, 2.0s
    retry_backoff=2.0,
    retry_on=(TimeoutError, ConnectionError),  # Limit which errors retry
    timeout_sec=5.0,              # Per-attempt timeout limit
)
async def query_external_crm(customer_id: str) -> dict:
    """Query customer profile from Salesforce API.

    Args:
        customer_id: The CRM account ID.
    """
    # Flaky external call
    return {"id": customer_id, "status": "active"}
```
