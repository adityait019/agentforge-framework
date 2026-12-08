import asyncio

import pytest

from agentforge import (
    Agent,
    AgentRunError,
    ApprovalBroker,
    ApprovalDecision,
    ConfigurationError,
    EventKind,
    InputBroker,
    InputResponse,
    MockLlm,
    PendingRequestsError,
    Runner,
    UnknownRequestError,
    task,
    tool,
    tool_call,
    tool_calls,
)
from agentforge.hitl import DEFER, find_pending, pause_for_human
from agentforge.sessions import InMemorySessionService


def make(replies, tools=(), **kw):
    llm = MockLlm(replies)
    return Agent(model=llm, name="ops", tools=list(tools), **kw), llm


def tool_msgs(llm, request_index):
    return [m for m in llm.requests[request_index].messages if m.role == "tool"]


# =============================================================================================
# 1. approval is for ANY tool, not only tasks
# =============================================================================================


def refund_tool(log):
    @tool(requires_human_approval=True)
    def issue_refund(order_id: str, amount: float) -> str:
        """Refund an order."""
        log.append((order_id, amount))
        return f"refunded {amount}"

    return issue_refund


async def test_plain_tool_can_require_approval():
    log: list = []
    t = refund_tool(log)
    assert "Requires human approval" in t.spec().description  # the model is told

    async def approve(req):
        assert req.tool == "issue_refund" and req.reason.startswith("the tool is marked")
        return True

    agent, _ = make(
        [tool_call("issue_refund", order_id="A1", amount=50.0), "done"], [t], approval_handler=approve
    )
    await agent.run("refund A1")
    assert log == [("A1", 50.0)]

    log.clear()
    agent, llm = make([tool_call("issue_refund", order_id="A1", amount=50.0), "ok"], [t])
    result = await agent.run("refund A1")  # no handler: denied
    assert log == [] and "NOT executed" in tool_msgs(llm, 1)[0].content
    res = next(e for e in result.events if e.kind is EventKind.TOOL_RESULT)
    assert res.data == {"tool": "issue_refund", "status": "denied"}


async def test_ungated_tools_never_bother_a_human():
    asked = []

    async def handler(req):
        asked.append(req)
        return True

    @tool
    def harmless(x: int) -> int:
        """Harmless."""
        return x

    agent, _ = make([tool_call("harmless", x=1), "ok"], [harmless], approval_handler=handler)
    await agent.run("go")
    assert asked == []


# =============================================================================================
# 2. approval policy: gate by arguments
# =============================================================================================


async def test_policy_gates_only_risky_calls_and_explains_why():
    log: list = []

    @tool
    def transfer(amount: float, to: str) -> str:
        """Transfer money."""
        log.append(amount)
        return "sent"

    reasons = []

    async def approver(req):
        reasons.append(req.reason)
        return True

    agent, _ = make(
        [
            tool_call("transfer", amount=50.0, to="x"),
            "small ok",
            tool_call("transfer", amount=50_000.0, to="y"),
            "large ok",
        ],
        [transfer],
        approval_policy=lambda name, args, ctx: "amount above 10,000" if args["amount"] > 10_000 else False,
        approval_handler=approver,
    )
    await agent.run("small")
    assert reasons == [] and log == [50.0]  # below the threshold: no human involved
    await agent.run("large")
    assert reasons == ["amount above 10,000"] and log == [50.0, 50_000.0]


async def test_policy_that_crashes_fails_closed():
    log: list = []

    @tool
    def act(x: int) -> str:
        """Act."""
        log.append(x)
        return "done"

    def broken_policy(name, args, ctx):
        raise RuntimeError("policy bug")

    agent, llm = make([tool_call("act", x=1), "ok"], [act], approval_policy=broken_policy)
    await agent.run("go")
    assert log == [] and "NOT executed" in tool_msgs(llm, 1)[0].content


async def test_policy_boolean_true_uses_a_default_reason():
    seen = []

    async def approver(req):
        seen.append(req.reason)
        return False

    @tool
    def act() -> str:
        """Act."""
        return "x"

    agent, _ = make(
        [tool_call("act"), "ok"], [act], approval_policy=lambda n, a, c: True, approval_handler=approver
    )
    await agent.run("go")
    assert seen == ["the approval policy requires it"]


# =============================================================================================
# 3. edit before approving
# =============================================================================================


