import asyncio
import json

import pytest
from pydantic import BaseModel, ValidationError

from agentforge import (
    Agent,
    ApprovalBroker,
    ApprovalDecision,
    EventKind,
    MockLlm,
    OutcomeStatus,
    TaskManager,
    TaskTimeoutError,
    ToolContext,
    ToolDefinitionError,
    UnknownTaskError,
    auto_approve,
    auto_deny,
    task,
    tool_call,
    tool_calls,
)
from agentforge.tasks import JobStatus, TaskTool


def make_agent(replies, tools, **kw):
    llm = MockLlm(replies)
    return Agent(model=llm, name="ops_agent", tools=tools, **kw), llm


# ---- decorator ----------------------------------------------------------------------------------


def test_decorator_forms_and_defaults():
    @task
    def plain(x: int) -> int:
        """Plain task."""
        return x

    @task(estimated_duration_sec=30, idempotent=True, retries=2, name="renamed")
    def other(x: int) -> int:
        """Other task."""
        return x

    assert isinstance(plain, TaskTool)
    assert (plain.is_async, plain.requires_human_approval, plain.idempotent, plain.retries) == (
        False,
        False,
        False,
        0,
    )
    assert other.name == "renamed" and other.retries == 2 and other.estimated_duration_sec == 30
    assert plain(5) == 5  # still callable


def test_is_async_follows_the_60_second_rule_unless_overridden():
    def mk(**kw):
        @task(**kw)
        def t() -> str:
            """T."""
            return "x"

        return t

    assert mk(estimated_duration_sec=61).is_async is True
    assert mk(estimated_duration_sec=60).is_async is False  # "longer than 60"
    assert mk().is_async is False
    assert mk(is_async=True).is_async is True
    assert mk(estimated_duration_sec=500, is_async=False).is_async is False


@pytest.mark.parametrize(
    "kw, msg",
    [
        (dict(retries=2), "idempotent"),
        (dict(estimated_duration_sec=0), "estimated_duration_sec"),
        (dict(retry_backoff=0.5), "retry_backoff"),
        (dict(timeout_sec=0), "timeout_sec"),
        (dict(name="get_task_status"), "reserved"),
        (dict(name="bad-name"), "Invalid task name"),
    ],
)
def test_decorator_rejects_bad_options(kw, msg):
    def f() -> str:
        """F."""
        return "x"

    with pytest.raises(ToolDefinitionError, match=msg):
        TaskTool(f, **kw)


def test_model_is_told_about_async_and_approval():
    @task(estimated_duration_sec=120, requires_human_approval=True)
    def big() -> str:
        """Do the big thing."""
        return "x"

    d = big.spec().description
    assert d.startswith("Do the big thing.")
    assert "get_task_status" in d and "human approval" in d


def test_schemas_from_signature_and_return_annotation():
    class Report(BaseModel):
        ok: bool
        count: int

    @task
    def make(path: str, limit: int = 5) -> Report:
        """Make a report."""
        return Report(ok=True, count=limit)

    @task
    def untyped(x):
        """No hints."""

    inp = make.input_json_schema()
    assert inp["required"] == ["path"] and inp["properties"]["limit"]["default"] == 5
    out = make.output_json_schema()
    assert out["properties"]["count"] == {"type": "integer"}
    assert untyped.output_json_schema() == {}


# ---- retries and timeouts ---------------------------------------------------------------------------


async def test_idempotent_task_retries_until_success(monkeypatch):
    delays = []

    async def fake_sleep(d):
        delays.append(d)

    monkeypatch.setattr("agentforge.tasks.task_tool.asyncio.sleep", fake_sleep)
    calls = {"n": 0}

    @task(idempotent=True, retries=3, retry_delay_sec=1.0, retry_backoff=2.0)
    def flaky() -> str:
        """Fails twice."""
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("blip")
        return "ok"

    ctx = ToolContext(state={})
    assert await flaky.run_attempts({}, ctx) == "ok"
    assert calls["n"] == 3 and ctx.extras["attempts"] == 3
    assert delays == [1.0, 2.0]  # exponential backoff


