import json

import pytest

from agentforge import (
    Agent,
    AgentIdentity,
    AgentRunError,
    AgentSpec,
    Capabilities,
    ConfigurationError,
    LlmConfig,
    MockLlm,
    Runner,
    Specialization,
    check_config,
    load_spec,
)
from agentforge.secret_sources import get_secret
from agentforge.spec import Config, build_card, spec_json_schema, write_card


def make_spec(**config) -> AgentSpec:
    return AgentSpec(
        identity=AgentIdentity(
            agent_id="org.acme.testing.reviewer.v1",
            name="Code Reviewer Agent",
            description="Reviews code and suggests fixes.",
            agent_type="Testing",
        ),
        specialization=Specialization(primary="code_review"),
        capabilities=Capabilities(languages=["Python"], frameworks=["fastapi"], platforms=["Linux"]),
        config=Config(**config),
    )


# ---- secrets ------------------------------------------------------------------------------------


def test_get_secret_sources_in_order(tmp_path):
    (tmp_path / "FROM_DIR").write_text("dir-value\n")
    (tmp_path / "ref.txt").write_text("file-value\n")
    env = {"FROM_ENV": "env-value", "VIA_FILE_FILE": str(tmp_path / "ref.txt"), "EMPTY": ""}
    assert get_secret("FROM_ENV", environ=env, secrets_dir=tmp_path) == "env-value"
    assert get_secret("VIA_FILE", environ=env, secrets_dir=tmp_path) == "file-value"  # NAME_FILE
    assert get_secret("FROM_DIR", environ=env, secrets_dir=tmp_path) == "dir-value"  # secrets dir
    assert get_secret("EMPTY", environ=env, secrets_dir=tmp_path) is None  # empty == missing
    assert get_secret("NOPE", environ=env, secrets_dir=tmp_path) is None


def test_get_secret_blocks_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        get_secret("../etc/passwd", environ={}, secrets_dir=tmp_path)


# ---- check_config -------------------------------------------------------------------------------


def test_check_config_reports_everything_at_once(tmp_path):
    cfg = Config(
        env_vars=["DATABASE_URL", "REDIS_URL"],
        secrets=["OPENAI_API_KEY"],
        external_config=["./agent_card.json", "./policy.yaml"],
    )
    (tmp_path / "agent_card.json").write_text("{}")
    check = check_config(cfg, environ={"DATABASE_URL": "x"}, base_dir=tmp_path, secrets_dir=tmp_path)
    assert not check.ok
    assert check.missing_env_vars == ("REDIS_URL",)
    assert check.missing_secrets == ("OPENAI_API_KEY",)
    assert check.missing_files == ("./policy.yaml",)
    assert len(check.problems()) == 3
    with pytest.raises(ConfigurationError) as ei:
        check.raise_if_failed("reviewer")
    msg = str(ei.value)
    assert "reviewer" in msg and "REDIS_URL" in msg and "OPENAI_API_KEY_FILE" in msg


def test_check_config_ok_and_never_contains_values(tmp_path):
    cfg = Config(env_vars=["A"], secrets=["S"])
    check = check_config(cfg, environ={"A": "1", "S": "super-secret-value"}, base_dir=tmp_path)
    assert check.ok and "super-secret-value" not in repr(check)
    check.raise_if_failed()  # no error


def test_secret_satisfied_by_docker_style_file(tmp_path):
    (tmp_path / "DB_PASSWORD").write_text("pw")
    assert check_config(Config(secrets=["DB_PASSWORD"]), environ={}, secrets_dir=tmp_path).ok


# ---- Agent / Runner integration -------------------------------------------------------------------


def test_agent_without_spec_validates_trivially_and_cannot_make_a_card():
    agent = Agent(model=MockLlm([]), name="plain")
    assert agent.validate_config().ok
    with pytest.raises(ConfigurationError, match="no spec"):
        agent.agent_card()


def test_agent_description_defaults_from_spec_but_explicit_wins():
    spec = make_spec()
    assert Agent(model=MockLlm([]), name="a", spec=spec).description == "Reviews code and suggests fixes."
    assert Agent(model=MockLlm([]), name="a", description="mine", spec=spec).description == "mine"