async def test_human_can_edit_arguments_and_the_model_is_told():
    log: list = []
    t = refund_tool(log)

    async def edit(req):
        return ApprovalDecision(
            approved=True, edited_arguments={"order_id": "A1", "amount": 20.0}, decided_by="alice"
        )

    agent, llm = make(
        [tool_call("issue_refund", order_id="A1", amount=500.0), "ok"], [t], approval_handler=edit
    )
    result = await agent.run("refund 500")
    assert log == [("A1", 20.0)]  # ran with the human's numbers
    content = tool_msgs(llm, 1)[0].content
    assert "edited the arguments" in content and "20.0" in content and "refunded 20.0" in content
    dec = next(e for e in result.events if e.kind is EventKind.APPROVAL_DECISION)
    assert dec.data["edited_arguments"] == {"order_id": "A1", "amount": 20.0}  # audit trail


async def test_invalid_edit_is_rejected_and_nothing_runs():
    log: list = []
    t = refund_tool(log)

    async def bad_edit(req):
        return ApprovalDecision(approved=True, edited_arguments={"order_id": "A1", "amount": "lots"})

    agent, llm = make(
        [tool_call("issue_refund", order_id="A1", amount=5.0), "ok"], [t], approval_handler=bad_edit
    )
    await agent.run("go")
    assert log == [] and "edited arguments are invalid" in tool_msgs(llm, 1)[0].content


async def test_edits_are_ignored_when_denied():
    log: list = []
    t = refund_tool(log)

    async def deny(req):
        return ApprovalDecision(
            approved=False, reason="no", edited_arguments={"order_id": "A", "amount": 1.0}
        )

    agent, _ = make([tool_call("issue_refund", order_id="A1", amount=5.0), "ok"], [t], approval_handler=deny)
    await agent.run("go")
    assert log == []


# =============================================================================================
# 4. ask_human
# =============================================================================================


async def test_ask_human_is_offered_only_with_an_input_handler():
    plain, _ = make(["x"])
    assert "ask_human" not in {t.name for t in plain.tools}

    async def answer(req):
        return "blue"

    asking, _ = make(["x"], input_handler=answer)
    assert "ask_human" in {t.name for t in asking.tools}

    plain.input_handler = answer  # can also be attached later
    assert "ask_human" in {t.name for t in plain.tools}


async def test_model_asks_a_question_and_gets_the_answer():
    seen = []

    async def answer(req):
        seen.append((req.question, req.options, req.user_id))
        return InputResponse(answer="blue", answered_by="amy")

    agent, llm = make(
        [tool_call("ask_human", question="Which colour?", options=["red", "blue"]), "Painting it blue."],
        input_handler=answer,
    )
    result = await agent.run("paint it", user_id="amy")
    assert seen == [("Which colour?", ["red", "blue"], "amy")]
    assert tool_msgs(llm, 1)[0].content == "blue"
    assert [e.kind for e in result.events] == [
        EventKind.TOOL_CALL,
        EventKind.INPUT_REQUEST,
        EventKind.INPUT_RESPONSE,
        EventKind.TOOL_RESULT,
        EventKind.MESSAGE,
    ]
    assert result.events[3].data == {"tool": "ask_human", "status": "answered"}


async def test_unanswered_questions_fail_soft():
    async def silent(req):
        return InputResponse(declined=True, reason="away from desk")

    async def crash(req):
        raise RuntimeError("ui down")

    async def never(req):
        await asyncio.sleep(10)

    for handler, expect in [
        (silent, "away from desk"),
        (crash, "input handler failed"),
        (never, "no answer within"),
    ]:
        agent, llm = make(
            [tool_call("ask_human", question="Q?"), "ok"], input_handler=handler, input_timeout_sec=0.05
        )
        result = await agent.run("go")
        assert expect in tool_msgs(llm, 1)[0].content
        assert result.text == "ok"  # the run carries on; the model decides what to do


async def test_blank_question_is_an_argument_error_not_a_human_request():
    asked = []

    async def answer(req):
        asked.append(req)
        return "x"

    agent, _ = make([tool_call("ask_human", question=""), "ok"], input_handler=answer)
    result = await agent.run("go")
    assert asked == []
    assert "Invalid arguments" in next(e for e in result.events if e.kind is EventKind.TOOL_RESULT).error


async def test_input_broker_streams_the_question_live():
    broker = InputBroker()
    agent, _ = make([tool_call("ask_human", question="Budget?"), "Noted."], input_handler=broker)
    seen, opened = [], asyncio.Event()

    async def consume():
        async for e in agent.run_stream("plan", user_id="bob"):
            seen.append(e)
            if e.kind is EventKind.INPUT_REQUEST:
                opened.set()

    consumer = asyncio.create_task(consume())
    await asyncio.wait_for(opened.wait(), 2)
    (req,) = broker.pending(user_id="bob")
    assert req.question == "Budget?" and broker.pending(user_id="eve") == []
    assert broker.resolve(req.id, "5000", answered_by="bob") is True
    await asyncio.wait_for(consumer, 2)
    assert seen[-1].text == "Noted." and broker.resolve(req.id, "again") is False