async def test_retries_exhausted_raise_the_last_error():
    @task(idempotent=True, retries=1, retry_delay_sec=0)
    def always() -> str:
        """Always fails."""
        raise RuntimeError("nope")

    ctx = ToolContext(state={})
    with pytest.raises(RuntimeError, match="nope"):
        await always.run_attempts({}, ctx)
    assert ctx.extras["attempts"] == 2


async def test_only_retry_on_listed_exceptions():
    calls = {"n": 0}

    @task(idempotent=True, retries=3, retry_delay_sec=0, retry_on=(ConnectionError,))
    def f() -> str:
        """F."""
        calls["n"] += 1
        raise ValueError("not retryable")

    with pytest.raises(ValueError):
        await f.run_attempts({}, ToolContext(state={}))
    assert calls["n"] == 1


async def test_argument_errors_are_never_retried_or_run():
    calls = {"n": 0}

    @task(idempotent=True, retries=3, retry_delay_sec=0)
    def f(x: int) -> int:
        """F."""
        calls["n"] += 1
        return x

    with pytest.raises(ValidationError):
        await f.run_attempts({"x": "abc"}, ToolContext(state={}))
    assert calls["n"] == 0


async def test_per_attempt_timeout_then_retry():
    calls = {"n": 0}

    @task(idempotent=True, retries=1, retry_delay_sec=0, timeout_sec=0.05)
    async def slow() -> str:
        """Slow first time."""
        calls["n"] += 1
        if calls["n"] == 1:
            await asyncio.sleep(5)
        return "fast now"

    assert await slow.run_attempts({}, ToolContext(state={})) == "fast now"

    @task(timeout_sec=0.05)
    async def hang() -> str:
        """Hangs."""
        await asyncio.sleep(5)
        return "x"

    with pytest.raises(TaskTimeoutError, match="timed out after 0.05s"):
        await hang.run_attempts({}, ToolContext(state={}))


# ---- running through the agent --------------------------------------------------------------------


async def test_task_runs_through_the_agent_loop_and_reports_attempts():
    calls = {"n": 0}

    @task(idempotent=True, retries=2, retry_delay_sec=0)
    def lookup(q: str) -> str:
        """Look something up."""
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("blip")
        return f"result:{q}"

    agent, llm = make_agent([tool_call("lookup", q="a"), "done"], [lookup])
    result = await agent.run("go")
    res = next(e for e in result.events if e.kind is EventKind.TOOL_RESULT)
    assert res.text == "result:a" and res.error is None
    assert res.data == {"task": "lookup", "status": "completed", "attempts": 2}


async def test_failed_task_after_retries_reports_attempts_to_the_model():
    @task(idempotent=True, retries=1, retry_delay_sec=0)
    def bad() -> str:
        """Bad."""
        raise RuntimeError("kaput")

    agent, llm = make_agent([tool_call("bad"), "gave up"], [bad])
    result = await agent.run("go")
    res = next(e for e in result.events if e.kind is EventKind.TOOL_RESULT)
    assert "RuntimeError: kaput" in res.error and "after 2 attempts" in res.error
    assert result.text == "gave up"


# ---- human approval -----------------------------------------------------------------------------------


def gated():
    ran = []

    @task(requires_human_approval=True)
    def delete_records(table: str) -> str:
        """Delete all records in a table."""
        ran.append(table)
        return f"deleted {table}"

    return delete_records, ran


async def test_no_handler_means_denied_and_never_executed():
    t, ran = gated()
    agent, llm = make_agent([tool_call("delete_records", table="users"), "I could not."], [t])
    result = await agent.run("wipe it")
    assert ran == []
    tool_msg = [m for m in llm.requests[1].messages if m.role == "tool"][0]
    assert "no approval handler" in tool_msg.content and "NOT executed" in tool_msg.content
    res = next(e for e in result.events if e.kind is EventKind.TOOL_RESULT)
    assert res.error and res.data["status"] == "denied"


