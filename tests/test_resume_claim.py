"""An approval is saved BEFORE the action it permits runs, so it is auditable and cannot run twice."""

import pytest

from agentforge import (
    Agent,
    ApprovalDecision,
    EventKind,
    InMemoryAuditLog,
    MockLlm,
    PendingRequestsError,
    Runner,
    tool,
    tool_call,
)
from agentforge.hitl import decision_event, pause_for_human
from agentforge.sessions import InMemorySessionService

APP, USER, SID = "shop", "amy", "s1"


def build(sessions, replies, observe, audit=None):
    """A refund tool that, at the moment it runs, looks at what has already been stored."""

    @tool(requires_human_approval=True)
    async def issue_refund(order_id: str, amount: float) -> str:
        """Refund."""
        stored = await sessions.get_session(app_name=APP, user_id=USER, session_id=SID)
        observe["decision_already_saved"] = any(e.kind is EventKind.APPROVAL_DECISION for e in stored.events)
        if audit is not None:
            rows = await audit.query(session_id=SID, kinds=["approval_decision"])
            observe["decision_already_audited"] = bool(rows)
        observe["runs"] = observe.get("runs", 0) + 1
        return "refunded"

    agent = Agent(model=MockLlm(replies), name="eva", tools=[issue_refund], approval_handler=pause_for_human)
    return Runner(agent, app_name=APP, session_service=sessions, audit_log=audit)


async def test_the_decision_is_stored_and_audited_before_the_tool_runs(sessions):
    seen: dict = {}
    audit = InMemoryAuditLog()
    runner = build(sessions, [tool_call("issue_refund", order_id="A", amount=5.0), "done"], seen, audit)
    paused = await runner.run("go", user_id=USER, session_id=SID)
    assert seen == {}  # nothing ran while paused
    await runner.resume(
        {paused.pending[0].id: ApprovalDecision(approved=True, decided_by="meera")},
        session_id=SID,
        user_id=USER,
    )
    assert seen == {"decision_already_saved": True, "decision_already_audited": True, "runs": 1}


async def test_resume_yields_the_decision_first_then_the_results(sessions):
    runner = build(sessions, [tool_call("issue_refund", order_id="A", amount=5.0), "done"], {})
    paused = await runner.run("go", user_id=USER, session_id=SID)
    result = await runner.resume({paused.pending[0].id: True}, session_id=SID, user_id=USER)
    assert [e.kind for e in result.events] == [
        EventKind.APPROVAL_DECISION,
        EventKind.TOOL_RESULT,
        EventKind.MESSAGE,
    ]
    assert [e.kind for e in result.events].count(EventKind.APPROVAL_DECISION) == 1  # recorded once, not twice


async def test_a_denial_is_claimed_too(sessions):
    seen: dict = {}
    runner = build(sessions, [tool_call("issue_refund", order_id="A", amount=5.0), "ok"], seen)
    paused = await runner.run("go", user_id=USER, session_id=SID)
    await runner.resume(
        {paused.pending[0].id: ApprovalDecision(approved=False, reason="no")}, session_id=SID, user_id=USER
    )
    assert "runs" not in seen
    with pytest.raises(PendingRequestsError):  # and it cannot be answered a second time
        await runner.resume({paused.pending[0].id: True}, session_id=SID, user_id=USER)


async def test_crash_after_the_decision_is_saved_never_runs_the_tool_on_recovery(sessions):
    """The worst moment: approval saved, process dies before the tool finishes."""
    seen: dict = {}
    runner = build(
        sessions, [tool_call("issue_refund", order_id="A", amount=5.0), "I will check the order first."], seen
    )
    paused = await runner.run("go", user_id=USER, session_id=SID)
    request = paused.pending[0]
    # the claim is written, then the process dies (we simply never run the tool)
    session = await sessions.get_session(app_name=APP, user_id=USER, session_id=SID)
    await runner._record(
        session, decision_event("eva", request.id, request.tool, ApprovalDecision(approved=True))
    )

    assert await runner.pending(user_id=USER, session_id=SID) == []  # nobody is "waiting" any more
    assert await runner.needs_recovery(user_id=USER, session_id=SID)
    with pytest.raises(PendingRequestsError, match="cut off"):
        await runner.run("anything new", user_id=USER, session_id=SID)

    result = await runner.resume({}, session_id=SID, user_id=USER)
    assert "runs" not in seen  # at-most-once: the approved action was NOT blindly repeated
    tool_msg = next(e for e in result.events if e.kind is EventKind.TOOL_RESULT)
    assert "may or may not have run" in tool_msg.error
    assert result.text == "I will check the order first."
    assert not await runner.needs_recovery(user_id=USER, session_id=SID)


async def test_a_normal_session_never_looks_like_it_needs_recovery(sessions):
    runner = build(sessions, ["hello", "again"], {})
    assert not await runner.needs_recovery(user_id=USER, session_id="never-existed")
    await runner.run("hi", user_id=USER, session_id=SID)
    assert not await runner.needs_recovery(user_id=USER, session_id=SID)
    await runner.run("hi again", user_id=USER, session_id=SID)  # and ordinary chat is unaffected


async def test_losing_the_claim_changes_nothing_in_the_loser(persistent_sessions):
    """Two resumers: whoever loses the write must not run the tool or leave events behind."""
    svc = persistent_sessions
    seen: dict = {}
    r1 = build(svc, [tool_call("issue_refund", order_id="A", amount=5.0)], seen)
    paused = await r1.run("go", user_id=USER, session_id=SID)
    rid = paused.pending[0].id

    winner = build(svc, ["winner's answer"], seen)
    loser = build(svc, ["loser's answer"], seen)
    # the loser loaded the session BEFORE the winner claimed (simulates the race deterministically)
    stale = await svc.get_session(app_name=APP, user_id=USER, session_id=SID)
    await winner.resume({rid: True}, session_id=SID, user_id=USER)
    assert seen["runs"] == 1

    stale_runner = Runner(loser.agent, app_name=APP, session_service=_Stale(svc, stale))
    from agentforge import SessionConflictError

    with pytest.raises(SessionConflictError):
        await stale_runner.resume({rid: True}, session_id=SID, user_id=USER)
    assert seen["runs"] == 1  # the loser executed nothing
    final = await svc.get_session(app_name=APP, user_id=USER, session_id=SID)
    texts = [m.content for m in final.history() if m.role == "assistant" and m.content]
    assert texts == ["winner's answer"]


class _Stale(InMemorySessionService):
    """Hands out an out-of-date copy of a session once, as a slow server would have loaded it."""

    def __init__(self, real, stale):
        self._real, self._stale, self._served = real, stale, False

    async def get_session(self, **kw):
        if not self._served:
            self._served = True
            return self._stale
        return await self._real.get_session(**kw)

    async def append_event(self, session, event):
        await self._real.append_event(session, event)

    async def create_session(self, **kw):
        return await self._real.create_session(**kw)

    async def delete_session(self, **kw):
        await self._real.delete_session(**kw)

    async def list_sessions(self, **kw):
        return await self._real.list_sessions(**kw)
