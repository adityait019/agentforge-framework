"""Exercises SIA's terminal workflow without an LLM service or external storage."""
import importlib.util
import sys
from pathlib import Path

import pytest

from agentforge import ApprovalRequest, MockLlm

EXAMPLE = (
    Path(__file__).resolve().parent.parent
    / "examples"
    / "sdlc_agent_colony"
    / "sia_agent.py"
)


@pytest.fixture
def sia(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com/")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "test-deployment")
    monkeypatch.setenv("AZURE_OPENAI_API_VERSION", "2024-08-01-preview")
    spec = importlib.util.spec_from_file_location("sia_agent", EXAMPLE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def keyboard(monkeypatch, lines):
    answers = iter(lines)

    def fake_input(prompt=""):
        print(prompt, end="")
        try:
            answer = next(answers)
        except StopIteration:
            raise EOFError from None
        print(answer)
        return answer

    monkeypatch.setattr("builtins.input", fake_input)


async def test_cli_commands_and_injected_llm(sia, monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    async def fake_prepare_rag(direct_input, **kwargs):
        return direct_input
    monkeypatch.setattr(sia, "prepare_rag_input", fake_prepare_rag)
    storage = await sia.open_storage(embedder="hash")
    assert storage.memory is not None
    await storage.memory.add(
        app_name=sia.APP_NAME, user_id="architect-1", content="Test memory entry"
    )
    llm = MockLlm(["CRD intake is ready."])
    bot = sia.build_bot(llm=llm, storage=storage)
    keyboard(
        monkeypatch,
        [
            "hello",
            "/help",
            "/verbose",
            "/jobs",
            "/skills",
            "/state",
            "/sessions",
            "/memory",
            "/forget",
            "/memory",
            "/audit",
            "/pending",
            "/card",
            "/unknown extra",
            "/quit",
        ],
    )
    try:
        await sia.chat_loop(bot, user="architect-1", session="sia-cli-test")
    finally:
        await bot.agent.task_manager.shutdown()
        await storage.close()

    output = capsys.readouterr().out
    assert "SIA: CRD intake is ready." in output
    assert len(llm.requests) == 1
    assert "/jobs" in output and "no background jobs yet" in output
    assert "a1-crd-parsing" in output
    assert "Test memory entry" in output and "erased 1 note(s)" in output
    assert "nothing remembered yet" in output
    assert "no audit log: it needs --storage postgres" in output
    assert "unknown command '/unknown'" in output
    assert (tmp_path / "agent_card.json").is_file()


async def test_cli_approval_prompt_can_edit_arguments(sia, monkeypatch, capsys):
    request = ApprovalRequest(
        tool="save_into_markdown",
        description="Save a generated CRD",
        arguments={"file_path": "draft.md"},
        reason="Confirm the requested write",
        agent="SIA",
        user_id="architect-1",
        session_id="sia-cli-test",
        tool_call_id="call-1",
    )
    keyboard(monkeypatch, ["e", '{"file_path": "approved.md"}'])
    decision = await sia.prompt_approval(request)

    assert decision.approved
    assert decision.edited_arguments == {"file_path": "approved.md"}
    assert "APPROVAL NEEDED" in capsys.readouterr().out
