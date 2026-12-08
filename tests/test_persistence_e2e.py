"""The point of Phase 5: kill the process mid-conversation, start a new one, carry on."""

import asyncio

import pytest

from agentforge import (
    Agent,
    ApprovalDecision,
    HashEmbedder,
    MockLlm,
    Runner,
    TaskManager,
    task,
    tool,
    tool_calls,
)
from agentforge.hitl import pause_for_human
from agentforge.storage.postgres import (
    PgVectorMemory,
    PostgresAuditLog,
    PostgresJobStore,
    PostgresSessionService,
)
from tests.backends import close_redis, open_postgres, open_redis, reopen_postgres

APP, USER, SID = "shop", "amy", "case-1"


def make_world(gate: asyncio.Event | None, calls: list):
    """The tools one process has. `gate` holds the background job open until released."""

    @tool(requires_human_approval=True)
    def issue_refund(order_id: str, amount: float) -> str:
        """Refund an order."""
        calls.append(("refund", order_id, amount))
        return f"refunded Rs {amount:g} on {order_id}"

    @task(idempotent=True, is_async=True)
    async def build_report(day: str) -> dict:
        """Slow report."""
        calls.append(("report-started", day))
        if gate is not None:
            await gate.wait()
        calls.append(("report-finished", day))
        return {"day": day, "rows": 42}

    return issue_refund, build_report


async def start_process(sessions_kind, *, db=None, replies, gate, calls, redis_prefix=None):
    """Everything a freshly started server would build: connections, stores, agent, runner."""
    db = db or await reopen_postgres()
    redis = None
    if sessions_kind == "redis":
        redis = await open_redis(prefix=redis_prefix)  # a restarted server uses the same keyspace
        sessions = redis
    else:
        sessions = PostgresSessionService(db)
    memory = await PgVectorMemory.create(db, HashEmbedder(64))
    manager = TaskManager(store=PostgresJobStore(db), lease_sec=0.3)
    refund, report = make_world(gate, calls)
    agent = Agent(
        model=MockLlm(replies),
        name="eva",
        tools=[refund, report],
        memory=memory,
        task_manager=manager,
        approval_handler=pause_for_human,
    )
    runner = Runner(agent, app_name=APP, session_service=sessions, audit_log=PostgresAuditLog(db))
    return runner, agent, manager, memory, db, redis


