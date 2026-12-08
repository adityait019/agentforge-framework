import json

import pytest

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    Capabilities,
    ConfigurationError,
    MockLlm,
    Specialization,
    load_spec,
    task,
)
from agentforge.spec import Task, TaskConfig


def make_spec(**kw) -> AgentSpec:
    return AgentSpec(
        identity=AgentIdentity(
            agent_id="org.acme.testing.reviewer.v1",
            name="Code Reviewer Agent",
            description="Reviews code.",
            agent_type="Testing",
        ),
        specialization=Specialization(primary="code_review"),
        capabilities=Capabilities(languages=["Python"], frameworks=[], platforms=[]),
        **kw,
    )


@task(estimated_duration_sec=120, requires_human_approval=True, idempotent=True)
def generate_tests(method: str, max_cases: int = 5) -> dict:
    """Generate unit tests for a method."""
    return {"tests": max_cases}


@task
def lint(path: str) -> list[str]:
    """Lint a file."""
    return []


def test_card_tasks_are_generated_from_the_code():
    agent = Agent(model=MockLlm([]), name="a", tools=[generate_tests, lint], spec=make_spec())
    card = agent.agent_card()
    by_name = {t["name"]: t for t in card["tasks"]["task"]}
    gt = by_name["generate_tests"]
    assert gt["is_async"] is True  # 120 s > 60 s
    assert gt["requires_human_approval"] is True and gt["idempotent"] is True
    assert gt["estimated_duration_sec"] == 120
    assert gt["input_schema"] == "./schemas/generate_tests_input.json"
    assert by_name["lint"]["is_async"] is False
    assert "get_task_status" not in by_name  # built-in job tools are not SEL tasks


def test_write_card_writes_schema_files_and_the_card_reloads(tmp_path):
    agent = Agent(model=MockLlm([]), name="a", tools=[generate_tests, lint], spec=make_spec())
    card_path = agent.write_agent_card(tmp_path / "agent_card.json")

    inp = json.loads((tmp_path / "schemas" / "generate_tests_input.json").read_text())
    assert inp["required"] == ["method"] and inp["properties"]["max_cases"]["default"] == 5
    assert inp["$schema"].startswith("https://json-schema.org")
    out = json.loads((tmp_path / "schemas" / "lint_output.json").read_text())
    assert out["type"] == "array"

    spec = load_spec(card_path)  # the written card is a valid AgentSpec
    assert [t.name for t in spec.tasks.task] == ["generate_tests", "lint"]
    # every schema path in the card points at a file that exists, relative to the card
    for t in spec.tasks.task:
        assert (tmp_path / t.input_schema).is_file() and (tmp_path / t.output_schema).is_file()


def test_custom_schemas_dir_gets_a_correct_relative_path(tmp_path):
    agent = Agent(model=MockLlm([]), name="a", tools=[lint], spec=make_spec())
    agent.write_agent_card(tmp_path / "cards" / "card.json", schemas_dir=tmp_path / "shared")
    spec = load_spec(tmp_path / "cards" / "card.json")
    assert spec.tasks.task[0].input_schema == "../shared/lint_input.json"
    assert (tmp_path / "cards" / spec.tasks.task[0].input_schema).is_file()

    agent.write_agent_card(tmp_path / "flat.json", schemas_dir=tmp_path)
    assert load_spec(tmp_path / "flat.json").tasks.task[0].input_schema == "./lint_input.json"


def test_declared_but_unimplemented_task_is_an_error():
    declared = TaskConfig(
        task=[
            Task(
                name="ghost",
                description="Not implemented.",
                is_async=False,
                input_schema="./i.json",
                output_schema="./o.json",
            )
        ]
    )
    agent = Agent(model=MockLlm([]), name="a", tools=[lint], spec=make_spec(tasks=declared))
    with pytest.raises(ConfigurationError, match="ghost"):
        agent.agent_card()


def test_hand_declared_tasks_are_kept_when_the_agent_has_no_task_functions():
    declared = TaskConfig(
        task=[
            Task(
                name="remote_job",
                description="Runs elsewhere.",
                is_async=True,
                input_schema="./i.json",
                output_schema="./o.json",
            )
        ]
    )
    agent = Agent(model=MockLlm([]), name="a", spec=make_spec(tasks=declared))
    assert agent.agent_card()["tasks"]["task"][0]["name"] == "remote_job"


def test_implemented_tasks_replace_partial_declarations():
    declared = TaskConfig(
        task=[
            Task(
                name="lint",
                description="Old text.",
                is_async=True,
                input_schema="./old.json",
                output_schema="./old2.json",
            )
        ]
    )
    agent = Agent(model=MockLlm([]), name="a", tools=[lint], spec=make_spec(tasks=declared))
    t = agent.agent_card()["tasks"]["task"][0]
    assert t["description"] == "Lint a file." and t["is_async"] is False  # code wins


def test_minimal_card_includes_generated_tasks():
    agent = Agent(model=MockLlm([]), name="a", tools=[lint], spec=make_spec())
    assert agent.agent_card(minimal=True)["tasks"]["task"][0]["name"] == "lint"