async def test_approved_task_runs_and_audit_events_are_recorded():
    t, ran = gated()
    agent, llm = make_agent(
        [tool_call("delete_records", table="tmp"), "Deleted."], [t], approval_handler=auto_approve
    )
    result = await agent.run("clean tmp")
    assert ran == ["tmp"]
    assert [e.kind for e in result.events] == [
        EventKind.TOOL_CALL,
        EventKind.APPROVAL_REQUEST,
        EventKind.APPROVAL_DECISION,
        EventKind.TOOL_RESULT,
        EventKind.MESSAGE,
    ]
    req, dec = result.events[1], result.events[2]
    assert req.data["tool"] == "delete_records" and req.data["arguments"] == {"table": "tmp"}
    assert dec.data["approved"] is True and dec.data["approval_id"] == req.data["id"]
    # approval events are an audit trail only; the model never sees them
    assert [m.role for m in llm.requests[1].messages] == ["user", "assistant", "tool"]


async def test_denial_reason_reaches_the_model():
    t, ran = gated()

    async def reviewer(req):
        return ApprovalDecision(approved=False, reason="change freeze", decided_by="alice")

    agent, llm = make_agent([tool_call("delete_records", table="x"), "ok"], [t], approval_handler=reviewer)
    await agent.run("go")
    assert ran == []
    assert "change freeze" in [m for m in llm.requests[1].messages if m.role == "tool"][0].content


async def test_handler_may_return_a_plain_bool():
    t, ran = gated()

    async def yes(req):
        return True

    agent, _ = make_agent([tool_call("delete_records", table="a"), "ok"], [t], approval_handler=yes)
    await agent.run("go")
    assert ran == ["a"]


async def test_invalid_arguments_never_reach_a_human():
    t, ran = gated()
    asked = []

    async def handler(req):
        asked.append(req)
        return True

    agent, _ = make_agent([tool_call("delete_records"), "ok"], [t], approval_handler=handler)
    result = await agent.run("go")  # 'table' is missing
    assert asked == [] and ran == []
    assert "Invalid arguments" in next(e for e in result.events if e.kind is EventKind.TOOL_RESULT).error


async def test_approval_timeout_and_handler_crash_fail_closed():
    t, ran = gated()

    async def never(req):
        await asyncio.sleep(10)

    async def crash(req):
        raise RuntimeError("db down")

    for handler, expected in [(never, "no decision within"), (crash, "approval handler failed")]:
        agent, llm = make_agent(
            [tool_call("delete_records", table="x"), "ok"],
            [t],
            approval_handler=handler,
            approval_timeout_sec=0.05,
        )
        await agent.run("go")
        assert expected in [m for m in llm.requests[1].messages if m.role == "tool"][0].content
    assert ran == []


async def test_broker_request_is_streamed_live_while_the_run_waits():
    t, ran = gated()
    broker = ApprovalBroker()
    agent, _ = make_agent(
        [tool_call("delete_records", table="orders"), "Done."], [t], approval_handler=broker
    )

    seen: list = []
    gate_open = asyncio.Event()

    async def consume():
        async for e in agent.run_stream("delete orders", user_id="bob"):
            seen.append(e)
            if e.kind is EventKind.APPROVAL_REQUEST:
                gate_open.set()

    consumer = asyncio.create_task(consume())
    await asyncio.wait_for(gate_open.wait(), 2)
    # the request is visible to the client, and nothing has run yet
    assert [e.kind for e in seen][-1] is EventKind.APPROVAL_REQUEST
    assert ran == []
    pending = broker.pending(user_id="bob")
    assert len(pending) == 1 and broker.pending(user_id="eve") == []

    assert broker.resolve(pending[0].id, True, decided_by="alice") is True
    await asyncio.wait_for(consumer, 2)
    assert ran == ["orders"] and seen[-1].text == "Done."
    assert broker.pending() == []
    assert broker.resolve(pending[0].id, True) is False  # already answered
    assert broker.resolve("unknown", True) is False


