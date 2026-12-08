"""The Domino's assistant on real Postgres / Redis: quit the program, start it again, carry on."""

import argparse
import uuid

import pytest

from agentforge import ApprovalDecision, ConfigurationError, MockLlm, tool_call
from agentforge.hitl import decision_event
from tests.backends import PG_DSN, REDIS_URL, close_redis, open_postgres, open_redis
from tests.test_dominos_example import SESSION, USER, dom, keyboard  # noqa: F401  (dom is a fixture)


@pytest.fixture
async def pg(dom, monkeypatch):  # noqa: F811
    db = await open_postgres(dimensions=256)  # a clean database with the 256-dimension memory table
    await db.close()
    monkeypatch.setenv("DATABASE_URL", PG_DSN)
    return dom


async def sitting(dom, kind, mode, replies, typed, monkeypatch, capsys, embedder="hash"):  # noqa: F811
    """One run of the program: connect, chat, quit. Returns (bot, llm, what was printed)."""
    storage = await dom.open_storage(kind, embedder=embedder)
    llm = MockLlm(replies)
    bot = dom.build_bot(mode, llm=llm, storage=storage)
    keyboard(monkeypatch, typed)
    try:
        await dom.chat_loop(bot, user=USER, session=SESSION)
    finally:
        out = capsys.readouterr().out
        await bot.agent.task_manager.shutdown(release=True)
        await storage.close()
    return bot, llm, out


# ---- the headline: quit in the middle of an approval, start again, answer it ------------------------------


async def test_quit_mid_approval_restart_and_approve(pg, monkeypatch, capsys):
    dom = pg  # noqa: F811
    # sitting 1: ask for a large refund; the run pauses; the person walks away (Ctrl-D)
    _, llm1, out1 = await sitting(
        dom,
        "postgres",
        "pause",
        [tool_call("refund_order", order_id="A-101", amount=900.0)],
        ["refund Rs 900 on A-101"],
        monkeypatch,
        capsys,
    )
    assert "[paused]" in out1 and "input closed" in out1
    assert dom.REFUNDS == []  # nothing happened while waiting

    # sitting 2: a NEW process: new connections, new agent. The question is still there.
    _, llm2, out2 = await sitting(
        dom,
        "postgres",
        "pause",
        ["Refunded Rs 300 as the manager approved.", "Hello! Anything else?"],
        ["hello", "e", '{"amount": 300}', "/audit", "/sessions", "/quit"],
        monkeypatch,
        capsys,
    )
    assert f"Continuing session {SESSION!r}" in out2 and "[waiting] 1 request(s)" in out2
    assert "Approve refund_order" in out2
    assert out2.index("APPROVAL NEEDED") < out2.index(
        "Refunded Rs 300"
    )  # asked right after the first message
    assert dom.REFUNDS == [{"order_id": "A-101", "amount": 300}]  # ran ONCE, with the manager's edit
    assert "Hello! Anything else?" in out2  # and the new message was answered afterwards

    # the audit trail spans both sittings and says who decided
    assert "approval_decision  approved by console" in out2 and "approval_request" in out2
    assert f"{SESSION} " in out2 and "<- this one" in out2  # /sessions
    # the model never saw a broken history
    roles = [m.role for m in llm2.requests[0].messages]
    assert roles[-2:] == ["assistant", "tool"] and llm1.requests[0].messages[0].role == "system"


async def test_the_decision_is_in_the_database_with_the_humans_name(pg, monkeypatch, capsys):
    dom = pg  # noqa: F811
    await sitting(
        dom,
        "postgres",
        "wait",
        [tool_call("refund_order", order_id="A-101", amount=900.0), "Done."],
        ["refund 900", "y", "/quit"],
        monkeypatch,
        capsys,
    )
    from agentforge.storage.postgres import PostgresAuditLog, PostgresDatabase

    db = await PostgresDatabase.connect(PG_DSN, max_size=2)
    try:
        rows = await PostgresAuditLog(db).query(session_id=SESSION, kinds=["approval_decision"])
        assert (
            len(rows) == 1
            and rows[0].summary["approved"] is True
            and rows[0].summary["decided_by"] == "console"
        )
    finally:
        await db.close()


