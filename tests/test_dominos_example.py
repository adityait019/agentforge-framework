"""Drives examples/dominos_assistant.py exactly as the CLI does: scripted model, scripted keyboard."""

import importlib.util
import json
from pathlib import Path

import pytest

from agentforge import MockLlm, load_spec, tool_call

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "dominos_assistant.py"
USER, SESSION = "customer-1", "s1"

ENV = {
    "DEPLOYMENT_NAME": "gpt-4o-prod",
    "AZURE_API_KEY": "azure-key-123",
    "AZURE_API_BASE": "https://example.openai.azure.com/",
    "AZURE_API_VERSION": "2024-08-01-preview",
}


@pytest.fixture
def dom(monkeypatch):
    spec = importlib.util.spec_from_file_location("dominos_assistant", EXAMPLE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.reset_store()
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(mod, "REPORT_SECONDS", 0.05)
    return mod


def keyboard(monkeypatch, lines):
    """Type these lines at the prompts; the transcript shows each prompt like a terminal would."""
    it = iter(lines)

    def fake_input(prompt=""):
        print(prompt, end="")
        try:
            line = next(it)
        except StopIteration:
            raise EOFError from None
        print(line)
        return line

    monkeypatch.setattr("builtins.input", fake_input)


async def session(dom, mode, replies, typed, monkeypatch, capsys):
    llm = MockLlm(replies)
    bot = dom.build_bot(mode, llm=llm)
    keyboard(monkeypatch, typed)
    await dom.chat_loop(bot, user=USER, session=SESSION)
    return bot, llm, capsys.readouterr().out


# ---- startup ------------------------------------------------------------------------------------


def test_startup_reports_every_missing_variable_at_once(dom):
    problems = dom.startup_problems(environ={})
    text = " ".join(problems)
    assert len(problems) == 2  # env vars are grouped on one line; each secret gets its own
    for name in ENV:  # ...but every missing name is reported at once
        assert name in text
    assert dom.startup_problems(environ=ENV) == []


def test_azure_config_matches_the_wiring_you_tested(dom):
    cfg = dom.azure_llm_config()
    assert cfg.model == "azure/gpt-4o-prod" and cfg.api_key_env == "AZURE_API_KEY"
    assert cfg.api_base == ENV["AZURE_API_BASE"] and cfg.temperature == 0.2
    assert cfg.extra == {"api_version": "2024-08-01-preview"}
    llm = cfg.build()  # CustomLlm direct REST adapter; no network call is made here
    assert type(llm).__name__ in ("CustomLlm", "LiteLlm") and llm.model_name == "azure/gpt-4o-prod"


async def test_missing_environment_is_a_clean_message_not_a_keyerror(dom, monkeypatch, capsys):
    import argparse

    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    code = await dom.chat(argparse.Namespace(mode="wait", verbose=False, user=USER, session=SESSION))
    out = capsys.readouterr().out
    assert code == 1 and "AZURE_API_KEY" in out and "DEPLOYMENT_NAME" in out and "Traceback" not in out


# ---- plain tool + state --------------------------------------------------------------------------


async def test_plain_tool_and_session_state(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "wait",
        [tool_call("get_order_status", order_id="a-100"), "It has shipped."],
        ["where is a-100?", "/state", "/quit"],
        monkeypatch,
        capsys,
    )
    assert "Eva: It has shipped." in out and "[tool]     get_order_status" in out
    assert '{"last_order": "A-100"}' in out  # /state shows what the tool remembered
    assert "APPROVAL" not in out


# ---- tasks: retries ---------------------------------------------------------------------------------


async def test_menu_task_retries_and_the_user_can_see_it(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "wait",
        [tool_call("get_menu", category="pizza"), "Margherita is Rs 249."],
        ["pizza menu?", "/quit"],
        monkeypatch,
        capsys,
    )
    assert "(after 2 attempts)" in out and "Margherita" in out
    assert dom._menu_service["calls"] == 2


# ---- approval policy -------------------------------------------------------------------------------


async def test_small_refund_needs_no_human(dom, monkeypatch, capsys):
    bot, _, out = await session(
        dom,
        "wait",
        [tool_call("refund_order", order_id="A-100", amount=100.0), "Refunded Rs 100."],
        ["refund 100", "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.REFUNDS == [{"order_id": "A-100", "amount": 100.0}]
    assert "APPROVAL NEEDED" not in out


async def test_large_refund_approved_inline(dom, monkeypatch, capsys):
    bot, _, out = await session(
        dom,
        "wait",
        [tool_call("refund_order", order_id="A-101", amount=600.0), "Refunded Rs 600."],
        ["refund 600", "y", "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.REFUNDS == [{"order_id": "A-101", "amount": 600.0}]
    assert "APPROVAL NEEDED" in out and "refunds above Rs 500 need manager approval" in out
    assert "[decision] approved" in out


async def test_large_refund_denied_with_reason_reaches_the_model(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "wait",
        [tool_call("refund_order", order_id="A-101", amount=600.0), "Sorry, not possible."],
        ["refund 600", "n", "outside the refund window", "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.REFUNDS == []
    told = [m.content for m in llm.requests[1].messages if m.role == "tool"][0]
    assert "outside the refund window" in told and "NOT executed" in told
    assert "denied (outside the refund window)" in out


async def test_enter_alone_means_no(dom, monkeypatch, capsys):
    await session(
        dom,
        "wait",
        [tool_call("refund_order", order_id="A-101", amount=600.0), "ok"],
        ["refund 600", "", "", "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.REFUNDS == []  # the safe default


async def test_human_edits_the_refund_in_wait_mode(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "wait",
        [tool_call("refund_order", order_id="A-101", amount=900.0), "Refunded Rs 300."],
        ["refund 900", "e", "not json", "e", '{"amount": 300}', "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.REFUNDS == [{"order_id": "A-101", "amount": 300}]
    assert "not a JSON object; try again" in out and "(arguments edited)" in out
    told = [m.content for m in llm.requests[1].messages if m.role == "tool"][0]
    assert "edited the arguments" in told  # Eva is told, so she reports what really happened


async def test_editing_is_validated_nothing_runs_on_bad_edit(dom, monkeypatch, capsys):
    await session(
        dom,
        "wait",
        [tool_call("refund_order", order_id="A-101", amount=900.0), "failed"],
        ["refund", "e", '{"amount": "lots"}', "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.REFUNDS == []


# ---- task that ALWAYS needs approval ----------------------------------------------------------------


async def test_cancel_order_always_asks(dom, monkeypatch, capsys):
    bot, _, out = await session(
        dom,
        "wait",
        [tool_call("cancel_order", order_id="A-102", reason="changed mind"), "Cancelled."],
        ["cancel A-102", "y", "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.ORDERS["A-102"]["status"] == "cancelled"
    assert "the tool is marked as requiring human approval" in out


async def test_cancel_declined_leaves_the_order_alone(dom, monkeypatch, capsys):
    await session(
        dom,
        "wait",
        [tool_call("cancel_order", order_id="A-102", reason="x"), "Not cancelled."],
        ["cancel A-102", "n", "", "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.ORDERS["A-102"]["status"] == "preparing"


async def test_business_rule_errors_go_back_to_the_model(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "wait",
        [tool_call("cancel_order", order_id="A-100", reason="x"), "It already shipped."],
        ["cancel A-100", "y", "/quit"],
        monkeypatch,
        capsys,
    )
    assert dom.ORDERS["A-100"]["status"] == "shipped"
    assert "only orders being prepared can be cancelled" in out  # approved, then the tool refused


# ---- ask_human -----------------------------------------------------------------------------------------


async def test_eva_asks_which_order_then_needs_approval(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "wait",
        [
            tool_call("ask_human", question="Which order?", options=["A-100", "A-102"]),
            tool_call("cancel_order", order_id="A-102", reason="customer request"),
            "Cancelled A-102.",
        ],
        ["cancel my order", "A-102", "y", "/quit"],
        monkeypatch,
        capsys,
    )
    assert "Eva asks: Which order?" in out and "options : A-100 / A-102" in out
    assert dom.ORDERS["A-102"]["status"] == "cancelled"
    assert [m.content for m in llm.requests[1].messages if m.role == "tool"][0] == "A-102"


async def test_declining_to_answer_does_not_block_eva(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "wait",
        [tool_call("ask_human", question="Which order?"), "I need the order id to help."],
        ["cancel my order", "", "/quit"],
        monkeypatch,
        capsys,
    )
    assert "I need the order id to help." in out
    assert "did not answer" in [m.content for m in llm.requests[1].messages if m.role == "tool"][0]


# ---- pause mode: the run STOPS, then resumes ------------------------------------------------------------


async def test_pause_mode_stops_asks_then_resumes_with_an_edit(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "pause",
        [tool_call("refund_order", order_id="A-101", amount=600.0), "Refunded Rs 300."],
        ["refund 600", "e", '{"amount": 300}', "/quit"],
        monkeypatch,
        capsys,
    )
    assert "[paused]   waiting for a human on 1 request(s)" in out  # the run really stopped
    assert out.index("[paused]") < out.index("APPROVAL NEEDED")  # asked AFTER the pause
    assert dom.REFUNDS == [{"order_id": "A-101", "amount": 300}]
    assert "Eva: Refunded Rs 300." in out
    assert len(llm.requests) == 2  # one call before the pause, one after the resume


async def test_pause_mode_question_then_approval_in_one_conversation(dom, monkeypatch, capsys):
    bot, _, out = await session(
        dom,
        "pause",
        [
            tool_call("ask_human", question="Which order?"),
            tool_call("cancel_order", order_id="A-102", reason="r"),
            "Done.",
        ],
        ["cancel it", "A-102", "y", "/quit"],
        monkeypatch,
        capsys,
    )
    assert out.count("[paused]") == 2  # paused for the question, then again for the approval
    assert dom.ORDERS["A-102"]["status"] == "cancelled" and "Eva: Done." in out


async def test_pending_slash_command_and_leftover_pause_is_settled_next_turn(dom, monkeypatch, capsys):
    llm = MockLlm([tool_call("cancel_order", order_id="A-102", reason="r"), "Cancelled.", "Anything else?"])
    bot = dom.build_bot("pause", llm=llm)
    # turn 1 pauses, then the person closes the input (Ctrl-D) at the approval prompt
    keyboard(monkeypatch, ["cancel A-102"])
    await dom.chat_loop(bot, user=USER, session=SESSION)  # must return cleanly, no traceback
    assert "input closed" in capsys.readouterr().out
    assert len(await bot.runner.pending(user_id=USER, session_id=SESSION)) == 1  # still waiting

    # next time, Eva settles the old request BEFORE accepting a new message
    keyboard(monkeypatch, ["/pending", "hello again", "y", "/quit"])
    await dom.chat_loop(bot, user=USER, session=SESSION)
    out = capsys.readouterr().out
    assert "cancel_order" in out.split("User:")[1]  # /pending listed it
    assert dom.ORDERS["A-102"]["status"] == "cancelled"
    assert "Eva: Anything else?" in out


# ---- background job ---------------------------------------------------------------------------------------


async def test_sales_report_runs_in_the_background(dom, monkeypatch, capsys):
    bot, _, out = await session(
        dom,
        "wait",
        [tool_call("generate_sales_report", day="2026-10-15"), "The report is running."],
        ["sales report please", "/jobs", "/quit"],
        monkeypatch,
        capsys,
    )
    assert "Eva: The report is running." in out  # answered immediately; the job continues
    (job,) = bot.agent.task_manager.list(user_id=USER)
    done = await bot.agent.task_manager.wait(job.id, 2)
    assert done.status.value == "succeeded" and done.result["revenue"] == 151_320.0

    announced: set[str] = set()
    dom.announce_finished_jobs(bot, USER, announced)
    assert f"[background job {job.id}] generate_sales_report succeeded" in capsys.readouterr().out
    dom.announce_finished_jobs(bot, USER, announced)
    assert capsys.readouterr().out == ""  # announced once only


async def test_other_users_cannot_see_the_job(dom, monkeypatch, capsys):
    bot, _, _ = await session(
        dom,
        "wait",
        [tool_call("generate_sales_report", day="2026-10-15"), "Started."],
        ["report", "/quit"],
        monkeypatch,
        capsys,
    )
    assert bot.agent.task_manager.list(user_id="someone-else") == []
    await bot.agent.task_manager.shutdown()


# ---- /card and /verbose -------------------------------------------------------------------------


async def test_card_command_writes_a_valid_card_from_the_code(dom, monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    bot, _, out = await session(dom, "wait", [], ["/card", "/quit"], monkeypatch, capsys)
    spec = load_spec(tmp_path / "agent_card.json")
    tasks = {t.name: t for t in spec.tasks.task}
    # plain @tool functions are tools, not SEL tasks, so refund_order / get_order_status are absent
    assert set(tasks) == {"get_menu", "cancel_order", "generate_sales_report"}
    assert tasks["generate_sales_report"].is_async and tasks["cancel_order"].requires_human_approval
    assert tasks["get_menu"].idempotent
    assert (tmp_path / "schemas" / "cancel_order_input.json").is_file()
    assert "cancel_order" in out and "needs approval" in out and "background" in out
    assert json.loads((tmp_path / "schemas" / "cancel_order_input.json").read_text())["required"] == [
        "order_id",
        "reason",
    ]


async def test_verbose_toggle_prints_full_events(dom, monkeypatch, capsys):
    bot, _, out = await session(
        dom, "wait", ["Hi there."], ["/verbose", "hello", "/quit"], monkeypatch, capsys
    )
    assert "verbose printing on" in out and "EVENT TYPE : message" in out and "TOKEN USAGE" in out


async def test_unknown_command_and_help(dom, monkeypatch, capsys):
    _, _, out = await session(dom, "wait", [], ["/nope", "/help", "/quit"], monkeypatch, capsys)
    assert "unknown command '/nope'" in out and "/jobs" in out


# ---- errors are shown, not crashed on -----------------------------------------------------------


async def test_missing_config_at_run_time_is_reported_and_the_loop_survives(dom, monkeypatch, capsys):
    monkeypatch.delenv("AZURE_API_BASE")
    _, _, out = await session(dom, "wait", ["unused"], ["hello", "/quit"], monkeypatch, capsys)
    assert "[problem]" in out and "AZURE_API_BASE" in out and "Traceback" not in out


async def test_model_failure_is_shown_as_an_error_line(dom, monkeypatch, capsys):
    _, _, out = await session(dom, "wait", [], ["hello", "/quit"], monkeypatch, capsys)  # script exhausted
    assert "[error]" in out and "ran out of scripted replies" in out


def test_spec_is_valid_and_declares_exactly_the_environment_the_example_reads(dom):
    assert set(dom.SPEC.config.env_vars) | set(dom.SPEC.config.secrets) == set(ENV)


# ---- skills ------------------------------------------------------------------------------


async def test_eva_follows_the_refund_skill_from_lookup_to_refund(dom, monkeypatch, capsys):
    bot, llm, out = await session(
        dom,
        "wait",
        [
            tool_call("get_order_status", order_id="A-101"),
            tool_call("load_skill", name="refund-policy"),
            tool_call("read_skill_file", skill="refund-policy", path="references/refund-matrix.md"),
            tool_call("refund_order", order_id="A-101", amount=312.0),  # 25% of 1249, per the matrix
            "Refunded Rs 312 on A-101 for the cold pizza. Sorry about that.",
        ],
        ["the pizza on A-101 arrived cold", "/quit"],
        monkeypatch,
        capsys,
    )
    # the system prompt carries only the catalog; the policy text arrives on demand
    system = llm.requests[0].messages[0].content
    assert "- refund-policy: Rules for deciding refunds" in system and "- reply-style:" in system
    assert "Never refund or cancel an order you have not looked up" not in system
    # what the person sees
    assert "[skill]    loaded refund-policy (sha256 " in out
    assert "[skill]    read refund-policy/references/refund-matrix.md" in out
    assert "# Skill: refund-policy" not in out  # the long body is not dumped on the console
    # what the model was given, in order
    texts = [m.content for m in llm.requests[3].messages if m.role == "tool"]
    assert any("Follow these steps in order" in t for t in texts)
    assert any("25% of total" in t and "Rs 400" in t for t in texts)
    assert dom.REFUNDS == [{"order_id": "A-101", "amount": 312.0}]  # under Rs 500: no human needed
    assert "APPROVAL NEEDED" not in out


async def test_skill_loads_are_in_the_stored_audit_trail(dom, monkeypatch, capsys):
    bot, _, _ = await session(
        dom,
        "wait",
        [tool_call("load_skill", name="reply-style"), "Noted."],
        ["hello", "/quit"],
        monkeypatch,
        capsys,
    )
    s = await bot.sessions.get_session(app_name=dom.APP_NAME, user_id=USER, session_id=SESSION)
    (loaded,) = [e for e in s.events if e.kind.value == "skill_loaded"]
    assert loaded.data["skill"] == "reply-style" and len(loaded.data["sha256"]) == 64


async def test_skills_command_and_card(dom, monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    bot, _, out = await session(dom, "wait", [], ["/skills", "/card", "/quit"], monkeypatch, capsys)
    assert "refund-policy" in out and "v1.0.0" in out and "reply-style" in out
    assert "v-" not in out  # an unversioned skill shows a plain dash
    assert "- skill refund-policy" in out
    spec = load_spec(tmp_path / "agent_card.json")
    refs = {k.name: k for k in spec.skills}
    assert set(refs) == {"refund-policy", "reply-style"}
    assert refs["refund-policy"].digest == bot.agent.skills.get("refund-policy").digest


def test_the_example_skills_are_valid_and_agree_with_the_code(dom):
    from agentforge import load_skills

    skills = load_skills(dom.SKILLS_DIR)
    assert skills.names == ["refund-policy", "reply-style"]
    matrix = skills.get("refund-policy").read_file("references/refund-matrix.md").text
    # the written policy must not drift from the limit the code enforces
    assert f"above Rs {int(dom.REFUND_APPROVAL_LIMIT)}" in matrix
    # every file the instructions point to exists
    body = skills.get("refund-policy").load().body
    assert "references/refund-matrix.md" in body
    assert [f.path for f in skills.get("refund-policy").files()] == ["references/refund-matrix.md"]
    # and every status the matrix talks about is one the store really uses
    statuses = {o["status"] for o in dom.fresh_orders().values()} | {"cancelled"}
    for status in statuses:
        assert f"| {status} " in matrix or f"| {status}\t" in matrix
