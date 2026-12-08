"""Phase 7 offline demo — run with:   python examples/workflow_demo.py

Demonstrates all four workflow agents using MockLlm (no API key needed):

1. SequentialAgent – preprocess → enrich → summarise pipeline
2. ParallelAgent   – three analysts fan-out, outputs merged
3. LoopAgent       – iterative refiner runs until output says "DONE"
4. RouterAgent     – triage agent routes to billing or shipping specialist
5. Nested          – SequentialAgent inside a ParallelAgent
"""

import asyncio

from agentforge import (
    Agent,
    EventKind,
    MockLlm,
    Runner,
    tool_call,
)
from agentforge.agents.sub import as_tool
from agentforge.agents.workflow import LoopAgent, ParallelAgent, RouterAgent, SequentialAgent
from agentforge.sessions import InMemorySessionService

# -- helpers --------------------------------------------------------------------


def echo_agent(name: str, reply: str, description: str = "") -> Agent:
    return Agent(
        model=MockLlm([reply]),
        name=name,
        description=description or f"Replies: {reply!r}",
        instruction="",
    )


def banner(title: str) -> None:
    print(f"\n{'-' * 60}")
    print(f"  {title}")
    print("-" * 60)


async def run(agent, message: str, *, label: str) -> None:
    banner(label)
    svc = InMemorySessionService()
    runner = Runner(agent, session_service=svc, validate_config=False)
    result = await runner.run(message, user_id="demo")
    print(f"  Input : {message!r}")
    print(f"  Output: {result.text!r}")
    session = await svc.get_session(app_name="agentforge", user_id="demo", session_id=result.session_id)
    if session:
        sub_calls = [e for e in session.events if e.kind == EventKind.SUB_AGENT_CALL]
        sub_results = [e for e in session.events if e.kind == EventKind.SUB_AGENT_RESULT]
        print(f"  Audit : {len(sub_calls)} sub_agent_call(s), {len(sub_results)} sub_agent_result(s)")


# -- 1. SequentialAgent ---------------------------------------------------------


async def demo_sequential() -> None:
    preprocess = echo_agent("preprocess", "CLEANED: user request", "Clean the input.")
    enrich = echo_agent("enrich", "ENRICHED: CLEANED: user request", "Enrich with metadata.")
    summarise = echo_agent("summarise", "Summary: enriched and cleaned request.", "Summarise.")

    seq = SequentialAgent(
        name="etl_pipeline",
        agents=[preprocess, enrich, summarise],
        description="Three-stage ETL pipeline.",
    )
    await run(seq, "raw user input", label="1. SequentialAgent — ETL pipeline")


# -- 2. ParallelAgent -----------------------------------------------------------


async def demo_parallel() -> None:
    sentiment = echo_agent("sentiment", "Sentiment: positive", "Analyse sentiment.")
    topics = echo_agent("topics", "Topics: billing, refund", "Extract topics.")
    urgency = echo_agent("urgency", "Urgency: high", "Assess urgency.")

    par = ParallelAgent(
        name="enrichment_fan_out",
        agents=[sentiment, topics, urgency],
        description="Three-way document enrichment.",
        merge_fn=lambda outs: "\n".join(outs),
    )
    await run(par, "I urgently need a refund on my order!", label="2. ParallelAgent — fan-out enrichment")


# -- 3. LoopAgent ---------------------------------------------------------------


async def demo_loop() -> None:
    counter: dict[str, int] = {"n": 0}

    from agentforge.models.base import BaseLlm, LlmRequest, LlmResponse, Message, Usage

    class RefineLlm(BaseLlm):
        async def generate(self, request: LlmRequest) -> LlmResponse:
            counter["n"] += 1
            text = (
                "DONE: final refined output"
                if counter["n"] >= 3
                else f"Draft {counter['n']}: needs more work"
            )
            return LlmResponse(
                message=Message.assistant(text),
                usage=Usage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            )

    refiner = Agent(model=RefineLlm(), name="refiner", description="Iterative refiner.", instruction="")
    loop = LoopAgent(
        name="refinement_loop",
        agent=refiner,
        description="Keep refining until DONE.",
        stop_condition=lambda out, _i: "DONE" in out,
        max_iterations=10,
    )
    await run(loop, "initial draft", label=f"3. LoopAgent — iterative refinement (ran {counter['n']} times)")


