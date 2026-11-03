# Example: Custom Tool

This example demonstrates how to create advanced synchronous and asynchronous tools with argument validation, session state persistence, and retry policies.

---

## 1. Complete Code

Save this code as `custom_tools_demo.py`:

```python
"""custom_tools_demo.py: Advanced sync, async, and task tools."""
import asyncio
from agentforge import Agent, MockLlm, ToolContext, task, tool

# 1. Synchronous tool with parameter validation and Pydantic-compatible returns
@tool
def validate_discount_code(code: str, order_subtotal: float) -> dict:
    """Check whether a promo code is valid for an order amount.

    Args:
        code: Promo code string (e.g. SAVE10, SUMMER20).
        order_subtotal: Order value before discounts.
    """
    clean_code = code.strip().upper()
    if clean_code == "SAVE10" and order_subtotal >= 50.0:
        discount = round(order_subtotal * 0.10, 2)
        return {"valid": True, "discount_amount": discount, "code": clean_code}
    return {"valid": False, "discount_amount": 0.0, "reason": "Code invalid or minimum $50 not met."}

# 2. Asynchronous tool with ToolContext modifying session state
@tool
async def apply_coupon_to_session(code: str, discount: float, ctx: ToolContext) -> str:
    """Record an applied coupon in the customer's active session state.

    Args:
        code: The coupon code that was validated.
        discount: The calculated discount amount.
    """
    # Mutate session state
    ctx.session.state["applied_coupon"] = code
    ctx.session.state["discount_total"] = discount
    return f"Coupon {code} recorded in session. Total discount: ${discount}."

# 3. Enterprise TaskTool with retries and exponential backoff
@task(
    idempotent=True,
    retries=2,
    retry_delay_sec=0.2,
    retry_backoff=2.0,
    timeout_sec=5.0,
)
async def fetch_customer_loyalty_points(customer_id: str) -> dict:
    """Fetch customer loyalty points from external CRM.

    Args:
        customer_id: Customer ID (e.g. C-101).
    """
    # Simulate network call
    await asyncio.sleep(0.05)
    return {"customer_id": customer_id, "points": 450, "tier": "Gold"}

# 4. Agent setup with MockLlm
mock_llm = MockLlm([
    # Step 1: Validate discount
    MockLlm.tool_call("validate_discount_code", {"code": "SAVE10", "order_subtotal": 80.0}),
    # Step 2: Apply discount to session state
    MockLlm.tool_call("apply_coupon_to_session", {"code": "SAVE10", "discount": 8.0}),
    # Step 3: Fetch loyalty tier
    MockLlm.tool_call("fetch_customer_loyalty_points", {"customer_id": "C-101"}),
    # Step 4: Final user reply
    "Coupon SAVE10 applied! You saved $8.00. As a Gold tier member, you have 450 points available.",
])

agent = Agent(
    model=mock_llm,
    name="checkout_assistant",
    tools=[validate_discount_code, apply_coupon_to_session, fetch_customer_loyalty_points],
)

async def main():
    result = await agent.run("Can I use code SAVE10 on my $80 order? My ID is C-101.")
    print("Agent Response:")
    print(result.text)

if __name__ == "__main__":
    asyncio.run(main())
```

---

## 2. Code Explanation

1. **`ToolContext` Injection**: The `apply_coupon_to_session` function accepts `ctx: ToolContext`. The runner automatically injects this context at execution time; it is excluded from the JSON schema exposed to the LLM.
2. **Session State Durability**: When `ctx.session.state` is mutated, the active session service persists the new state dictionary along with the turn's events.
3. **`@task` Reliability Primitives**: `fetch_customer_loyalty_points` specifies `idempotent=True` and `retries=2`. If a network timeout occurs, `TaskExecutor` retries with exponential backoff (0.2s, 0.4s) before reporting an error back to the model.

---

## 3. Expected Output

```
Agent Response:
Coupon SAVE10 applied! You saved $8.00. As a Gold tier member, you have 450 points available.
```

---

## 4. Common Mistakes

- **Modifying ToolContext Parameter Name**: Always name the parameter `ctx` or `tool_context`. Using other names will cause the schema generator to treat it as an argument required from the LLM.
- **Retrying Non-Idempotent Operations**: Setting `retries=3` on an operation like `charge_card()` without `idempotent=True` will raise `ToolDefinitionError` at startup to prevent double-charging.
- **Returning Non-Serializable Objects**: Tools must return JSON-serializable types (`str`, `dict`, `list`, `int`, `float`, `bool`, `pydantic.BaseModel`, or `@dataclass`). Returning database connection handles or sockets will cause serialization errors.

---

## 5. Production Recommendations

1. **Keep Tool Responses Compact**: Models read tool outputs into their context window. Return only the fields necessary for the model to answer the query rather than raw multi-megabyte database dumps.
2. **Explicit Per-Tool Timeouts**: Always specify `timeout_sec` on `@task` functions to prevent slow external dependencies from blocking agent turns.
