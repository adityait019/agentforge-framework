import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from agentforge import Agent, InMemoryJobStore, MockLlm, Runner, TaskManager, ToolContext, task, tool_call
from agentforge.sessions import InMemorySessionService
from agentforge.storage.postgres import PostgresJobStore
from agentforge.tasks import Job, JobStatus
from tests.backends import open_postgres

NOW = lambda: datetime.now(UTC)  # noqa: E731


@pytest.fixture(params=["memory", "postgres"])
async def store(request):
    if request.param == "memory":
        yield InMemoryJobStore()
    else:
        db = await open_postgres()
        yield PostgresJobStore(db)
        await db.close()


def ctx(user="amy", session="s1"):
    return ToolContext(
        state={}, app_name="shop", user_id=user, session_id=session, agent_name="eva", tool_call_id="c1"
    )


def orphan(
    job_id="job_dead", task_name="slow", worker="dead-worker", status="running", args=None, expired=True
):
    return Job(
        id=job_id,
        task=task_name,
        user_id="amy",
        session_id="s1",
        app_name="shop",
        arguments=args or {"n": 1},
        status=JobStatus(status),
        worker_id=worker,
        lease_until=NOW() + timedelta(seconds=-30 if expired else 30),
        started_at=NOW(),
    )


# ---- the store's own rules -----------------------------------------------------------------------


async def test_save_roundtrip_and_ownership_guard(store):
    job = orphan(worker="w1", expired=False)
    assert await store.save(job) is True
    got = await store.get("job_dead")
    assert (got.task, got.user_id, got.arguments, got.status, got.worker_id) == (
        "slow",
        "amy",
        {"n": 1},
        JobStatus.RUNNING,
        "w1",
    )
    job.status, job.result_text = JobStatus.SUCCEEDED, "42"
    assert await store.save(job) is True and (await store.get("job_dead")).result_text == "42"
    intruder = orphan(worker="w2")  # same id, different worker: must not overwrite
    intruder.status, intruder.error = JobStatus.FAILED, "forged"
    assert await store.save(intruder) is False
    assert (await store.get("job_dead")).status is JobStatus.SUCCEEDED
    assert await store.get("nope") is None


async def test_list_filters_by_user_newest_first(store):
    a, b, c = orphan("job_a"), orphan("job_b"), orphan("job_c")
    a.created_at = NOW() - timedelta(minutes=2)
    b.created_at = NOW() - timedelta(minutes=1)
    c.user_id = "bob"
    for j in (a, b, c):
        await store.save(j)
    assert [j.id for j in await store.list_jobs(user_id="amy")] == ["job_b", "job_a"]
    assert len(await store.list_jobs()) == 3 and len(await store.list_jobs(limit=1)) == 1


async def test_claim_takes_only_expired_active_jobs_and_changes_the_owner(store):
    await store.save(orphan("job_dead"))
    await store.save(orphan("job_alive", worker="live", expired=False))
    await store.save(orphan("job_done", status="succeeded"))
    got = await store.claim_orphans(worker_id="me", now=NOW(), lease_sec=30)
    assert [j.id for j in got] == ["job_dead"] and got[0].worker_id == "me"
    assert (await store.get("job_dead")).worker_id == "me"
    assert await store.claim_orphans(worker_id="me2", now=NOW(), lease_sec=30) == []  # already taken
    # the previous owner can no longer write or renew
    old = orphan("job_dead", worker="dead-worker")
    old.status = JobStatus.FAILED
    assert await store.save(old) is False
    assert await store.renew_lease("job_dead", worker_id="dead-worker", lease_until=NOW()) is False
    assert (
        await store.renew_lease("job_dead", worker_id="me", lease_until=NOW() + timedelta(seconds=9)) is True
    )


async def test_two_workers_claiming_at_once_never_share_a_job(store):
    for i in range(12):
        await store.save(orphan(f"job_{i:02}"))
    a, b = await asyncio.gather(
        store.claim_orphans(worker_id="A", now=NOW(), lease_sec=30, limit=12),
        store.claim_orphans(worker_id="B", now=NOW(), lease_sec=30, limit=12),
    )
    ids_a, ids_b = {j.id for j in a}, {j.id for j in b}
    assert not ids_a & ids_b and len(ids_a | ids_b) == 12


# ---- the manager on top of a store ------------------------------------------------------------------------


def ran_to_completion(ran) -> bool:
    return any(r[0] == "finished" for r in ran)


