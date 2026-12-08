"""One contract, three stores: in-memory, Redis, Postgres."""

import asyncio

import pytest

from agentforge import Event, EventKind, Message, SessionConflictError, SessionError
from agentforge.events import EventKind as K
from agentforge.models import ToolCall, Usage
from agentforge.models.base import ToolCall as TC


def msg_event(text, author="user"):
    return Event(author=author, kind=EventKind.MESSAGE, message=Message.user(text))


KEY = dict(app_name="app", user_id="u1")


async def test_create_get_roundtrip(sessions):
    s = await sessions.create_session(**KEY, session_id="s1", state={"cart": ["a"], "n": 2})
    got = await sessions.get_session(**KEY, session_id="s1")
    assert got.id == "s1" and got.state == {"cart": ["a"], "n": 2} and got.events == []
    assert got.created_at.tzinfo is not None and abs((got.created_at - s.created_at).total_seconds()) < 1


async def test_missing_and_duplicate(sessions):
    assert await sessions.get_session(**KEY, session_id="nope") is None
    await sessions.create_session(**KEY, session_id="s1")
    with pytest.raises(SessionError, match="already exists"):
        await sessions.create_session(**KEY, session_id="s1")


async def test_generated_ids_are_unique(sessions):
    a = await sessions.create_session(**KEY)
    b = await sessions.create_session(**KEY)
    assert a.id != b.id and a.id.startswith("ses_")


async def test_events_keep_their_order_and_every_field(sessions):
    s = await sessions.create_session(**KEY, session_id="s1")
    events = [
        msg_event("hello"),
        Event(
            author="eva",
            kind=K.TOOL_CALL,
            usage=Usage(prompt_tokens=3, completion_tokens=4, total_tokens=7),
            message=Message.assistant(
                tool_calls=[TC(id="c1", name="get_order", arguments={"id": "A-1", "n": [1, 2]})]
            ),
        ),
        Event(
            author="eva",
            kind=K.APPROVAL_REQUEST,
            data={"id": "r1", "tool": "refund", "arguments": {"amount": 600.5}},
        ),
        Event(
            author="eva",
            kind=K.TOOL_RESULT,
            message=Message.tool_result(ToolCall(id="c1", name="get_order"), "ünïcode ✓ ₹"),
            error="boom",
            data={"attempts": 2},
        ),
        Event(author="eva", kind=K.MESSAGE, message=Message.assistant("done"), is_final=True),
    ]
    for e in events:
        await sessions.append_event(s, e)
    assert [e.id for e in s.events] == [e.id for e in events]  # the object you hold is updated too
    got = await sessions.get_session(**KEY, session_id="s1")
    assert [e.model_dump() for e in got.events] == [e.model_dump() for e in events]
    assert got.history()[-1].content == "done"


async def test_state_is_saved_with_each_append(sessions):
    s = await sessions.create_session(**KEY, session_id="s1")
    s.state["last_order"] = "A-100"  # tools mutate state in place
    await sessions.append_event(s, msg_event("x"))
    s.state["items"] = 3
    await sessions.append_event(s, msg_event("y"))
    got = await sessions.get_session(**KEY, session_id="s1")
    assert got.state == {"last_order": "A-100", "items": 3}
    assert got.updated_at >= got.created_at


async def test_users_and_apps_are_isolated_even_with_the_same_session_id(sessions):
    a = await sessions.create_session(app_name="app", user_id="amy", session_id="same")
    b = await sessions.create_session(app_name="app", user_id="bob", session_id="same")
    c = await sessions.create_session(app_name="other", user_id="amy", session_id="same")
    await sessions.append_event(a, msg_event("amy's secret"))
    assert (await sessions.get_session(app_name="app", user_id="bob", session_id="same")).events == []
    assert (await sessions.get_session(app_name="other", user_id="amy", session_id="same")).events == []
    assert len((await sessions.get_session(app_name="app", user_id="amy", session_id="same")).events) == 1
    assert b.id == c.id == "same"


@pytest.mark.parametrize(
    "sid", ["has:colon", "slash/and\\back", "with space", "ünï-çødé", "a{b}c", "x" * 200, "pct%20x"]
)
async def test_awkward_ids_are_safe(sessions, sid):
    s = await sessions.create_session(**KEY, session_id=sid, state={"k": 1})
    await sessions.append_event(s, msg_event("hi"))
    got = await sessions.get_session(**KEY, session_id=sid)
    assert got.id == sid and len(got.events) == 1
    assert (await sessions.get_session(**KEY, session_id=sid + "x")) is None


async def test_list_sessions_orders_by_recent_activity_and_counts_events(sessions):
    a = await sessions.create_session(**KEY, session_id="a")
    b = await sessions.create_session(**KEY, session_id="b")
    await sessions.create_session(app_name="app", user_id="someone-else", session_id="z")
    await sessions.append_event(a, msg_event("1"))
    await sessions.append_event(a, msg_event("2"))
    await asyncio.sleep(0.01)
    await sessions.append_event(b, msg_event("3"))
    listed = await sessions.list_sessions(**KEY)
    assert [(x.session_id, x.events) for x in listed] == [("b", 1), ("a", 2)]
    assert len(await sessions.list_sessions(**KEY, limit=1)) == 1


