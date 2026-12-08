"""Run:  python examples/quickstart.py

Uses a real model if OPENAI_API_KEY is set (needs: pip install 'agentforge[litellm]'),
otherwise a scripted MockLlm so the whole loop works offline.
"""

import os

from agentforge import Agent, LlmConfig, MockLlm, ToolContext, tool, tool_call


@tool
def get_order_status(order_id: str, ctx: ToolContext) -> dict:
    """Look up the status of an order.

    Args:
        order_id: The order id, for example A-100.
    """
    ctx.state["last_order"] = order_id  # session state survives across turns
    return {"order_id": order_id, "status": "shipped", "eta_days": 2}


if os.environ.get("OPENAI_API_KEY"):
    llm_config = LlmConfig(model="openai/gpt-4o-mini", api_key_env="OPENAI_API_KEY", temperature=0.2)
else:
    llm_config = MockLlm([tool_call("get_order_status", order_id="A-100"), "Order A-100 has shipped."])

root_agent = Agent(
    model=llm_config,
    name="root_agent",
    description="A helpful assistant for user questions.",
    instruction="Answer user questions to the best of your knowledge. Use tools when useful.",
    tools=[get_order_status],
)

if __name__ == "__main__":
    result = root_agent.run_sync("Where is order A-100?")
    print(result.text)
    print(f"\n[{len(result.events)} events, {result.usage.total_tokens} tokens, session {result.session_id}]")