def make_tasks(gate: asyncio.Event | None = None, ran=None):
    ran = ran if ran is not None else []

    @task(idempotent=True, is_async=True)
    async def slow(n: int, c: ToolContext) -> dict:
        """Idempotent and slow."""
        ran.append(("slow", n, dict(c.state)))
        if gate:
            await gate.wait()
        ran.append(("finished", n))
        return {"n": n}

    @task(is_async=True)  # NOT idempotent
    async def charge(n: int) -> dict:
        """Has side effects."""
        ran.append(("charge", n))
        return {"charged": n}

    return slow, charge, ran


async def test_job_lifecycle_is_saved_and_readable_by_a_new_process(store):
    slow, _, _ = make_tasks()
    manager = TaskManager(store=store, worker_id="w1")
    job = await manager.asubmit(slow, {"n": 7}, ctx())
    assert (await store.get(job.id)).status in (JobStatus.QUEUED, JobStatus.RUNNING)  # saved BEFORE it ran
    await manager.wait(job.id, 2)
    saved = await store.get(job.id)
    assert saved.status is JobStatus.SUCCEEDED and saved.result_text == '{"n": 7}' and saved.finished_at

    restarted = TaskManager(store=store, worker_id="w2")  # a new process: no memory of the job
    assert restarted.get(job.id) is None
    found = await restarted.find(job.id, user_id="amy")
    assert found.to_dict()["result"] == '{"n": 7}'
    assert await restarted.find(job.id, user_id="eve") is None  # still private to its user
    assert [j.id for j in await restarted.alist(user_id="amy")] == [job.id]


async def test_recovery_reruns_idempotent_fails_the_rest(store):
    slow, charge, ran = make_tasks()
    await store.save(orphan("job_idem", "slow", args={"n": 5}))
    await store.save(orphan("job_unsafe", "charge", args={"n": 9}))
    await store.save(orphan("job_gone", "deleted_task"))
    manager = TaskManager(store=store, worker_id="new")

    async def context_for(job):
        return ctx()

    report = await manager.recover({"slow": slow, "charge": charge}, context_for=context_for)
    assert report.rerun == ["job_idem"] and sorted(report.failed) == ["job_gone", "job_unsafe"]
    await manager.wait("job_idem", 2)
    assert (await store.get("job_idem")).status is JobStatus.SUCCEEDED
    assert ("charge", 9) not in ran  # the unsafe one was NOT run again
    unsafe = await store.get("job_unsafe")
    assert unsafe.status is JobStatus.FAILED and "not safe to re-run" in unsafe.error
    assert "no longer exists" in (await store.get("job_gone")).error
    assert (await manager.find("job_unsafe")).to_dict()["status"] == "failed"  # the model can see why


async def test_rerun_can_be_switched_off(store):
    slow, _, ran = make_tasks()
    await store.save(orphan("job_idem", "slow"))

    async def context_for(job):
        return ctx()

    report = await TaskManager(store=store).recover(
        {"slow": slow}, context_for=context_for, rerun_idempotent=False
    )
    assert report.rerun == [] and report.failed == ["job_idem"] and ran == []


async def test_a_live_worker_keeps_its_job_with_heartbeats(store):
    gate = asyncio.Event()
    slow, _, _ = make_tasks(gate)
    a = TaskManager(store=store, worker_id="A", lease_sec=0.3)
    job = await a.asubmit(slow, {"n": 1}, ctx())
    first = (await store.get(job.id)).lease_until
    await asyncio.sleep(0.9)  # three lease lengths
    assert (await store.get(job.id)).lease_until > first  # renewed while running
    b = TaskManager(store=store, worker_id="B", lease_sec=0.3)

    async def context_for(j):
        return ctx()

    report = await b.recover({"slow": slow}, context_for=context_for)
    assert report.rerun == [] and report.failed == []  # B must not steal a healthy job
    gate.set()
    assert (await a.wait(job.id, 2)).status is JobStatus.SUCCEEDED


async def test_a_worker_that_lost_its_lease_stops_and_does_not_clobber_the_new_owner(store):
    gate = asyncio.Event()
    slow, _, ran = make_tasks(gate)
    a = TaskManager(store=store, worker_id="A", lease_sec=0.3)
    job = await a.asubmit(slow, {"n": 1}, ctx())
    await asyncio.sleep(0.05)
    # simulate a long stall on A: its lease lapsed and B took the job over
    saved = await store.get(job.id)
    saved.lease_until = NOW() - timedelta(seconds=5)
    saved.worker_id = "A"
    await store.save(saved)
    stolen = await store.claim_orphans(worker_id="B", now=NOW(), lease_sec=30)
    assert [j.id for j in stolen] == [job.id]
    await asyncio.sleep(0.5)  # A's next heartbeat finds it no longer owns the job
    mine = a.get(job.id)
    assert mine._lost is True  # A noticed it lost ownership...
    assert mine._handle.done() and not ran_to_completion(ran)  # ...and stopped working on it
    after = await store.get(job.id)
    assert after.worker_id == "B" and after.status is JobStatus.RUNNING  # A did not overwrite B's record
    gate.set()