async def test_two_parallel_gated_calls_wait_independently():
    t, ran = gated()
    broker = ApprovalBroker()
    agent, _ = make_agent(
        [tool_calls(("delete_records", {"table": "a"}), ("delete_records", {"table": "b"})), "ok"],
        [t],
        approval_handler=broker,
    )
    consumer = asyncio.create_task(agent.run("go"))
    for _ in range(100):
        if len(broker.pending()) == 2:
            break
        await asyncio.sleep(0.01)
    reqs = {r.arguments["table"]: r for r in broker.pending()}
    broker.resolve(reqs["a"].id, True)
    broker.resolve(reqs["b"].id, False, reason="no")
    await asyncio.wait_for(consumer, 2)
    assert ran == ["a"]


# ---- background jobs (is_async) -------------------------------------------------------------------


def long_task(gate: asyncio.Event, **kw):
    @task(estimated_duration_sec=300, **kw)
    async def build_report(name: str) -> dict:
        """Build a long report."""
        await gate.wait()
        return {"report": name}

    return build_report


async def test_async_task_returns_a_job_id_immediately_and_model_can_poll():
    gate = asyncio.Event()
    t = long_task(gate)
    agent, llm = make_agent(
        [
            tool_call("build_report", name="q3"),
            "Started.",
            tool_call("get_task_status", job_id="PLACEHOLDER"),
            "ok",
        ],
        [t],
    )
    assert {x.name for x in agent.tools} == {"build_report", "get_task_status", "cancel_task"}

    r1 = await agent.run("make report", user_id="amy")
    started = json.loads(next(e for e in r1.events if e.kind is EventKind.TOOL_RESULT).text)
    assert started["status"] == "started" and started["job_id"].startswith("job_")
    job = agent.task_manager.get(started["job_id"])
    assert job.status in (JobStatus.QUEUED, JobStatus.RUNNING)  # the run already returned

    # the model polls (patch the scripted call with the real id)
    llm._replies[2] = tool_call("get_task_status", job_id=started["job_id"])
    r2 = await agent.run("status?", user_id="amy", session_id=r1.session_id)
    polled = next(e for e in r2.events if e.kind is EventKind.TOOL_RESULT)
    assert json.loads(polled.text)["status"] == "running"

    gate.set()
    done = await agent.task_manager.wait(started["job_id"], 2)
    assert done.status is JobStatus.SUCCEEDED and done.result == {"report": "q3"}
    assert done.to_dict()["result"] == '{"report": "q3"}'


async def test_jobs_are_private_to_the_user_who_started_them():
    gate = asyncio.Event()
    agent, _ = make_agent([], [long_task(gate)])
    out = await agent.run_task("build_report", {"name": "x"}, user_id="amy")
    jid = out.job_id
    assert agent.task_manager.get(jid, user_id="amy") is not None
    assert agent.task_manager.get(jid, user_id="eve") is None
    assert agent.task_manager.cancel(jid, user_id="eve") is False
    assert agent.task_manager.list(user_id="eve") == []
    await agent.task_manager.shutdown()


async def test_cancel_and_failure_states():
    gate = asyncio.Event()

    @task(is_async=True)
    async def boom() -> str:
        """Fails in the background."""
        raise RuntimeError("bg failure")

    agent, _ = make_agent([], [long_task(gate), boom])
    mgr = agent.task_manager
    j1 = (await agent.run_task("build_report", {"name": "x"})).job_id
    assert mgr.cancel(j1) is True
    job1 = await mgr.wait(j1, 2)
    assert job1.status is JobStatus.CANCELLED and mgr.cancel(j1) is False

    j2 = (await agent.run_task("boom")).job_id
    job2 = await mgr.wait(j2, 2)
    assert job2.status is JobStatus.FAILED and "RuntimeError: bg failure" in job2.to_dict()["error"]


