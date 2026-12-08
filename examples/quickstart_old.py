"""Run:  python examples/quickstart.py

Uses a real model if OPENAI_API_KEY is set (needs: pip install 'agentforge[litellm]'),
otherwise a scripted MockLlm so the whole loop works offline.
"""

import asyncio
import json
import os

from dotenv import load_dotenv

from agentforge import Agent, EventKind, LlmConfig, ToolContext, tool
from agentforge.runner import Runner
from agentforge.sessions import InMemorySessionService

load_dotenv(override=True)  # load .env file if present


@tool
def get_order_status(order_id: str, ctx: ToolContext) -> dict:
    """Look up the status of an order.

    Args:
        order_id: The order id, for example A-100.
    """
    ctx.state["last_order"] = order_id  # session state survives across turns
    return {"order_id": order_id, "status": "shipped", "eta_days": 2}


DEPLOYMENT_NAME = os.environ["DEPLOYMENT_NAME"]
AZURE_API_KEY = os.environ["AZURE_API_KEY"]
AZURE_API_BASE = os.environ["AZURE_API_BASE"]
AZURE_API_VERSION = os.environ["AZURE_API_VERSION"]
MODEL = f"azure/{DEPLOYMENT_NAME}"

# Configure for Azure OpenAI via LiteLLM
llm_config = LlmConfig(
    model=MODEL,
    api_key_env="AZURE_API_KEY",
    api_base=AZURE_API_BASE,
    temperature=0.2,
    extra={"api_version": AZURE_API_VERSION},
)


INSTRUCTION = """
You are a helpful assistant for domino's pizza orders. You can answer user questions and look up order status using the get_order_status tool.
You have access to the following tool:
- get_order_status(order_id: str) -> dict: Look up the status of an order
When you answer, be concise and helpful. If the user asks about an order, use the get_order_status tool to look up the order status and include it in your answer.


"""

root_agent = Agent(
    model=llm_config,
    name="Eva",
    description="A helpful assistant for user questions.",
    instruction=INSTRUCTION,
    tools=[get_order_status],
)


session = InMemorySessionService()
runner = Runner(agent=root_agent, app_name="dominos", session_service=session, validate_config=True)


def print_event(event):
    print("\n" + "=" * 65)
    print(f"EVENT TYPE : {event.kind.value}")
    print(f"AUTHOR     : {event.author}")
    print(f"EVENT ID   : {event.id}")
    print(f"FINAL      : {event.is_final}")

    if event.kind == EventKind.MESSAGE:
        print(f"AGENT MESSAGE:\n{event.text}")

    elif event.kind == EventKind.TOOL_CALL:
        print("AGENT REQUESTED TOOL CALL(S):")
        for call in event.message.tool_calls:
            print(f"  Tool name : {call.name}")
            print(f"  Arguments : {json.dumps(call.arguments, indent=2)}")
            print(f"  Call ID   : {call.id}")

    elif event.kind == EventKind.TOOL_RESULT:
        print(f"TOOL RESULT:\n{event.text}")
        if event.error:
            print(f"TOOL ERROR: {event.error}")

    elif event.kind == EventKind.ERROR:
        print(f"AGENT ERROR: {event.error}")

    if event.usage:
        print(f"TOKEN USAGE: {event.usage}")


async def main():
    print("Welcome to the Domino's Pizza Order Assistant!")
    print("Type 'exit' or 'quit' to end the session.\n")
    session_id = "abc_1234"
    while True:
        user_input = await asyncio.to_thread(input, "User: ")
        if user_input.lower() in ["exit", "quit"]:
            break
        async for event in runner.run_stream(user_input, session_id=session_id):
            print_event(event)


if __name__ == "__main__":
    asyncio.run(main())