@pytest.mark.parametrize("sessions_kind", ["postgres", "redis"])
async def test_a_run_survives_the_process_dying(sessions_kind):
    calls: list = []
    db1 = await open_postgres(dimensions=64)

    # ---------------- process 1: starts a turn, gets paused, then "crashes" ----------------------------
    gate = asyncio.Event()  # never opened: the job is still running when the process dies
    runner1, agent1, manager1, _, _, redis1 = await start_process(
        sessions_kind,
        db=db1,
        gate=gate,
        calls=calls,
        replies=[
            tool_calls(
                ("save_memory", {"text": "Amy prefers thin crust"}),
                ("build_report", {"day": "2026-10-15"}),
                ("issue_refund", {"order_id": "A-101", "amount": 900.0}),
            )
        ],
    )
    paused = await runner1.run(
        "refund A-101, rebuild the report, and remember I like thin crust", user_id=USER, session_id=SID
    )
    assert paused.interrupted and calls == [
        ("report-started", "2026-10-15")
    ]  # refund NOT run: waiting on a human
    (request,) = paused.pending
    (job,) = manager1.list(user_id=USER)

    # a real crash: nothing is cleaned up, nothing is saved on the way out
    prefix = redis1._prefix if redis1 is not None else None
    if redis1 is not None:
        await redis1.close()  # the connection drops; the data stays in Redis
    job._lost = True
    job._handle.cancel()
    await asyncio.gather(job._handle, return_exceptions=True)
    await db1.close()
    if redis1 is None:
        assert (await PostgresJobStore(await reopen_postgres()).get(job.id)).status.value == "running"
    await asyncio.sleep(0.5)  # the dead worker's lease runs out

    # ---------------- process 2: brand new connections and objects -----------------------------------------
    calls2: list = []
    runner2, agent2, manager2, memory2, db2, redis2 = await start_process(
        sessions_kind,
        gate=None,
        calls=calls2,
        redis_prefix=prefix,
        replies=["Refunded Rs 10 on A-101 after the manager lowered it. Your report is being rebuilt."],
    )
    try:
        waiting = await runner2.pending(user_id=USER, session_id=SID)
        assert [p.id for p in waiting] == [request.id] and waiting[0].tool == "issue_refund"  # still there

        result = await runner2.resume(
            {
                request.id: ApprovalDecision(
                    approved=True, decided_by="meera", edited_arguments={"order_id": "A-101", "amount": 10.0}
                )
            },
            session_id=SID,
            user_id=USER,
        )
        assert not result.interrupted and result.text.startswith("Refunded Rs 10")
        assert ("refund", "A-101", 10.0) in calls2  # ran in the NEW process, with the human's edit
        assert not any(c[0] == "refund" for c in calls)  # and never in the old one

        # the background job was taken over and re-run, because it is idempotent
        recovered = await manager2.wait(job.id, 3)
        assert recovered.status.value == "succeeded" and ("report-finished", "2026-10-15") in calls2
        assert (await manager2.find(job.id, user_id=USER)).to_dict()[
            "result"
        ] == '{"day": "2026-10-15", "rows": 42}'

        # what the agent remembered before the crash is still there
        hits = await memory2.search(app_name=APP, user_id=USER, query="which crust")
        assert hits[0].content == "Amy prefers thin crust"

        # the model's view of the conversation is valid and complete (assistant call -> every result)
        history = (
            await runner2.session_service.get_session(app_name=APP, user_id=USER, session_id=SID)
        ).history()
        assert [m.role for m in history] == ["user", "assistant", "tool", "tool", "tool", "assistant"]
        assert {m.name for m in history if m.role == "tool"} == {
            "save_memory",
            "build_report",
            "issue_refund",
        }

        # one continuous audit trail across both processes, with the human's decision in it
        trail = await PostgresAuditLog(db2).query(session_id=SID)
        kinds = [r.kind for r in trail]
        for needed in ("tool_call", "memory_saved", "approval_request", "interrupt", "approval_decision"):
            assert needed in kinds
        assert kinds.index("interrupt") < kinds.index("approval_decision")  # pause came first, decision later
        decision = next(r for r in trail if r.kind == "approval_decision")
        assert (
            decision.summary["decided_by"] == "meera"
            and decision.summary["edited_arguments"]["amount"] == 10.0
        )
        assert kinds[-1] == "message"
    finally:
        await manager2.shutdown()
        await db2.close()
        if redis2 is not None:
            await close_redis(redis2)


@pytest.mark.parametrize("servers", [2, 8])
async def test_many_servers_resuming_one_approval_run_the_action_exactly_once(servers):
    """A double-clicked Approve button, or a retry storm: the refund must happen once."""
    from agentforge import PendingRequestsError, SessionConflictError, UnknownRequestError

    db = await open_postgres(dimensions=64)
    calls: list = []
    try:
        first, *_ = await start_process(
            "postgres",
            db=db,
            gate=None,
            calls=calls,
            replies=[tool_calls(("issue_refund", {"order_id": "A", "amount": 5.0}))],
        )
        paused = await first.run("refund", user_id=USER, session_id=SID)
        rid = paused.pending[0].id

        async def server(i):
            r, *_ = await start_process("postgres", db=db, gate=None, calls=calls, replies=[f"done by {i}"])
            return await r.resume({rid: True}, session_id=SID, user_id=USER)

        results = await asyncio.gather(*(server(i) for i in range(servers)), return_exceptions=True)
        winners = [r for r in results if not isinstance(r, Exception)]
        assert len(winners) == 1
        for loser in (r for r in results if isinstance(r, Exception)):
            assert isinstance(loser, (SessionConflictError, PendingRequestsError, UnknownRequestError)), loser
        assert sum(c[0] == "refund" for c in calls) == 1  # THE point: executed once, never twice
        history = (
            await PostgresSessionService(db).get_session(app_name=APP, user_id=USER, session_id=SID)
        ).history()
        assert [m.role for m in history].count("assistant") == 2  # one final answer, not several
    finally:
        await db.close()