async def test_a_crash_after_approval_is_recovered_without_repeating_the_refund(pg, monkeypatch, capsys):
    dom = pg  # noqa: F811
    storage = await dom.open_storage("postgres", embedder="hash")
    bot = dom.build_bot(
        "pause", llm=MockLlm([tool_call("refund_order", order_id="A-101", amount=900.0)]), storage=storage
    )
    keyboard(monkeypatch, ["refund 900"])
    await dom.chat_loop(bot, user=USER, session=SESSION)
    capsys.readouterr()
    # the approval was saved, then the process died before the refund finished
    session = await bot.sessions.get_session(app_name=dom.APP_NAME, user_id=USER, session_id=SESSION)
    (req,) = await bot.runner.pending(user_id=USER, session_id=SESSION)
    await bot.runner._record(
        session, decision_event("Eva", req.id, req.tool, ApprovalDecision(approved=True))
    )
    await storage.close()

    _, llm, out = await sitting(
        dom,
        "postgres",
        "pause",
        ["Let me check that refund before doing anything."],
        ["did my refund go through?", "/quit"],
        monkeypatch,
        capsys,
    )
    assert "[recover]  the last turn was cut off by a restart" in out
    assert dom.REFUNDS == []  # NOT repeated
    told = [m.content for m in llm.requests[0].messages if m.role == "tool"][0]
    assert "may or may not have run" in told


# ---- memory -------------------------------------------------------------------------------------------------


async def test_eva_remembers_across_restarts_and_can_forget(pg, monkeypatch, capsys):
    dom = pg  # noqa: F811
    _, _, out1 = await sitting(
        dom,
        "postgres",
        "wait",
        [tool_call("save_memory", text="Prefers thin crust and no onions"), "Noted!"],
        ["I like thin crust and no onions", "/memory", "/quit"],
        monkeypatch,
        capsys,
    )
    assert "[memory]   saved a note about you" in out1 and "Prefers thin crust and no onions" in out1

    _, llm2, out2 = await sitting(
        dom,
        "postgres",
        "wait",
        ["You usually go for thin crust."],
        ["do I like thin crust?", "/forget", "/memory", "/quit"],
        monkeypatch,
        capsys,
    )
    system = llm2.requests[0].messages[0].content
    assert "## Relevant memories" in system and "- Prefers thin crust and no onions" in system
    assert "[memory]   recalled 1 note(s) (auto)" in out2
    assert "erased 1 note(s)" in out2 and "nothing remembered yet" in out2


async def test_memory_is_per_customer(pg, monkeypatch, capsys):
    dom = pg  # noqa: F811
    await sitting(
        dom,
        "postgres",
        "wait",
        [tool_call("save_memory", text="Amy lives near Baner"), "ok"],
        ["remember where I live", "/quit"],
        monkeypatch,
        capsys,
    )
    storage = await dom.open_storage("postgres", embedder="hash")
    bot = dom.build_bot("wait", llm=MockLlm(["I do not know."]), storage=storage)
    keyboard(monkeypatch, ["where do I live near Baner?", "/memory", "/quit"])
    await dom.chat_loop(bot, user="a-different-customer", session="other")
    out = capsys.readouterr().out
    await storage.close()
    assert "Relevant memories" not in bot.agent.llm.requests[0].messages[0].content
    assert "nothing remembered yet" in out
    assert "Amy lives near Baner" not in out  # her stored note never reaches another customer


async def test_commands_explain_themselves_when_a_feature_is_off(dom, monkeypatch, capsys):  # noqa: F811
    storage = await dom.open_storage("memory")
    bot = dom.build_bot("wait", llm=MockLlm([]), storage=storage)
    keyboard(monkeypatch, ["/memory", "/forget", "/audit", "/sessions", "/quit"])
    await dom.chat_loop(bot, user=USER, session=SESSION)
    out = capsys.readouterr().out
    assert out.count("memory is off") == 2 and "no audit log: it needs --storage postgres" in out
    assert "no sessions yet" in out


# ---- Redis ----------------------------------------------------------------------------------------------------


