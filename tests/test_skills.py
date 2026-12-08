import asyncio
import os
import textwrap

import pytest

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    ConfigurationError,
    Event,
    EventKind,
    MockLlm,
    Skill,
    SkillError,
    SkillSet,
    Specialization,
    ToolContext,
    load_skills,
    load_spec,
    tool,
    tool_call,
    tool_calls,
)
from agentforge.skills import parse_skill_md
from agentforge.spec import SkillRef

REFUND_MD = textwrap.dedent("""\
    ---
    name: refund-policy
    description: How to decide refunds and cancellations. Use when a customer asks for money back.
    version: 1.2.0
    ---
    # Refund policy
    1. Look the order up first.
    2. See references/matrix.md for amounts.
    """)


def make_skill(root, name="refund-policy", md=None, files=None):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(md if md is not None else REFUND_MD.replace("refund-policy", name))
    for rel, text in (files or {"references/matrix.md": "| late | 25% |\n"}).items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return folder


@pytest.fixture
def skills_dir(tmp_path):
    root = tmp_path / "skills"
    make_skill(root)
    tone_md = (
        "---\nname: tone-guide\n"
        "description: How Eva words replies. Use for every customer message.\n---\nBe brief.\n"
    )
    make_skill(root, "tone-guide", files={}, md=tone_md)
    return root


# ============================ SKILL.md parsing ============================================


def test_parse_basic_quoted_and_comments():
    meta, body = parse_skill_md(
        '---\nname: x\n# a comment\ndescription: "Has: a colon and a \\"quote\\""\nlicense: MIT  # trailing\n'
        "note: 'it''s fine'\n---\n\nBody text\n"
    )
    assert meta == {
        "name": "x",
        "description": 'Has: a colon and a "quote"',
        "license": "MIT",
        "note": "it's fine",
    }
    assert body == "Body text"


def test_parse_block_scalars_and_multiline():
    meta, _ = parse_skill_md(
        textwrap.dedent("""\
        ---
        name: x
        description: >
          Folded text that
          spans lines.
        notes: |
          line one
          line two
        plain: starts here
          and continues
        nested:
          a: 1
          b: 2
        ---
        body
        """)
    )
    assert meta["description"] == "Folded text that spans lines."
    assert meta["notes"] == "line one\nline two"
    assert meta["plain"] == "starts here and continues"
    assert meta["nested"] == "a: 1\nb: 2"  # kept as raw text


def test_parse_handles_bom_and_windows_line_endings():
    meta, body = parse_skill_md("\ufeff---\r\nname: x\r\ndescription: d\r\n---\r\nBody\r\n")
    assert meta["name"] == "x" and body == "Body"


@pytest.mark.parametrize(
    "text, msg",
    [
        ("name: x\n", "must start with"),
        ("", "must start with"),
        ("---\nname: x\n", "not closed"),
        ("---\nname: x\nname: y\n---\n", "appears twice"),
        ("---\nnot a pair\n---\n", "not 'key: value'"),
        ("---\n  indented: x\n---\n", "indentation"),
    ],
)
def test_parse_errors(text, msg):
    with pytest.raises(SkillError, match=msg):
        parse_skill_md(text)


# ============================ validation ==================================================


def test_valid_skill_loads(tmp_path):
    folder = make_skill(tmp_path)
    s = Skill.from_dir(folder)
    assert s.name == "refund-policy" and s.version == "1.2.0" and len(s.digest) == 64
    assert s.description.startswith("How to decide refunds")
    assert s.metadata == {"version": "1.2.0"}