async def test_delete(sessions):
    s = await sessions.create_session(**KEY, session_id="s1")
    await sessions.append_event(s, msg_event("x"))
    await sessions.delete_session(**KEY, session_id="s1")
    assert await sessions.get_session(**KEY, session_id="s1") is None
    assert await sessions.list_sessions(**KEY) == []
    await sessions.delete_session(**KEY, session_id="s1")  # deleting twice is fine
    await sessions.create_session(**KEY, session_id="s1")  # and the id can be reused


# ---- only stores that are shared between processes ------------------------------------------------


async def test_a_second_writer_gets_a_conflict_not_a_silent_interleave(persistent_sessions):
    svc = persistent_sessions
    await svc.create_session(**KEY, session_id="s1")
    run_a = await svc.get_session(**KEY, session_id="s1")  # two processes load the same session
    run_b = await svc.get_session(**KEY, session_id="s1")
    await svc.append_event(run_a, msg_event("from A"))
    with pytest.raises(SessionConflictError, match="another run"):
        await svc.append_event(run_b, msg_event("from B"))
    assert len(run_b.events) == 0  # the loser's in-memory copy was not changed
    final = await svc.get_session(**KEY, session_id="s1")
    assert [e.text for e in final.events] == ["from A"]  # exactly one writer won
    run_b = await svc.get_session(**KEY, session_id="s1")  # reload, then it can continue
    await svc.append_event(run_b, msg_event("from B, retried"))
    assert len((await svc.get_session(**KEY, session_id="s1")).events) == 2


async def test_concurrent_appends_exactly_one_wins_per_position(persistent_sessions):
    svc = persistent_sessions
    await svc.create_session(**KEY, session_id="s1")
    copies = [await svc.get_session(**KEY, session_id="s1") for _ in range(8)]
    results = await asyncio.gather(
        *(svc.append_event(c, msg_event(f"w{i}")) for i, c in enumerate(copies)), return_exceptions=True
    )
    assert sum(r is None for r in results) == 1
    assert all(isinstance(r, SessionConflictError) for r in results if r is not None)
    assert len((await svc.get_session(**KEY, session_id="s1")).events) == 1


async def test_state_that_cannot_be_stored_is_rejected_clearly_and_changes_nothing(persistent_sessions):
    svc = persistent_sessions
    s = await svc.create_session(**KEY, session_id="s1", state={"ok": 1})
    s.state["handle"] = object()
    with pytest.raises(SessionError, match="'handle' cannot be stored"):
        await svc.append_event(s, msg_event("x"))
    assert len(s.events) == 0 and (await svc.get_session(**KEY, session_id="s1")).events == []
    del s.state["handle"]
    await svc.append_event(s, msg_event("x"))  # recovers once the state is clean
    assert len((await svc.get_session(**KEY, session_id="s1")).events) == 1


async def test_dates_and_nested_data_in_state_survive(persistent_sessions):
    from datetime import UTC, datetime

    s = await persistent_sessions.create_session(
        **KEY,
        session_id="s1",
        state={"when": datetime(2026, 1, 2, tzinfo=UTC), "deep": {"a": [1, {"b": None}]}},
    )
    got = await persistent_sessions.get_session(**KEY, session_id="s1")
    assert got.state["deep"] == {"a": [1, {"b": None}]} and got.state["when"].startswith("2026-01-02")
    assert s.state["deep"] == got.state["deep"]


async def test_appending_to_a_deleted_session_fails_clearly(persistent_sessions):
    svc = persistent_sessions
    s = await svc.create_session(**KEY, session_id="s1")
    await svc.delete_session(**KEY, session_id="s1")
    with pytest.raises(SessionError, match="no longer exists"):
        await svc.append_event(s, msg_event("x"))


async def test_a_large_conversation_roundtrips(persistent_sessions):
    svc = persistent_sessions
    s = await svc.create_session(**KEY, session_id="big")
    for i in range(150):
        await svc.append_event(s, msg_event(f"message {i} " + "x" * 200))
    got = await svc.get_session(**KEY, session_id="big")
    assert [e.text[:12] for e in got.events][:3] == ["message 0 xx", "message 1 xx", "message 2 xx"]
    assert len(got.events) == 150 and got.events[-1].text.startswith("message 149")


async def test_redis_sessions_expire_and_activity_extends_them():
    from tests.backends import close_redis, open_redis

    svc = await open_redis(ttl_sec=2)
    try:
        s = await svc.create_session(**KEY, session_id="s1")
        await asyncio.sleep(1.2)
        await svc.append_event(s, msg_event("still here"))  # activity renews the clock
        await asyncio.sleep(1.2)
        assert await svc.get_session(**KEY, session_id="s1") is not None  # 2.4 s old, but renewed
        await asyncio.sleep(2.3)
        assert await svc.get_session(**KEY, session_id="s1") is None
        assert await svc.list_sessions(**KEY) == []  # and the index is tidied
    finally:
        await close_redis(svc)