async def test_redis_keeps_the_conversation_across_restarts(dom, monkeypatch, capsys):  # noqa: F811
    if not REDIS_URL:
        pytest.skip("set agentforge_TEST_REDIS_URL")
    prefix = f"dominos_test_{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("REDIS_URL", REDIS_URL)
    monkeypatch.setenv("REDIS_PREFIX", prefix)
    cleaner = await open_redis(prefix=prefix)
    try:
        _, _, out1 = await sitting(
            dom,
            "redis",
            "wait",
            ["Hello, I am Eva."],
            ["hi, my name is Priya", "/quit"],
            monkeypatch,
            capsys,
            embedder=None,
        )
        assert "Redis sessions at" in out1
        _, llm2, out2 = await sitting(
            dom,
            "redis",
            "wait",
            ["Hi again, Priya."],
            ["do you remember me?", "/quit"],
            monkeypatch,
            capsys,
            embedder=None,
        )
        sent = [m.content for m in llm2.requests[0].messages if m.role == "user"]
        assert sent == [
            "hi, my name is Priya",
            "do you remember me?",
        ]  # the earlier turn came back from Redis
        assert "Continuing session" in out2
    finally:
        await close_redis(cleaner)


# ---- startup problems are explained, not stack-traced -----------------------------------------------------------


async def test_storage_choices_fail_with_actionable_messages(dom, monkeypatch):  # noqa: F811
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ConfigurationError, match="set DATABASE_URL"):
        await dom.open_storage("postgres")
    with pytest.raises(ConfigurationError, match="unknown storage 'mysql'"):
        await dom.open_storage("mysql")


async def test_an_unreachable_database_is_a_clean_message_with_a_hint(dom, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")
    args = argparse.Namespace(
        mode="wait", verbose=False, user=USER, session=SESSION, storage="postgres", embedder=None
    )
    assert await dom.chat(args) == 1
    out = capsys.readouterr().out
    assert "Cannot start" in out and "docker compose up -d" in out and "Traceback" not in out


async def test_an_unreachable_embedder_is_a_clean_message(dom, monkeypatch, capsys):  # noqa: F811
    from agentforge import EmbeddingError

    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:1")  # nothing listens here
    # in-memory memory only talks to Ollama when it first embeds something, so startup succeeds...
    assert (await dom.open_storage("memory", embedder="ollama")).memory is not None
    if not PG_DSN:
        return
    # ...but Postgres must create a vector column of the right size up front, so it asks Ollama now
    monkeypatch.setenv("DATABASE_URL", PG_DSN)
    with pytest.raises(EmbeddingError, match="Is it running"):
        await dom.open_storage("postgres", embedder="ollama")
    args = argparse.Namespace(
        mode="wait", verbose=False, user=USER, session=SESSION, storage="postgres", embedder="ollama"
    )
    assert await dom.chat(args) == 1
    out = capsys.readouterr().out
    assert "Cannot start" in out and "Ollama" in out and "Traceback" not in out


def test_embedder_choices_carry_the_right_defaults(dom):  # noqa: F811
    c = dom.embedding_config("ollama", environ={})
    assert (c.provider, c.model, c.query_prefix, c.document_prefix) == (
        "ollama",
        "mxbai-embed-large:latest",
        "search_query: ",
        "search_document: ",
    )
    other = dom.embedding_config(
        "ollama", "mxbai-embed-large", environ={"OLLAMA_BASE_URL": "http://gpu-box:11434"}
    )
    assert (
        other.model == "mxbai-embed-large"
        and other.query_prefix == ""
        and other.api_base == "http://gpu-box:11434"
    )
    hf = dom.embedding_config("huggingface", environ={})
    assert (hf.provider, hf.model) == ("sentence-transformers", "BAAI/bge-small-en-v1.5")
    cloud = dom.embedding_config(
        "litellm", environ={"EMBEDDING_API_KEY_ENV": "COHERE_API_KEY"}, model="cohere/embed-english-v3.0"
    )
    assert (cloud.provider, cloud.model, cloud.api_key_env) == (
        "litellm",
        "cohere/embed-english-v3.0",
        "COHERE_API_KEY",
    )
    assert dom.embedding_config("hash", environ={}).dimensions == 256