async def test_max_concurrent_queues_the_rest():
    gate = asyncio.Event()
    agent, _ = make_agent([], [long_task(gate)], task_manager=TaskManager(max_concurrent=1))
    j1 = (await agent.run_task("build_report", {"name": "1"})).job_id
    j2 = (await agent.run_task("build_report", {"name": "2"})).job_id
    await asyncio.sleep(0.02)
    mgr = agent.task_manager
    assert mgr.get(j1).status is JobStatus.RUNNING and mgr.get(j2).status is JobStatus.QUEUED
    gate.set()
    assert (await mgr.wait(j2, 2)).status is JobStatus.SUCCEEDED


async def test_job_history_is_bounded():
    @task(is_async=True)
    async def quick() -> int:
        """Quick."""
        return 1

    agent, _ = make_agent([], [quick], task_manager=TaskManager(max_finished=2))
    ids = [(await agent.run_task("quick")).job_id for _ in range(4)]
    for jid in ids:
        await agent.task_manager.wait(jid, 2)
    assert len(agent.task_manager.list()) <= 3


async def test_gated_async_task_asks_before_starting_a_job():
    gate = asyncio.Event()
    agent, _ = make_agent([], [long_task(gate, requires_human_approval=True)])
    denied = await agent.run_task("build_report", {"name": "x"})
    assert denied.status is OutcomeStatus.DENIED and agent.task_manager.list() == []

    agent.approval_handler = auto_approve  # settable after construction
    started = await agent.run_task("build_report", {"name": "x"})
    assert started.status is OutcomeStatus.STARTED
    await agent.task_manager.shutdown()


def test_job_tools_only_exist_when_there_are_async_tasks():
    @task
    def sync_one() -> str:
        """Sync."""
        return "x"

    agent, _ = make_agent([], [sync_one])
    assert [t.name for t in agent.tools] == ["sync_one"] and agent.task_manager is None


# ---- run_task (direct, no model) --------------------------------------------------------------------


async def test_run_task_direct_paths():
    t, ran = gated()

    @task
    def add(a: int, b: int, ctx: ToolContext) -> int:
        """Add."""
        ctx.state["last"] = a + b
        return a + b

    agent, _ = make_agent([], [t, add])
    state: dict = {}
    out = await agent.run_task("add", {"a": 1, "b": 2}, state=state)
    assert (out.status, out.value, out.attempts) == (OutcomeStatus.COMPLETED, 3, 1) and state == {"last": 3}

    events = []
    denied = await agent.run_task("delete_records", {"table": "t"}, on_event=events.append)
    assert denied.status is OutcomeStatus.DENIED and ran == []
    assert [e.kind for e in events] == [EventKind.APPROVAL_REQUEST, EventKind.APPROVAL_DECISION]

    with pytest.raises(UnknownTaskError):
        await agent.run_task("nope")
    with pytest.raises(ValidationError):
        await agent.run_task("add", {"a": "x", "b": 1})


async def test_auto_deny_helper():
    t, ran = gated()
    agent, _ = make_agent([], [t], approval_handler=auto_deny)
    assert (await agent.run_task("delete_records", {"table": "x"})).status is OutcomeStatus.DENIED


async def test_task_timeouts_do_not_count_approval_wait_time():
    """tool_timeout_sec limits the work, not the human."""
    t, ran = gated()

    async def slow_human(req):
        await asyncio.sleep(0.15)
        return True

    agent, _ = make_agent(
        [tool_call("delete_records", table="x"), "ok"],
        [t],
        approval_handler=slow_human,
        tool_timeout_sec=0.05,
    )
    await agent.run("go")
    assert ran == ["x"]


async def test_cancelling_a_queued_job_marks_it_cancelled():
    """Regression: a job cancelled before it starts must not stay 'queued' forever."""
    gate = asyncio.Event()
    agent, _ = make_agent([], [long_task(gate)], task_manager=TaskManager(max_concurrent=1))
    mgr = agent.task_manager
    await agent.run_task("build_report", {"name": "1"})
    j2 = (await agent.run_task("build_report", {"name": "2"})).job_id
    assert mgr.get(j2).status is JobStatus.QUEUED
    assert mgr.cancel(j2) is True
    job = await mgr.wait(j2, 2)
    assert job.status is JobStatus.CANCELLED and job.finished_at is not None
    await mgr.shutdown()