# -- 4. RouterAgent -------------------------------------------------------------


async def demo_router() -> None:
    billing = echo_agent("billing", "Your refund has been processed.", "Handle billing and refunds.")
    shipping = echo_agent("shipping", "Your parcel is on the way.", "Handle shipping and tracking.")
    returns_ = echo_agent("returns", "Return label sent to your email.", "Handle returns and exchanges.")

    router = RouterAgent(
        name="triage",
        model=MockLlm(["billing"]),  # scripted to pick "billing"
        agents=[billing, shipping, returns_],
        description="Route to billing, shipping, or returns.",
        default_agent=shipping,
    )
    await run(router, "I need a refund on order A-101", label="4. RouterAgent — triage to specialist")


# -- 5. Nested: SequentialAgent inside ParallelAgent ---------------------------


async def demo_nested() -> None:
    # Path A: two sequential steps
    clean = echo_agent("cleaner", "CLEAN TEXT", "Clean the input text.")
    classify = echo_agent("classifier", "CLASS: support", "Classify the text.")
    path_a = SequentialAgent(
        name="path_a",
        agents=[clean, classify],
        description="Clean then classify.",
    )

    # Path B: direct sentiment analysis
    path_b = echo_agent("sentiment", "SENTIMENT: negative", "Sentiment analysis.")

    par = ParallelAgent(
        name="dual_path",
        agents=[path_a, path_b],
        description="Two analysis paths in parallel.",
        merge_fn=lambda outs: " | ".join(outs),
    )
    await run(par, "I'm really unhappy with this service!", label="5. Nested — Sequential inside Parallel")


# -- 6. AgentTool inside an LLM Agent ------------------------------------------


async def demo_agent_tool() -> None:
    # A specialist the orchestrator can delegate to via a tool call.
    specialist = Agent(
        model=MockLlm(["The expert analysis is: everything looks fine."]),
        name="expert",
        description="A domain expert who provides detailed analysis.",
        instruction="Provide expert analysis.",
    )
    expert_tool = as_tool(specialist, description="Delegate to the domain expert for deep analysis.")

    orchestrator = Agent(
        model=MockLlm(
            [
                tool_call("expert", input="Please analyse the data for me."),
                "Based on the expert's analysis: everything looks fine.",
            ]
        ),
        name="orchestrator",
        description="Orchestrator that delegates to experts.",
        instruction="Use tools when needed.",
        tools=[expert_tool],
    )

    banner("6. AgentTool — LLM orchestrator delegates to a specialist")
    svc = InMemorySessionService()
    runner = Runner(orchestrator, session_service=svc, validate_config=False)
    result = await runner.run("Can you analyse the latest data?", user_id="demo")
    print("  Input : 'Can you analyse the latest data?'")
    print(f"  Output: {result.text!r}")
    session = await svc.get_session(app_name="agentforge", user_id="demo", session_id=result.session_id)
    if session:
        sub_calls = [e for e in session.events if e.kind == EventKind.SUB_AGENT_CALL]
        print(f"  Audit : {len(sub_calls)} sub_agent_call(s) in parent session")


# -- main -----------------------------------------------------------------------


async def main() -> None:
    print("agentforge Phase 7 — Sub-Agents & Workflow Agents Demo")
    print("(all offline, no API key required)")

    await demo_sequential()
    await demo_parallel()
    await demo_loop()
    await demo_router()
    await demo_nested()
    await demo_agent_tool()

    print("\nOK All demos completed successfully.\n")


if __name__ == "__main__":
    asyncio.run(main())