# =============================================================================================
# 5. pause and resume: approvals
# =============================================================================================


async def test_pause_returns_pending_requests_and_runs_nothing():
    log: list = []
    agent, llm = make(
        [tool_call("issue_refund", order_id="A1", amount=9.0)],
        [refund_tool(log)],
        approval_handler=pause_for_human,
    )
    result = await agent.run("refund")
    assert result.interrupted and result.text == "" and str(result) == ""
    assert log == [] and len(llm.requests) == 1  # no execution, no second model call
    (p,) = result.pending
    assert p.kind == "approval" and p.tool == "issue_refund" and "issue_refund" in p.summary
    assert p.data["arguments"] == {"order_id": "A1", "amount": 9.0}
    assert [e.kind for e in result.events] == [
        EventKind.TOOL_CALL,
        EventKind.APPROVAL_REQUEST,
        EventKind.INTERRUPT,
    ]
    assert result.events[-1].is_final
    assert [x.id for x in await agent.pending(session_id=result.session_id)] == [p.id]


async def test_resume_approve_executes_and_the_model_finishes():
    log: list = []
    agent, llm = make(
        [tool_call("issue_refund", order_id="A1", amount=9.0), "Refund sent."],
        [refund_tool(log)],
        approval_handler=pause_for_human,
    )
    paused = await agent.run("refund", user_id="amy")
    final = await agent.resume({paused.pending[0].id: True}, session_id=paused.session_id, user_id="amy")
    assert not final.interrupted and final.text == "Refund sent." and log == [("A1", 9.0)]
    assert await agent.pending(session_id=paused.session_id, user_id="amy") == []
    # the history the model sees on its second call is valid: assistant tool call, then its result
    assert [m.role for m in llm.requests[1].messages] == ["user", "assistant", "tool"]
    kinds = [e.kind for e in final.events]
    assert kinds[:2] == [EventKind.APPROVAL_DECISION, EventKind.TOOL_RESULT]
    assert kinds[-1] is EventKind.MESSAGE


async def test_resume_deny_and_edit():
    for answer, expect_log, expect_text in [
        (False, [], "NOT executed"),
        (ApprovalDecision(approved=False, reason="too big"), [], "too big"),
        (
            ApprovalDecision(approved=True, edited_arguments={"order_id": "A1", "amount": 1.0}),
            [("A1", 1.0)],
            "edited the arguments",
        ),
    ]:
        log: list = []
        agent, llm = make(
            [tool_call("issue_refund", order_id="A1", amount=900.0), "fin"],
            [refund_tool(log)],
            approval_handler=pause_for_human,
        )
        paused = await agent.run("refund")
        final = await agent.resume({paused.pending[0].id: answer}, session_id=paused.session_id)
        assert final.text == "fin" and log == expect_log
        assert expect_text in tool_msgs(llm, 1)[0].content


async def test_resume_survives_a_restart():
    """Pending state lives in the stored events, so a fresh Agent + Runner can continue."""
    store = InMemorySessionService()
    log: list = []

    def build(replies):
        agent, _ = make(replies, [refund_tool(log)], approval_handler=pause_for_human)
        return Runner(agent, session_service=store)

    first = build([tool_call("issue_refund", order_id="A1", amount=3.0)])
    paused = await first.run("refund", user_id="amy", session_id="s1")

    second = build(["All done."])  # a "new process": new agent, new runner, same store
    final = await second.resume({paused.pending[0].id: True}, session_id="s1", user_id="amy")
    assert final.text == "All done." and log == [("A1", 3.0)]


async def test_parallel_calls_some_finish_some_pause_then_resume_one_by_one():
    log: list = []

    @tool
    def lookup(x: int) -> str:
        """Lookup."""
        return f"found {x}"

    agent, llm = make(
        [
            tool_calls(
                ("lookup", {"x": 1}),
                ("issue_refund", {"order_id": "A", "amount": 1.0}),
                ("issue_refund", {"order_id": "B", "amount": 2.0}),
            ),
            "Both handled.",
        ],
        [lookup, refund_tool(log)],
        approval_handler=pause_for_human,
    )
    paused = await agent.run("go")
    assert len(paused.pending) == 2
    assert any(e.kind is EventKind.TOOL_RESULT and e.text == "found 1" for e in paused.events)  # ungated ran

    by_order = {p.data["arguments"]["order_id"]: p.id for p in paused.pending}
    partial = await agent.resume({by_order["A"]: True}, session_id=paused.session_id)
    assert partial.interrupted and [p.id for p in partial.pending] == [by_order["B"]]
    assert log == [("A", 1.0)] and len(llm.requests) == 1  # model not called again yet

    final = await agent.resume({by_order["B"]: False}, session_id=paused.session_id)
    assert final.text == "Both handled." and log == [("A", 1.0)]
    # all three results are in the history before the model's next call
    assert sorted(m.name for m in tool_msgs(llm, 1)) == ["issue_refund", "issue_refund", "lookup"]


