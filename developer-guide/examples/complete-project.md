# Example: Complete Project

This guide walks through a production-grade, end-to-end customer support assistant inspired by the Domino's Assistant example (`examples/dominos_assistant.py` and `examples/dominos_server.py`). It brings together tools, tasks, human-in-the-loop policies, skills, memory, and FastAPI deployment.

---

## 1. Project Architecture

```mermaid
flowchart TD
    Client[REST / Web Browser Client] --> Server[FastAPI Server Layer]
    Server --> Runner[Runner with Session & Audit Log]
    Runner --> Agent[Agent: Domino's Assistant]
    
    subgraph Agent Capabilities
        Agent --> TaskMenu[@task: get_pizza_menu (retries=3)]
        Agent --> TaskOrder[@tool: place_order (updates session state)]
        Agent --> TaskRefund[@tool: issue_refund (HITL gated > $20)]
        Agent --> Skills[Skill: refund-policy on demand]
        Agent --> Memory[Memory: favorite crust, toppings]
    end
```

---

## 2. Complete Code

Save this code as `app.py`:

```python
"""app.py: Production pizza ordering assistant with FastAPI server."""
import asyncio
from pathlib import Path
from agentforge import (
    Agent,
    ApprovalBroker,
    ApprovalDecision,
    ApprovalRequest,
    EmbeddingConfig,
    InMemoryAuditLog,
    InMemoryMemory,
    InMemorySessionService,
    Runner,
    ToolContext,
    load_llm_config,
    pause_for_human,
    task,
    tool,
)
from agentforge.server import ApiKeyAuth, ServerConfig, create_app, serve_async

# --- 1. Tools and Tasks ---

@task(idempotent=True, retries=2, retry_delay_sec=0.2)
async def get_pizza_menu() -> dict:
    """Retrieve the current available pizza menu and prices."""
    return {
        "pizzas": [
            {"name": "Margherita", "price": 12.0, "toppings": ["cheese", "basil"]},
            {"name": "Pepperoni", "price": 15.0, "toppings": ["cheese", "pepperoni"]},
            {"name": "Veggie Feast", "price": 14.0, "toppings": ["peppers", "onions", "mushrooms"]},
        ]
    }

@tool
def place_order(pizza_name: str, quantity: int, ctx: ToolContext) -> dict:
    """Place a pizza order and update active session state.

    Args:
        pizza_name: Name of the pizza from the menu.
        quantity: Number of pizzas to order.
    """
    order_id = f"ORD-{len(ctx.session.state.get('orders', [])) + 101}"
    orders = ctx.session.state.setdefault("orders", [])
    order_data = {"order_id": order_id, "pizza": pizza_name, "quantity": quantity, "status": "baking"}
    orders.append(order_data)
    return {"success": True, "order": order_data}

@tool(requires_human_approval=True)
def issue_refund(order_id: str, amount: float) -> str:
    """Issue a monetary refund to the customer.

    Args:
        order_id: The order ID being refunded (e.g. ORD-101).
        amount: Dollar amount to refund.
    """
    return f"Refund of ${amount:.2f} processed successfully for {order_id}."

# --- 2. Dynamic Human-in-the-Loop Policy ---

def refund_policy(tool_name: str, args: dict, ctx: ToolContext) -> bool | str:
    """Gate refunds over $20 for human approval; allow smaller refunds automatically."""
    if tool_name == "issue_refund":
        amount = args.get("amount", 0.0)
        if amount > 20.0:
            return f"Refund amount ${amount:.2f} exceeds auto-approval limit ($20.00)."
    return False

# --- 3. Agent Assembly ---

def build_dominos_agent() -> Agent:
    embedder = EmbeddingConfig(provider="hash").build()
    memory = InMemoryMemory(embedder)

    agent = Agent(
        model=load_llm_config(),
        name="dominos_eva",
        instruction=(
            "You are Eva, a friendly assistant for Domino's. Help customers order pizza, "
            "check the menu, and handle complaints per company refund policy."
        ),
        tools=[get_pizza_menu, place_order, issue_refund],
        approval_handler=pause_for_human,  # Pauses turn for approvals without blocking server
        approval_policy=refund_policy,
        memory=memory,
        auto_recall=2,
    )
    return agent

# --- 4. Server Factory ---

def build_server_app():
    agent = build_dominos_agent()
    session_service = InMemorySessionService()
    audit_log = InMemoryAuditLog()

    runner = Runner(
        agent,
        app_name="dominos",
        session_service=session_service,
        audit_log=audit_log,
    )

    # API Key Authentication (keys must be >= 16 characters)
    auth = ApiKeyAuth({
        "admin-secret-key-12345": "manager:user,approver",
        "customer-secret-key-99": "alice:user",
    })

    app = create_app(
        runner,
        auth=auth,
        config=ServerConfig(rate_limit_per_minute=120),
    )
    return app

if __name__ == "__main__":
    app = build_server_app()
    print("Serving Domino's Pizza Assistant on http://127.0.0.1:8000...")
    asyncio.run(serve_async(app, host="127.0.0.1", port=8000))
```

---

## 3. Interacting with the Complete Server

### 1. Start Server
```bash
python app.py
```

### 2. Create a Session
```bash
curl -X POST http://127.0.0.1:8000/v1/sessions \
  -H "Authorization: Bearer customer-secret-key-99" \
  -H "Content-Type: application/json" \
  -d '{"session_id": "table-4"}'
```

### 3. Send Message to Order Pizza
```bash
curl -X POST http://127.0.0.1:8000/v1/sessions/table-4/messages \
  -H "Authorization: Bearer customer-secret-key-99" \
  -H "Content-Type: application/json" \
  -d '{"content": "I would like to order 2 Pepperoni pizzas please."}'
```

### 4. Trigger High-Value Refund (HITL Interruption)
```bash
curl -X POST http://127.0.0.1:8000/v1/sessions/table-4/messages \
  -H "Authorization: Bearer customer-secret-key-99" \
  -H "Content-Type: application/json" \
  -d '{"content": "My order arrived completely burned. Please refund $30.00 on ORD-101."}'
```

*Response*: The turn returns `interrupted: true` with a pending approval request ID because \$30 exceeds the \$20 auto-approval threshold.

### 5. Approver Reviews & Resumes Turn
The manager reviews pending approvals at `GET /v1/approvals` and resolves the request:

```bash
curl -X POST http://127.0.0.1:8000/v1/sessions/table-4/resume \
  -H "Authorization: Bearer admin-secret-key-12345" \
  -H "Content-Type: application/json" \
  -d '{"responses": {"req_xyz123": true}}'
```

*Result*: The refund tool executes, and the agent confirms the refund to the customer.

---

## 4. Production Recommendations

1. **Persistent Backends**: Replace `InMemorySessionService` and `InMemoryAuditLog` with `PostgresSessionService` and `PostgresAuditLog`.
2. **Graceful Shutdown**: Always pass `closers=[db.close]` to `create_app` so that database pools close cleanly when container hosts send `SIGTERM`.