def test_agent_validate_config_raises_with_agent_name(monkeypatch):
    monkeypatch.delenv("SEL_TEST_MISSING", raising=False)
    agent = Agent(model=MockLlm([]), name="reviewer", spec=make_spec(env_vars=["SEL_TEST_MISSING"]))
    with pytest.raises(ConfigurationError) as ei:
        agent.validate_config()
    assert "reviewer" in str(ei.value) and "SEL_TEST_MISSING" in str(ei.value)
    check = agent.validate_config(raise_on_error=False)
    assert check.missing_env_vars == ("SEL_TEST_MISSING",)
    assert agent.validate_config(environ={"SEL_TEST_MISSING": "1"}).ok


async def test_runner_validates_before_first_run_and_raises_configuration_error(monkeypatch):
    monkeypatch.delenv("SEL_TEST_VAR", raising=False)
    llm = MockLlm(["hello"])
    agent = Agent(model=llm, name="a", spec=make_spec(env_vars=["SEL_TEST_VAR"]))
    with pytest.raises(ConfigurationError, match="SEL_TEST_VAR") as ei:
        await agent.run("hi")
    assert not isinstance(ei.value, AgentRunError)
    assert llm.requests == []  # the model was never called

    monkeypatch.setenv("SEL_TEST_VAR", "now-set")  # fix the environment -> retry works
    assert (await agent.run("hi")).text == "hello"


async def test_runner_can_skip_validation(monkeypatch):
    monkeypatch.delenv("SEL_TEST_VAR", raising=False)
    agent = Agent(model=MockLlm(["ok"]), name="a", spec=make_spec(env_vars=["SEL_TEST_VAR"]))
    assert (await Runner(agent, validate_config=False).run("hi")).text == "ok"


def test_llm_config_resolves_api_key_from_secret_file(tmp_path, monkeypatch):
    monkeypatch.delenv("SEL_API_KEY", raising=False)
    key_file = tmp_path / "key"
    key_file.write_text("sk-from-file\n")
    monkeypatch.setenv("SEL_API_KEY_FILE", str(key_file))
    assert LlmConfig(model="m", api_key_env="SEL_API_KEY").resolve_api_key() == "sk-from-file"


def test_llm_config_rejects_a_pasted_key_as_api_key_env():
    with pytest.raises(ConfigurationError, match="NAME"):
        LlmConfig(model="m", api_key_env="sk-abc123").resolve_api_key()


# ---- cards ----------------------------------------------------------------------------------------


def test_build_card_omits_none_and_uses_plain_json_values():
    card = build_card(make_spec())
    assert card["specialization"] == {"primary": "code_review"}  # enum -> string, None omitted
    assert "ownership" not in card and "tasks" not in card
    assert card["identity"]["agent_id"] == "org.acme.testing.reviewer.v1"
    json.dumps(card)  # fully serialisable


def test_minimal_card_has_only_the_four_sections():
    assert set(build_card(make_spec(), minimal=True)) == {
        "identity",
        "specialization",
        "capabilities",
    }


def test_write_and_reload_round_trip(tmp_path):
    spec = make_spec(env_vars=["DATABASE_URL"], secrets=["OPENAI_API_KEY"])
    path = write_card(spec, tmp_path / "nested" / "agent_card.json")
    assert path.read_text().endswith("}\n")
    assert load_spec(path) == spec
    assert load_spec(build_card(spec)) == spec  # from a dict too


def test_agent_writes_its_own_card_and_card_satisfies_its_own_external_config(tmp_path):
    # the "./agent_card.json" example from the schema: the card is a config file the agent needs
    spec = make_spec(external_config=["agent_card.json"])
    agent = Agent(model=MockLlm([]), name="reviewer", spec=spec)
    assert not agent.validate_config(base_dir=tmp_path, raise_on_error=False).ok
    agent.write_agent_card(tmp_path / "agent_card.json")
    assert agent.validate_config(base_dir=tmp_path).ok


def test_json_schema_export():
    s = spec_json_schema()
    assert s["required"] == ["identity", "specialization"]
    assert "primary" in json.dumps(s)