@pytest.mark.parametrize(
    "md, msg",
    [
        ("---\ndescription: d\n---\nx", "needs a 'name'"),
        ("---\nname: refund-policy\n---\nx", "needs a 'description'"),
        ("---\nname: Refund_Policy\ndescription: d\n---\nx", "lowercase"),
        ("---\nname: -bad\ndescription: d\n---\nx", "lowercase"),
        ("---\nname: other-name\ndescription: d\n---\nx", "must match the folder name"),
        (f"---\nname: refund-policy\ndescription: {'x' * 1025}\n---\nx", "1025 characters"),
    ],
)
def test_invalid_skills_fail_at_load_with_the_file_named(tmp_path, md, msg):
    folder = make_skill(tmp_path, md=md)
    with pytest.raises(SkillError, match=msg) as ei:
        Skill.from_dir(folder)
    assert "SKILL.md" in str(ei.value)


def test_name_longer_than_64_is_rejected(tmp_path):
    name = "a" * 65
    with pytest.raises(SkillError, match="max 64"):
        Skill.from_dir(make_skill(tmp_path, name=name))


def test_oversized_skill_md_is_rejected(tmp_path):
    folder = make_skill(tmp_path, md=REFUND_MD + "x" * 100_001)
    with pytest.raises(SkillError, match="larger than"):
        Skill.from_dir(folder)


def test_wrong_case_filename_is_called_out(tmp_path):
    folder = tmp_path / "refund-policy"
    folder.mkdir()
    (folder / "Skill.md").write_text(REFUND_MD)
    with pytest.raises(SkillError, match="must be named exactly SKILL.md"):
        Skill.from_dir(folder)
    with pytest.raises(SkillError, match="must be named exactly"):
        load_skills(tmp_path)  # also when discovered inside a skills folder


# ============================ discovery ===================================================


def test_load_skills_from_folder_single_skill_list_and_objects(skills_dir):
    assert load_skills(skills_dir).names == ["refund-policy", "tone-guide"]
    assert load_skills(skills_dir / "refund-policy").names == ["refund-policy"]  # the path IS a skill
    assert load_skills([skills_dir / "refund-policy", skills_dir / "tone-guide"]).names == [
        "refund-policy",
        "tone-guide",
    ]
    one = Skill.from_dir(skills_dir / "tone-guide")
    assert load_skills(one).names == ["tone-guide"] and load_skills(str(skills_dir)).names
    s = load_skills(skills_dir)
    assert load_skills(s) is s and load_skills(None).names == []


def test_discovery_ignores_hidden_and_non_skill_folders(skills_dir):
    (skills_dir / ".git").mkdir()
    (skills_dir / ".git" / "SKILL.md").write_text("junk")
    (skills_dir / "assets").mkdir()
    (skills_dir / "assets" / "logo.txt").write_text("x")
    assert load_skills(skills_dir).names == ["refund-policy", "tone-guide"]


def test_duplicate_names_and_bad_paths(tmp_path):
    a = make_skill(tmp_path / "a")
    b = make_skill(tmp_path / "b")
    with pytest.raises(SkillError, match="two skills are named 'refund-policy'"):
        load_skills([a, b])
    with pytest.raises(SkillError, match="not a folder"):
        load_skills(tmp_path / "missing")


def test_unknown_skill_lists_the_available_ones(skills_dir):
    with pytest.raises(SkillError, match="Available skills: refund-policy, tone-guide"):
        load_skills(skills_dir).get("nope")


# ============================ digest ======================================================


def test_digest_changes_when_any_file_changes_but_not_for_hidden_files(tmp_path):
    folder = make_skill(tmp_path)
    d1 = Skill.from_dir(folder).digest
    assert Skill.from_dir(folder).digest == d1  # stable
    (folder / ".DS_Store").write_text("noise")
    (folder / "__pycache__").mkdir()
    (folder / "__pycache__" / "x.pyc").write_text("noise")
    assert Skill.from_dir(folder).digest == d1  # ignored
    (folder / "references" / "matrix.md").write_text("| late | 50% |\n")
    d2 = Skill.from_dir(folder).digest
    assert d2 != d1  # a changed REFERENCE file changes the version identity
    (folder / "references" / "new.md").write_text("more")
    assert Skill.from_dir(folder).digest != d2