async def test_a_paused_run_can_pause_again_later_in_the_same_conversation():
    log: list = []
    agent, _ = make(
        [
            tool_call("issue_refund", order_id="A", amount=1.0),
            tool_call("issue_refund", order_id="B", amount=2.0),
            "Finished.",
        ],
        [refund_tool(log)],
        approval_handler=pause_for_human,
    )
    p1 = await agent.run("go")
    p2 = await agent.resume({p1.pending[0].id: True}, session_id=p1.session_id)
    assert p2.interrupted and p2.pending[0].data["arguments"]["order_id"] == "B"  # model asked again
    done = await agent.resume({p2.pending[0].id: True}, session_id=p1.session_id)
    assert done.text == "Finished." and log == [("A", 1.0), ("B", 2.0)]


# =============================================================================================
# 6. pause and resume: questions
# =============================================================================================


async def test_pause_on_a_question_and_resume_with_a_string():
    agent, llm = make(
        [tool_call("ask_human", question="Which region?", options=["EU", "US"]), "Deploying to EU."],
        input_handler=pause_for_human,
    )
    paused = await agent.run("deploy")
    (p,) = paused.pending
    assert p.kind == "input" and p.summary == "Which region?" and p.data["options"] == ["EU", "US"]
    final = await agent.resume({p.id: "EU"}, session_id=paused.session_id)
    assert final.text == "Deploying to EU." and tool_msgs(llm, 1)[0].content == "EU"
    assert final.events[0].kind is EventKind.INPUT_RESPONSE


async def test_declining_a_paused_question():
    agent, llm = make([tool_call("ask_human", question="Q?"), "ok"], input_handler=pause_for_human)
    paused = await agent.run("go")
    await agent.resume(
        {paused.pending[0].id: InputResponse(declined=True, reason="busy")}, session_id=paused.session_id
    )
    assert "busy" in tool_msgs(llm, 1)[0].content


# =============================================================================================
# 7. guards
# =============================================================================================


async def test_new_message_while_waiting_is_refused_with_a_helpful_error():
    agent, _ = make(
        [tool_call("issue_refund", order_id="A", amount=1.0)],
        [refund_tool([])],
        approval_handler=pause_for_human,
    )
    paused = await agent.run("go")
    with pytest.raises(PendingRequestsError, match="resume") as ei:
        await agent.run("never mind, something else", session_id=paused.session_id)
    assert paused.pending[0].id in str(ei.value)


async def test_resume_validation():
    agent, _ = make(
        [tool_call("issue_refund", order_id="A", amount=1.0), "x"],
        [refund_tool([])],
        approval_handler=pause_for_human,
    )
    paused = await agent.run("go")
    sid, rid = paused.session_id, paused.pending[0].id

    with pytest.raises(UnknownRequestError, match="nope"):
        await agent.resume({"nope": True}, session_id=sid)
    with pytest.raises(ConfigurationError, match="approval"):
        await agent.resume({rid: "yes please"}, session_id=sid)  # a string is not a decision
    await agent.resume({rid: True}, session_id=sid)
    with pytest.raises(PendingRequestsError, match="not waiting"):
        await agent.resume({rid: True}, session_id=sid)  # nothing left to resume

    from agentforge import SessionError

    with pytest.raises(SessionError):
        await agent.resume({rid: True}, session_id="missing")


async def test_question_needs_a_string_not_a_bool():
    agent, _ = make([tool_call("ask_human", question="Q?")], input_handler=pause_for_human)
    paused = await agent.run("go")
    with pytest.raises(ConfigurationError, match="question"):
        await agent.resume({paused.pending[0].id: True}, session_id=paused.session_id)


