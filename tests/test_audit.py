import json
from datetime import UTC, datetime

import pytest

from agentforge import (
    Agent,
    ApprovalDecision,
    EventKind,
    InMemoryAuditLog,
    MockLlm,
    Runner,
    redact,
    tool,
    tool_call,
)
from agentforge.audit import REDACTED, summarize
from agentforge.events import Event
from agentforge.hitl import pause_for_human
from agentforge.models import Message
from agentforge.storage.postgres import PostgresAuditLog
from tests.backends import open_postgres


@pytest.fixture(params=["memory", "postgres"])
async def audit(request):
    if request.param == "memory":
        yield InMemoryAuditLog()
    else:
        db = await open_postgres()
        yield PostgresAuditLog(db)
        await db.close()


# ---- redaction ---------------------------------------------------------------------------------


def test_redact_hides_secrets_but_not_lookalikes():
    out = redact(
        {
            "password": "p",
            "Authorization": "Bearer x",
            "openai_api_key": "sk",
            "api-key": "k",
            "user": {"token": "t", "max_tokens": 50, "tokens_used": 3},
            "list": [{"client_secret": "s"}, {"name": "ok"}],
            "amount": 5,
        }
    )
    assert out["password"] == out["Authorization"] == out["openai_api_key"] == out["api-key"] == REDACTED
    assert out["user"] == {"token": REDACTED, "max_tokens": 50, "tokens_used": 3}
    assert out["list"] == [{"client_secret": REDACTED}, {"name": "ok"}] and out["amount"] == 5


def test_redact_does_not_mutate_its_input():
    data = {"password": "p", "nested": {"token": "t"}}
    redact(data)
    assert data == {"password": "p", "nested": {"token": "t"}}


# ---- what is kept ------------------------------------------------------------------------------


def test_summaries_keep_decisions_but_not_content():
    from agentforge.models import ToolCall

    chat = Event(
        author="user", kind=EventKind.MESSAGE, message=Message.user("my card is 4111 1111 1111 1111")
    )
    assert summarize(chat) == {"role": "user", "chars": 30}
    assert "4111" not in json.dumps(summarize(chat))

    call = Event(
        author="eva",
        kind=EventKind.TOOL_CALL,
        message=Message.assistant(
            tool_calls=[ToolCall(id="c1", name="login", arguments={"user": "amy", "password": "hunter2"})]
        ),
    )
    s = summarize(call)
    assert s["calls"][0]["arguments"] == {"user": "amy", "password": REDACTED}

    result = Event(
        author="eva",
        kind=EventKind.TOOL_RESULT,
        error="boom",
        data={"attempts": 2},
        message=Message.tool_result(ToolCall(id="c1", name="login"), "secret output"),
    )
    s = summarize(result)
    assert s["tool"] == "login" and s["chars"] == 13 and len(s["sha256"]) == 64 and s["attempts"] == 2
    assert "secret output" not in json.dumps(s)

    answer = Event(
        author="eva", kind=EventKind.INPUT_RESPONSE, data={"request_id": "r", "answer": "my address"}
    )
    assert summarize(answer) == {"request_id": "r", "answer_chars": 10}

    decision = Event(
        author="eva",
        kind=EventKind.APPROVAL_DECISION,
        data={
            "approval_id": "a",
            "approved": True,
            "decided_by": "meera",
            "edited_arguments": {"amount": 300, "api_key": "x"},
        },
    )
    d = summarize(decision)
    assert d["decided_by"] == "meera" and d["edited_arguments"] == {"amount": 300, "api_key": REDACTED}


# ---- storage -------------------------------------------------------------------------------------


def make_agent(replies, **kw):
    @tool(requires_human_approval=True)
    def refund(order_id: str, amount: float, password: str = "") -> str:
        """Refund."""
        return f"refunded {amount}"

    return Agent(model=MockLlm(replies), name="eva", tools=[refund], **kw)


