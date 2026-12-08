"""Run:  python examples/hitl_demo.py   (offline: scripted MockLlm and scripted "humans")

Four human-in-the-loop patterns:
  1. policy-gated approval, where the human EDITS the arguments
  2. the model asks the human a question (ask_human)
  3. pause the run, then resume it later from a "different process"
  4. waiting for an approval that arrives from elsewhere (a web UI)
"""

import asyncio

from agentforge import (
    Agent,
    ApprovalBroker,
    ApprovalDecision,
    InputResponse,
    MockLlm,
    Runner,
    tool,
    tool_call,
    tool_calls,
)
from agentforge.hitl import pause_for_human
from agentforge.sessions import InMemorySessionService

ledger: list[str] = []


@tool
def transfer(amount: float, to: str) -> str:
    """Transfer money to an account.

    Args:
        amount: Amount in rupees.
        to: Destination account.
    """
    ledger.append(f"{amount:,.0f} -> {to}")
    return f"transferred {amount:,.0f} to {to}"


def over_10k(name, args, ctx):
    """Only large transfers need a human."""
    return "transfers above 10,000 need sign-off" if args.get("amount", 0) > 10_000 else False


def agent_with(replies, **kw):
    return Agent(model=MockLlm(replies), name="treasury", tools=[transfer], approval_policy=over_10k, **kw)


async def main() -> None:
    print("1. policy + edit")

    async def cautious_manager(req):
        print(f"   asked: {req.tool}({req.arguments}) because {req.reason}")
        return ApprovalDecision(
            approved=True, decided_by="meera", edited_arguments={"amount": 20_000, "to": req.arguments["to"]}
        )

    agent = agent_with(
        [
            tool_call("transfer", amount=50_000, to="ACME"),
            "ACME paid.",
            tool_call("transfer", amount=500, to="Canteen"),
            "Canteen paid.",
        ],
        approval_handler=cautious_manager,
    )
    await agent.run("pay ACME 50k")  # large: goes to the human, who lowers it
    await agent.run("pay canteen 500")  # small: the policy lets it through untouched
    print("   ledger:", ledger)

    print("\n2. the model asks a question")

    async def user_says(req):
        print(f"   agent asks: {req.question} {req.options}")
        return InputResponse(answer="Savings", answered_by="user")

    agent = Agent(
        model=MockLlm(
            [
                tool_call("ask_human", question="Which account?", options=["Savings", "Current"]),
                tool_call("transfer", amount=100, to="Savings"),
                "Moved 100 to Savings.",
            ]
        ),
        name="treasury",
        tools=[transfer],
        input_handler=user_says,
    )
    print("  ", (await agent.run("move 100 to my account")).text)

    print("\n3. pause now, resume later (new process, same session store)")
    store = InMemorySessionService()
    ledger.clear()

    first = Runner(
        agent_with(
            [
                tool_calls(
                    ("transfer", {"amount": 30_000, "to": "Vendor A"}),
                    ("transfer", {"amount": 40_000, "to": "Vendor B"}),
                )
            ],
            approval_handler=pause_for_human,
        ),
        session_service=store,
    )
    paused = await first.run("pay both vendors", user_id="amy", session_id="case-7")
    print(f"   interrupted={paused.interrupted}; waiting on:")
    for p in paused.pending:
        print(f"     {p.id[:8]}...  {p.summary}")

    # ...hours later, an approver opens the case in another process
    second = Runner(agent_with(["Vendor A paid; Vendor B was declined."]), session_service=store)
    a, b = paused.pending
    step = await second.resume({a.id: True}, session_id="case-7", user_id="amy")
    print(f"   after approving one: interrupted={step.interrupted}, still waiting on {len(step.pending)}")
    done = await second.resume(
        {b.id: ApprovalDecision(approved=False, reason="unknown payee")}, session_id="case-7", user_id="amy"
    )
    print("  ", done.text, "| ledger:", ledger)

    print("\n4. approval arriving from elsewhere while the run waits")
    broker = ApprovalBroker()
    ledger.clear()
    agent = agent_with(
        [tool_call("transfer", amount=75_000, to="Landlord"), "Rent paid."], approval_handler=broker
    )

    async def ui():  # stands in for a web UI / REST endpoint
        while not broker.pending():  # noqa: ASYNC110 - a real UI would be notified by the event stream
            await asyncio.sleep(0.01)
        req = broker.pending()[0]
        print(f"   [ui] approver sees: {req.tool}({req.arguments})")
        broker.resolve(req.id, True, decided_by="meera")

    events = []

    async def consume():
        async for e in agent.run_stream("pay rent"):
            events.append(e.kind.value)

    await asyncio.gather(consume(), ui())
    print("   events:", " > ".join(events), "| ledger:", ledger)


asyncio.run(main())