async def test_graceful_shutdown_can_hand_jobs_to_the_next_process(store):
    gate = asyncio.Event()
    slow, _, _ = make_tasks(gate)
    a = TaskManager(store=store, worker_id="A")
    job = await a.asubmit(slow, {"n": 1}, ctx())
    await asyncio.sleep(0.05)
    await a.shutdown(release=True)  # rolling deploy
    left = await store.get(job.id)
    assert left.status is JobStatus.RUNNING and left.lease_until < NOW()  # unfinished, immediately claimable
    b = TaskManager(store=store, worker_id="B")

    async def context_for(j):
        return ctx()

    gate.set()
    report = await b.recover({"slow": slow}, context_for=context_for)
    assert report.rerun == [job.id]
    assert (await b.wait(job.id, 2)).status is JobStatus.SUCCEEDED


async def test_plain_shutdown_marks_jobs_cancelled(store):
    gate = asyncio.Event()
    slow, _, _ = make_tasks(gate)
    a = TaskManager(store=store, worker_id="A")
    job = await a.asubmit(slow, {"n": 1}, ctx())
    await asyncio.sleep(0.05)
    await a.shutdown()
    assert (await store.get(job.id)).status is JobStatus.CANCELLED


# ---- the agent does it all at startup -----------------------------------------------------------------------


async def test_agent_recovers_jobs_when_the_runner_starts_and_gives_them_session_state(store):
    slow, charge, ran = make_tasks()
    sessions = InMemorySessionService()
    await sessions.create_session(app_name="shop", user_id="amy", session_id="s1", state={"cart": "pizza"})
    await store.save(orphan("job_idem", "slow", args={"n": 3}))
    await store.save(orphan("job_unsafe", "charge", args={"n": 4}))

    manager = TaskManager(store=store, worker_id="after-restart")
    agent = Agent(model=MockLlm(["hello"]), name="eva", tools=[slow, charge], task_manager=manager)
    runner = Runner(agent, app_name="shop", session_service=sessions)
    assert (await store.get("job_idem")).worker_id == "dead-worker"  # nothing recovered yet
    await runner.run("hi", user_id="amy", session_id="s1")  # first run triggers startup
    await manager.wait("job_idem", 2)
    assert (await store.get("job_idem")).status is JobStatus.SUCCEEDED
    assert ("slow", 3, {"cart": "pizza"}) in ran  # the re-run saw the session's state
    assert (await store.get("job_unsafe")).status is JobStatus.FAILED


async def test_get_task_status_tool_reads_jobs_from_before_the_restart(store):
    slow, _, _ = make_tasks()
    first = TaskManager(store=store, worker_id="w1")
    job = await first.asubmit(slow, {"n": 11}, ctx())
    await first.wait(job.id, 2)

    agent = Agent(
        model=MockLlm([tool_call("get_task_status", job_id=job.id), "It finished."]),
        name="eva",
        tools=[slow],
        task_manager=TaskManager(store=store, worker_id="w2"),
    )
    result = await agent.run("how is my job?", user_id="amy")
    tool_msg = next(e for e in result.events if e.kind.value == "tool_result")
    assert '"status": "succeeded"' in tool_msg.text and '{\\"n\\": 11}' in tool_msg.text

    other = Agent(
        model=MockLlm([tool_call("get_task_status", job_id=job.id), "x"]),
        name="eva",
        tools=[slow],
        task_manager=TaskManager(store=store),
    )
    r2 = await other.run("peek", user_id="eve")  # someone else's job
    assert "not_found" in next(e for e in r2.events if e.kind.value == "tool_result").text


async def test_without_a_store_nothing_changes():
    slow, _, _ = make_tasks()
    m = TaskManager()
    job = await m.asubmit(slow, {"n": 1}, ctx())
    assert (await m.wait(job.id, 2)).status is JobStatus.SUCCEEDED
    assert await m.find(job.id) is job and (await m.recover({}, context_for=lambda j: None)).rerun == []