def test_too_many_files_is_rejected(tmp_path):
    folder = make_skill(tmp_path)
    for i in range(501):
        (folder / f"f{i}.txt").write_text("x")
    with pytest.raises(SkillError, match="at most 500"):
        Skill.from_dir(folder)


# ============================ reading: load() =============================================


def test_load_returns_body_without_front_matter_and_lists_files(tmp_path):
    s = Skill.from_dir(make_skill(tmp_path, files={"references/matrix.md": "x" * 2048, "notes.txt": "hi"}))
    c = s.load()
    assert c.body.startswith("# Refund policy") and "description:" not in c.body
    assert [(f.path, f.size) for f in c.files] == [("notes.txt", 2), ("references/matrix.md", 2048)]
    assert c.version == "1.2.0" and len(c.sha256) == 64 and c.size == len(REFUND_MD.encode())


def test_load_always_reads_from_disk_and_notices_edits(tmp_path):
    folder = make_skill(tmp_path)
    s = Skill.from_dir(folder)
    first = s.load().sha256
    (folder / "SKILL.md").write_text(REFUND_MD + "\n3. New rule.\n")
    second = s.load()
    assert second.sha256 != first and "New rule" in second.body  # the audit hash is of what was served
    (folder / "SKILL.md").write_text(REFUND_MD.replace("name: refund-policy", "name: renamed"))
    with pytest.raises(SkillError, match="changed on disk"):
        s.load()


# ============================ reading: read_file() — path safety ===========================