async def test_a_whole_run_is_recorded_in_order(audit):
    async def approve(req):
        return ApprovalDecision(
            approved=True, decided_by="meera", edited_arguments={"order_id": "A", "amount": 10.0}
        )

    agent = make_agent(
        [tool_call("refund", order_id="A", amount=900.0, password="hunter2"), "Done."],
        approval_handler=approve,
    )
    runner = Runner(agent, app_name="shop", audit_log=audit)
    await runner.run("refund A please, my card is 4111", user_id="amy", session_id="s1")

    rows = await audit.query(session_id="s1")
    assert [r.kind for r in rows] == [
        "message",
        "tool_call",
        "approval_request",
        "approval_decision",
        "tool_result",
        "message",
    ]
    assert all(r.app_name == "shop" and r.user_id == "amy" for r in rows)
    assert [r.id for r in rows] == sorted(r.id for r in rows)
    blob = json.dumps([r.summary for r in rows])
    assert "hunter2" not in blob and "4111" not in blob and "Done." not in blob  # no secrets, no chat text
    assert next(r for r in rows if r.kind == "approval_decision").summary["decided_by"] == "meera"
    assert next(r for r in rows if r.kind == "approval_request").summary["arguments"]["password"] == REDACTED


async def test_queries_filter(audit):
    agent = make_agent(["a", "b"])
    runner = Runner(agent, app_name="shop", audit_log=audit)
    await runner.run("hi", user_id="amy", session_id="s1")
    t = datetime.now(UTC)
    await runner.run("hi", user_id="bob", session_id="s2")
    assert {r.user_id for r in await audit.query(user_id="amy")} == {"amy"}
    assert {r.session_id for r in await audit.query(session_id="s2")} == {"s2"}
    assert {r.kind for r in await audit.query(kinds=["message"])} == {"message"}
    assert {r.user_id for r in await audit.query(since=t)} == {"bob"}
    assert await audit.query(app_name="other") == []
    assert len(await audit.query(limit=1)) == 1


async def test_pause_and_resume_leave_a_complete_trail(audit):
    agent = make_agent(
        [tool_call("refund", order_id="A", amount=5.0), "ok"], approval_handler=pause_for_human
    )
    runner = Runner(agent, app_name="shop", audit_log=audit)
    paused = await runner.run("go", user_id="amy", session_id="s1")
    await runner.resume(
        {paused.pending[0].id: ApprovalDecision(approved=False, reason="no", decided_by="meera")},
        session_id="s1",
        user_id="amy",
    )
    kinds = [r.kind for r in await audit.query(session_id="s1")]
    assert kinds == [
        "message",
        "tool_call",
        "approval_request",
        "interrupt",
        "approval_decision",
        "tool_result",
        "message",
    ]


async def test_audit_failure_stops_the_run_by_default_or_is_logged_if_asked(caplog):
    class Broken(InMemoryAuditLog):
        async def record(self, **kw):
            raise RuntimeError("audit db down")

    with pytest.raises(RuntimeError, match="audit db down"):
        await Runner(make_agent(["x"]), audit_log=Broken()).run("hi")
    result = await Runner(make_agent(["x"]), audit_log=Broken(), audit_failure="log").run("hi")
    assert result.text == "x" and "audit log write failed" in caplog.text
    from agentforge import ConfigurationError

    with pytest.raises(ConfigurationError):
        Runner(make_agent([]), audit_failure="ignore")


# ---- the database makes the audit table append-only --------------------------------------------------------


async def test_postgres_rejects_changes_to_audit_rows():
    asyncpg = pytest.importorskip("asyncpg")
    db = await open_postgres()
    try:
        log = PostgresAuditLog(db)
        await Runner(make_agent(["x"]), audit_log=log).run("hi", session_id="s1")
        for sql in (
            "UPDATE agentforge_audit_log SET kind = 'forged'",
            "DELETE FROM agentforge_audit_log",
            "TRUNCATE agentforge_audit_log",
        ):
            with pytest.raises(asyncpg.PostgresError, match="append-only"):
                await db.pool.execute(sql)
        assert len(await log.query()) == 2  # untouched
    finally:
        await db.close()
