"""Offline Developer Web UI demo using MockLlm and pause_for_human HITL.

Launch in the browser with:
    agentforge dev examples/devui_demo.py

Or run directly as a smoke script:
    python examples/devui_demo.py
"""

from __future__ import annotations

import asyncio

from agentforge import Agent, MockLlm, Runner, pause_for_human, tool, tool_call
from agentforge.models.base import LlmRequest, Message
from agentforge.sessions import InMemorySessionService


@tool
def lookup_order(order_id: str) -> dict[str, str]:
    """Look up order status.

    Args:
        order_id: The order identifier, e.g. A-100.
    """
    return {"order_id": order_id, "status": "shipped", "eta": "2 days"}


@tool(requires_human_approval=True)
def issue_refund(order_id: str, amount: float) -> dict[str, object]:
    """Issue a customer refund (requires human approval).

    Args:
        order_id: The order identifier, e.g. A-101.
        amount: Refund amount in USD.
    """
    return {"order_id": order_id, "refunded_usd": amount, "status": "approved"}


def _demo_policy(request: LlmRequest) -> str | Message:
    last = request.messages[-1]
    if last.role == "tool":
        return f"Completed! Details: {last.content}"
    text = (last.content or "").lower()
    if "refund" in text:
        return tool_call("issue_refund", order_id="A-101", amount=42.5)
    if "order" in text or "a-" in text:
        return tool_call("lookup_order", order_id="A-100")
    return "Hello! Try asking me to look up order A-100 or issue a refund on A-101."


root_agent = Agent(
    model=MockLlm([_demo_policy] * 200),
    name="devui_demo_assistant",
    description="Offline demo assistant for testing Playground, HITL, and Trace Viewer.",
    instruction="Help the user check order status and process approved refunds.",
    tools=[lookup_order, issue_refund],
    approval_handler=pause_for_human,
)


async def _smoke() -> None:
    runner = Runner(root_agent, session_service=InMemorySessionService(), validate_config=False)
    r1 = await runner.run("Where is order A-100?")
    print(f"Order turn: {r1.text}")
    paused = await runner.run("Please refund order A-101", session_id=r1.session_id)
    print(f"Refund paused={paused.interrupted} pending={len(paused.pending)}")
    resumed = await runner.resume({paused.pending[0].id: True}, session_id=r1.session_id)
    print(f"Refund resumed: {resumed.text}")
    print("Launch UI: agentforge dev examples/devui_demo.py")


if __name__ == "__main__":
    asyncio.run(_smoke())