async def test_a_cut_off_call_is_reported_not_silently_executed():
    """Crash scenario: two gated calls, but only A's request reached the store. Resuming A must
    NOT run B (its approval was never recorded); B gets an explicit 'not executed' result."""
    log: list = []
    agent, llm = make(
        [
            tool_calls(
                ("issue_refund", {"order_id": "A", "amount": 1.0}),
                ("issue_refund", {"order_id": "B", "amount": 2.0}),
            ),
            "wrapped up",
        ],
        [refund_tool(log)],
        approval_handler=pause_for_human,
    )
    paused = await agent.run("go")
    by_order = {p.data["arguments"]["order_id"]: p for p in paused.pending}

    session = await agent._default_runner().session_service.get_session(
        app_name="agentforge", user_id="default", session_id=paused.session_id
    )
    lost = by_order["B"].id
    session.events = [
        e
        for e in session.events
        if not (e.kind is EventKind.APPROVAL_REQUEST and e.data["id"] == lost)
        and e.kind is not EventKind.INTERRUPT
    ]

    final = await agent.resume({by_order["A"].id: True}, session_id=paused.session_id)
    assert log == [("A", 1.0)]  # B was never executed
    contents = {m.tool_call_id: m.content for m in tool_msgs(llm, 1)}
    assert len(contents) == 2 and any("may or may not have run" in c for c in contents.values())
    assert final.text == "wrapped up"


async def test_a_turn_cut_off_with_nothing_pending_is_closed_honestly_not_re_run():
    """Requests lost (crash): the call has no result and no request. It must not be run blindly."""
    log: list = []
    agent, llm = make(
        [tool_call("issue_refund", order_id="A", amount=1.0), "Checking before I retry."],
        [refund_tool(log)],
        approval_handler=pause_for_human,
    )
    paused = await agent.run("go")
    session = await agent._default_runner().session_service.get_session(
        app_name="agentforge", user_id="default", session_id=paused.session_id
    )
    session.events = [
        e for e in session.events if e.kind not in (EventKind.APPROVAL_REQUEST, EventKind.INTERRUPT)
    ]
    assert find_pending(session.events) == []
    with pytest.raises(PendingRequestsError, match=r"resume\(\{\}\)"):  # a new message is refused...
        await agent.run("hello?", session_id=paused.session_id)
    assert await agent._default_runner().needs_recovery(session_id=paused.session_id)
    final = await agent.resume({}, session_id=paused.session_id)  # ...resume({}) closes the turn
    assert log == []  # never executed
    assert "may or may not have run" in tool_msgs(llm, 1)[0].content
    assert final.text == "Checking before I retry."
    assert not await agent._default_runner().needs_recovery(session_id=paused.session_id)


async def test_interrupt_is_not_an_error_for_run():
    agent, _ = make(
        [tool_call("issue_refund", order_id="A", amount=1.0)],
        [refund_tool([])],
        approval_handler=pause_for_human,
    )
    result = await agent.run("go")  # must not raise AgentRunError
    assert result.interrupted
    assert isinstance(AgentRunError("x"), Exception)


# =============================================================================================
# 8. direct task calls and the wait-mode broker still behave
# =============================================================================================


async def test_direct_run_task_cannot_pause_so_defer_means_denied():
    @task(requires_human_approval=True)
    def risky(x: int) -> int:
        """Risky."""
        return x

    agent, _ = make([], [risky], approval_handler=pause_for_human)
    out = await agent.run_task("risky", {"x": 1})
    assert out.status.value == "denied" and "needs a session" in out.error


async def test_direct_run_task_applies_human_edits():
    @task(requires_human_approval=True)
    def risky(x: int) -> int:
        """Risky."""
        return x

    async def edit(req):
        return ApprovalDecision(approved=True, edited_arguments={"x": 99})

    agent, _ = make([], [risky], approval_handler=edit)
    assert (await agent.run_task("risky", {"x": 1})).value == 99


async def test_approval_broker_accepts_edits():
    log: list = []
    broker = ApprovalBroker()
    agent, _ = make(
        [tool_call("issue_refund", order_id="A", amount=100.0), "ok"],
        [refund_tool(log)],
        approval_handler=broker,
    )
    run = asyncio.create_task(agent.run("go"))
    for _ in range(100):
        if broker.pending():
            break
        await asyncio.sleep(0.01)
    broker.resolve(broker.pending()[0].id, True, edited_arguments={"order_id": "A", "amount": 10.0})
    await asyncio.wait_for(run, 2)
    assert log == [("A", 10.0)]


def test_defer_sentinel_is_a_singleton_with_a_readable_repr():
    assert repr(DEFER) == "DEFER"


def test_old_task_attribute_still_works_on_approval_requests():
    from agentforge.hitl import ApprovalRequest

    req = ApprovalRequest(
        tool="x", description="d", arguments={}, agent="a", user_id="u", session_id="s", tool_call_id="c"
    )
    assert req.task == "x" and "task" not in req.model_dump()  # alias only; not serialised