@pytest.fixture
def skill(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET")
    files = {"references/matrix.md": "ok\n", "binary.bin": "", ".hidden": "h"}
    folder = make_skill(tmp_path / "s", files=files)
    (folder / "binary.bin").write_bytes(b"\xff\xfe\x00\x01")
    return Skill.from_dir(folder)


def test_read_file_ok_including_windows_separators(skill):
    f = skill.read_file("references/matrix.md")
    assert f.text == "ok\n" and f.path == "references/matrix.md" and len(f.sha256) == 64
    assert skill.read_file("references\\matrix.md").path == "references/matrix.md"
    assert skill.read_file("./references/matrix.md").text == "ok\n"
    assert skill.read_file("SKILL.md").text.startswith("---")


@pytest.mark.parametrize(
    "bad",
    [
        "../secret.txt",
        "references/../../secret.txt",
        "..\\secret.txt",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "C:/Windows/win.ini",
        "references/../..",
    ],
)
def test_traversal_and_absolute_paths_are_refused(skill, bad):
    with pytest.raises(SkillError, match="relative|leaves"):
        skill.read_file(bad)


def test_hidden_files_directories_and_missing_files(skill):
    with pytest.raises(SkillError, match="hidden"):
        skill.read_file(".hidden")
    with pytest.raises(SkillError, match="hidden"):
        skill.read_file("references/.git/config")
    with pytest.raises(SkillError, match="no file 'references'"):
        skill.read_file("references")  # a directory
    with pytest.raises(SkillError, match="Files: .*references/matrix.md"):
        skill.read_file("nope.md")  # the error helps the model find the right name
    with pytest.raises(SkillError, match="empty"):
        skill.read_file("  ")


def test_binary_and_oversized_files_are_refused(skill):
    with pytest.raises(SkillError, match="not a UTF-8 text file"):
        skill.read_file("binary.bin")
    with pytest.raises(SkillError, match="limit is 2"):
        skill.read_file("references/matrix.md", max_bytes=2)


def test_symlink_escaping_the_folder_is_refused(skill, tmp_path):
    link = skill.root / "references" / "link.txt"
    try:
        os.symlink(tmp_path / "secret.txt", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    with pytest.raises(SkillError, match="leaves the skill folder"):
        skill.read_file("references/link.txt")
    assert "link.txt" not in [f.path for f in skill.files()]  # not even listed
    escape_dir = skill.root / "out"
    os.symlink(tmp_path, escape_dir)
    with pytest.raises(SkillError, match="leaves the skill folder"):
        skill.read_file("out/secret.txt")


def test_errors_never_reveal_host_paths(skill, tmp_path):
    for bad in ["../secret.txt", "nope.md", "binary.bin", ".hidden", "/etc/passwd"]:
        with pytest.raises(SkillError) as ei:
            skill.read_file(bad)
        assert str(tmp_path) not in str(ei.value)


# ============================ the agent ====================================================


def agent_with(skills, replies, **kw):
    llm = MockLlm(replies)
    return Agent(model=llm, name="eva", instruction="You are Eva.", skills=skills, **kw), llm


def tool_texts(llm, i):
    return [m.content for m in llm.requests[i].messages if m.role == "tool"]


async def test_catalog_in_the_system_prompt_and_tools_registered(skills_dir):
    agent, llm = agent_with(skills_dir, ["hi"])
    assert {"load_skill", "read_skill_file"} <= {t.name for t in agent.tools}
    await agent.run("hello")
    system = llm.requests[0].messages[0].content
    assert system.startswith("You are Eva.\n\n## Skills")
    assert "- refund-policy: How to decide refunds" in system and "- tone-guide:" in system
    assert "Be brief." not in system and "Look the order up" not in system  # bodies are NOT in the prompt
    assert {t.name for t in llm.requests[0].tools} >= {"load_skill", "read_skill_file"}


async def test_no_skills_no_tools_no_catalog():
    agent, llm = agent_with(None, ["hi"])
    await agent.run("x")
    assert agent.skills is None and "## Skills" not in llm.requests[0].messages[0].content
    assert "load_skill" not in {t.name for t in agent.tools}


async def test_skills_without_an_instruction_still_get_a_system_message(skills_dir):
    llm = MockLlm(["hi"])
    agent = Agent(model=llm, name="eva", skills=skills_dir)
    await agent.run("x")
    assert llm.requests[0].messages[0].content.startswith("## Skills")


async def test_catalog_works_with_a_dynamic_instruction(skills_dir):
    llm = MockLlm(["hi"])
    agent = Agent(model=llm, name="eva", skills=skills_dir, instruction=lambda ctx: f"user={ctx.user_id}")
    await agent.run("x", user_id="amy")
    system = llm.requests[0].messages[0].content
    assert system.startswith("user=amy\n\n## Skills")


def test_empty_skills_folder_warns_and_adds_nothing(tmp_path, caplog):
    (tmp_path / "empty").mkdir()
    agent, _ = agent_with(tmp_path / "empty", ["x"])
    assert agent.skills is None and "contains no skills" in caplog.text


def test_a_broken_skill_fails_when_the_agent_is_built(tmp_path):
    root = tmp_path / "skills"
    make_skill(root, md="---\nname: refund-policy\n---\nbody")
    with pytest.raises(SkillError, match="description"):
        agent_with(root, ["x"])


def test_tool_name_clash_is_reported(skills_dir):
    @tool
    def load_skill(name: str) -> str:
        """Mine."""
        return name

    with pytest.raises(ConfigurationError, match="Duplicate tool name 'load_skill'"):
        Agent(model=MockLlm([]), name="eva", skills=skills_dir, tools=[load_skill])


async def test_loading_a_skill_end_to_end_with_the_audit_event(skills_dir):
    agent, llm = agent_with(
        skills_dir, [tool_call("load_skill", name="refund-policy"), "Following the policy."]
    )
    result = await agent.run("I want my money back")
    assert [e.kind for e in result.events] == [
        EventKind.TOOL_CALL,
        EventKind.SKILL_LOADED,
        EventKind.TOOL_RESULT,
        EventKind.MESSAGE,
    ]
    ev = result.events[1]
    skill = agent.skills.get("refund-policy")
    assert ev.author == "eva" and ev.message is None
    assert ev.data == {
        "skill": "refund-policy",
        "version": "1.2.0",
        "sha256": skill.load().sha256,
        "digest": skill.digest,
        "bytes": len(REFUND_MD.encode()),
    }
    # the model received the instructions, and a list of files to read next
    told = tool_texts(llm, 1)[0]
    assert "# Skill: refund-policy (version 1.2.0)" in told and "Look the order up first." in told
    assert "- references/matrix.md (" in told and "description:" not in told
    # the audit event is not part of what the model sees
    assert [m.role for m in llm.requests[1].messages][-2:] == ["assistant", "tool"]


async def test_reading_a_reference_file_is_audited_too(skills_dir):
    agent, llm = agent_with(
        skills_dir, [tool_call("read_skill_file", skill="refund-policy", path="references/matrix.md"), "ok"]
    )
    result = await agent.run("go")
    ev = next(e for e in result.events if e.kind is EventKind.SKILL_FILE_READ)
    assert ev.data["skill"] == "refund-policy" and ev.data["path"] == "references/matrix.md"
    assert ev.data["bytes"] == len("| late | 25% |\n") and len(ev.data["sha256"]) == 64
    assert tool_texts(llm, 1) == ["| late | 25% |\n"]


async def test_two_skills_loaded_in_parallel_emit_two_events(skills_dir):
    agent, _ = agent_with(
        skills_dir,
        [tool_calls(("load_skill", {"name": "refund-policy"}), ("load_skill", {"name": "tone-guide"})), "ok"],
    )
    result = await agent.run("go")
    loaded = [e.data["skill"] for e in result.events if e.kind is EventKind.SKILL_LOADED]
    assert sorted(loaded) == ["refund-policy", "tone-guide"]


async def test_events_are_stored_in_the_session_history(skills_dir):
    agent, _ = agent_with(skills_dir, [tool_call("load_skill", name="tone-guide"), "ok"])
    r = await agent.run("go")
    session = await agent._default_runner().session_service.get_session(
        app_name="agentforge", user_id="default", session_id=r.session_id
    )
    assert EventKind.SKILL_LOADED in [e.kind for e in session.events]
    assert all(m.role in ("user", "assistant", "tool") for m in session.history())


async def test_bad_requests_become_errors_the_model_can_read(skills_dir, tmp_path):
    agent, llm = agent_with(
        skills_dir,
        [
            tool_call("load_skill", name="nope"),
            tool_call("read_skill_file", skill="refund-policy", path="../../etc/passwd"),
            tool_call("read_skill_file", skill="refund-policy", path="/etc/passwd"),
            "I could not.",
        ],
    )
    result = await agent.run("go")
    errors = [e.error for e in result.events if e.kind is EventKind.TOOL_RESULT]
    assert "Available skills: refund-policy, tone-guide" in errors[0]
    assert "must be relative" in errors[1] and "must be relative" in errors[2]
    assert not any(e.kind in (EventKind.SKILL_LOADED, EventKind.SKILL_FILE_READ) for e in result.events)
    assert all(str(tmp_path) not in (e or "") for e in errors)  # no host paths leak to the model
    assert result.text == "I could not."


async def test_skill_edited_after_startup_is_audited_with_the_served_hash(skills_dir):
    agent, _ = agent_with(skills_dir, [tool_call("load_skill", name="refund-policy"), "ok"])
    startup_digest = agent.skills.get("refund-policy").digest
    md = skills_dir / "refund-policy" / "SKILL.md"
    md.write_text(REFUND_MD + "\n3. Hot-fixed rule.\n")
    result = await agent.run("go")
    ev = next(e for e in result.events if e.kind is EventKind.SKILL_LOADED)
    import hashlib

    assert ev.data["sha256"] == hashlib.sha256(md.read_bytes()).hexdigest()  # what was really served
    assert ev.data["digest"] == startup_digest  # ...next to the version the agent started with


# ============================ ctx.emit (used by skills; public for tools) ===================


async def test_sync_tools_can_emit_events_from_their_worker_thread():
    @tool
    def noisy(ctx: ToolContext) -> str:
        """Emits an event from a thread."""
        ctx.emit(Event(author=ctx.agent_name, kind=EventKind.SKILL_LOADED, data={"from": "thread"}))
        return "done"

    llm = MockLlm([tool_call("noisy"), "ok"])
    agent = Agent(model=llm, name="a", tools=[noisy])
    result = await agent.run("go")
    kinds = [e.kind for e in result.events]
    assert kinds == [EventKind.TOOL_CALL, EventKind.SKILL_LOADED, EventKind.TOOL_RESULT, EventKind.MESSAGE]


async def test_emit_from_async_tools_keeps_order_with_the_result():
    @tool
    async def chatty(ctx: ToolContext) -> str:
        """Emits twice."""
        for i in range(2):
            ctx.emit(Event(author="a", kind=EventKind.SKILL_LOADED, data={"i": i}))
            await asyncio.sleep(0)
        return "done"

    agent = Agent(model=MockLlm([tool_call("chatty"), "ok"]), name="a", tools=[chatty])
    result = await agent.run("go")
    assert [e.data["i"] for e in result.events if e.kind is EventKind.SKILL_LOADED] == [0, 1]
    assert result.events[-2].kind is EventKind.TOOL_RESULT


# ============================ agent card ====================================================


def spec(**kw):
    return AgentSpec(
        identity=AgentIdentity(
            agent_id="org.acme.support.eva_assistant.v1",
            name="Eva Assistant Agent",
            description="Helps.",
            agent_type="Support",
        ),
        specialization=Specialization(primary="code_review"),
        **kw,
    )


def test_card_lists_skills_with_digests(skills_dir, tmp_path):
    agent = Agent(model=MockLlm([]), name="eva", skills=skills_dir, spec=spec())
    card = agent.agent_card()
    by_name = {k["name"]: k for k in card["skills"]}
    assert set(by_name) == {"refund-policy", "tone-guide"}
    assert by_name["refund-policy"]["digest"] == agent.skills.get("refund-policy").digest
    assert by_name["refund-policy"]["version"] == "1.2.0" and "version" not in by_name["tone-guide"]
    path = agent.write_agent_card(tmp_path / "card.json")
    assert [k.name for k in load_spec(path).skills] == ["refund-policy", "tone-guide"]  # reloads fine


def test_card_without_skills_has_no_skills_key():
    assert "skills" not in Agent(model=MockLlm([]), name="eva", spec=spec()).agent_card()


def test_declaring_a_skill_the_agent_does_not_have_is_an_error(skills_dir):
    ghost = SkillRef(name="ghost-skill", description="Not real.", digest="0" * 64)
    agent = Agent(model=MockLlm([]), name="eva", skills=skills_dir, spec=spec(skills=[ghost]))
    with pytest.raises(ConfigurationError, match="ghost-skill"):
        agent.agent_card()


def test_skill_ref_is_validated_and_names_unique():
    with pytest.raises(ValueError):
        SkillRef(name="Bad_Name", description="d", digest="0" * 64)
    with pytest.raises(ValueError):
        SkillRef(name="ok-name", description="d", digest="not-a-digest")
    ref = SkillRef(name="ok-name", description="d", digest="a" * 64)
    with pytest.raises(ValueError, match="duplicate skill name"):
        spec(skills=[ref, ref])


def test_old_cards_without_skills_still_load():
    s = spec()
    assert s.skills is None and AgentSpec.model_validate(s.model_dump(exclude_none=True)).skills is None


def test_skill_tool_names_are_reserved_for_tasks():
    from agentforge import ToolDefinitionError, task

    def f() -> str:
        """F."""
        return "x"

    with pytest.raises(ToolDefinitionError, match="reserved"):
        task(name="load_skill")(f)


def test_skillset_helpers(skills_dir):
    s = load_skills(skills_dir)
    assert len(s) == 2 and "refund-policy" in s and "nope" not in s
    assert isinstance(s, SkillSet) and [k.name for k in s] == s.names
