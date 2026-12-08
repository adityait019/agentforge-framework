import json

import pytest
from pydantic import ValidationError

from agentforge.spec import (
    AgentIdentity,
    AgentSpec,
    Backend,
    Capabilities,
    Config,
    DeploymentConfiguration,
    Docker,
    Maintainers,
    MaintainersConfig,
    MiniMalAgentMetaCard,
    MinimalAgentMetaCard,
    Ownership,
    PrimarySpecialization,
    ReleaseStatus,
    RuntimeTechnology,
    SemanticVersioning,
    Specialization,
    Task,
    TaskConfig,
)
from agentforge.spec import schema as schema_mod

IDENTITY = dict(
    agent_id="org.bfsi_cto_kolkata.testing.code_reviewer.v2",
    name="Code Reviewer Agent",
    description="Review code and provide fixed code.",
    agent_type="Testing",
)


def identity(**over):
    return AgentIdentity(**{**IDENTITY, **over})


def full_task(**over):
    base = dict(
        name="generate_unit_tests",
        description="Generates tests.",
        is_async=True,
        input_schema="./in.json",
        output_schema="./out.json",
    )
    return Task(**{**base, **over})


# ---- the minimal spec: optional really means optional --------------------------------------


def test_minimal_spec_needs_only_identity_and_specialization():
    spec = AgentSpec(identity=identity(), specialization=Specialization(primary="code_review"))
    assert spec.tasks is None and spec.ownership is None and spec.capabilities is None
    assert spec.config == Config()  # empty, not required
    assert spec.runtime.language == "Python"  # auto-detected
    assert Specialization(primary="code_review").domain_specific is None


def test_every_optional_field_in_the_original_schema_defaults_to_none():
    assert identity().short_name is None
    o = Ownership(org="ABCD Labs", creator="Aditya Kumar")
    assert (o.sub_org, o.license, o.repository) == (None, None, None)
    m = Maintainers(name="Sayak Karui", contact="sayak@abcd.com")
    assert (m.role, m.availability) == (None, None)
    v = SemanticVersioning()
    assert v.version == "1.0.0" and v.status is None and v.release_date is None
    assert full_task().estimated_duration_sec is None


# ---- identity -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad", ["code_reviewer", "Org.Testing.Agent", "org..x.y", "org.testing.", ".org.test.x"]
)
def test_agent_id_must_be_reverse_dns(bad):
    with pytest.raises(ValidationError):
        identity(agent_id=bad)


def test_agent_id_accepts_documented_example_and_short_forms():
    assert identity().agent_id.startswith("org.")
    assert identity(agent_id="com.acme.agent1")  # 3 segments is fine


def test_name_allows_letters_digits_spaces_only():
    assert identity(name="Code Reviewer Agent 2")
    for bad in ["Code-Reviewer Agent", "Code Reviewer Agent!", "Reviewer"]:  # last: < 10 chars
        with pytest.raises(ValidationError):
            identity(name=bad)


def test_description_length_cap():
    assert identity(description="x" * 200)
    with pytest.raises(ValidationError):
        identity(description="x" * 201)
    with pytest.raises(ValidationError):
        identity(short_name="x" * 21)


def test_unknown_keys_are_rejected_to_catch_typos():
    with pytest.raises(ValidationError, match="Extra inputs"):
        identity(agent_typ="oops")


# ---- ownership / maintainers --------------------------------------------------------------------


def test_short_license_names_like_mit_are_valid():
    # the original min_length=4 rejected "MIT"
    assert Ownership(org="ABCD Labs", creator="Aditya Kumar", license="MIT").license == "MIT"


def test_repository_must_be_http_url():
    Ownership(org="ABCD Labs", creator="Aditya", repository="https://github.com/abcd/testing-agent")
    with pytest.raises(ValidationError):
        Ownership(org="ABCD Labs", creator="Aditya", repository="github.com/abcd/testing-agent")


def test_maintainer_contact_and_role():
    assert Maintainers(name="Sayak Karui", contact="https://github.com/sayak", role="lead").role == "lead"
    with pytest.raises(ValidationError, match="email address or an http"):
        Maintainers(name="Sayak Karui", contact="not-an-email-or-url")
    with pytest.raises(ValidationError):
        Maintainers(name="Sayak Karui", contact="sayak@abcd.com", role="boss")


def test_at_most_three_maintainers():
    m = {"name": "Sayak Karui", "contact": "sayak@abcd.com"}
    assert len(MaintainersConfig(maintainers=[m] * 3).maintainers) == 3
    with pytest.raises(ValidationError):
        MaintainersConfig(maintainers=[m] * 4)


# ---- versioning -------------------------------------------------------------------------------


@pytest.mark.parametrize("v", ["1.0.0", "2.3.1", "0.0.1", "1.2.3-rc.1", "1.2.3+build5"])
def test_valid_semver(v):
    assert SemanticVersioning(version=v).version == v


@pytest.mark.parametrize("v", ["1.0", "v1.0.0", "01.2.3", "1.2.3.4", "latest"])
def test_invalid_semver(v):
    with pytest.raises(ValidationError):
        SemanticVersioning(version=v)


def test_release_date_must_be_a_real_dd_mm_yyyy_date():
    assert SemanticVersioning(release_date="31-01-2025").release_date == "31-01-2025"
    for bad in ["2025-01-31", "31-02-2025", "1/1/2025"]:
        with pytest.raises(ValidationError, match="DD-MM-YYYY"):
            SemanticVersioning(release_date=bad)


def test_status_enum():
    assert SemanticVersioning(status="rc").status is ReleaseStatus.RC
    with pytest.raises(ValidationError):
        SemanticVersioning(status="deprciated")  # the typo from the original docs


# ---- specialization -----------------------------------------------------------------------------


def test_enum_matches_the_documented_table_exactly():
    assert {m.value for m in PrimarySpecialization} == set(schema_mod._CATEGORY_OF)
    assert len(PrimarySpecialization) == 38


def test_specialization_primary_is_validated_and_categorised():
    s = Specialization(primary="test_case_generation", domain_specific=["banking_transaction_validation"])
    assert s.primary.category == "Testing"
    assert PrimarySpecialization.API_TESTING.category == "API"
    with pytest.raises(ValidationError):
        Specialization(primary="make_coffee")


# ---- tasks --------------------------------------------------------------------------------------


def test_task_names_must_be_identifiers_and_unique():
    with pytest.raises(ValidationError):
        full_task(name="bad name")
    with pytest.raises(ValidationError, match="duplicate task name"):
        TaskConfig(task=[full_task(), full_task()])
    assert len(TaskConfig(task=[full_task(), full_task(name="other_task")]).task) == 2


def test_task_booleans_given_as_real_booleans_and_duration_positive():
    assert full_task(requires_human_approval=True, idempotent=False).idempotent is False
    with pytest.raises(ValidationError):
        full_task(estimated_duration_sec=0)


# ---- runtime / backend / docker / deployment ----------------------------------------------------


def test_runtime_detect_normalises_architecture(monkeypatch):
    monkeypatch.setattr("platform.machine", lambda: "x86_64")
    assert RuntimeTechnology.detect().architecture == "amd64"
    monkeypatch.setattr("platform.machine", lambda: "aarch64")
    assert RuntimeTechnology.detect(frameworks=["fastapi"]).frameworks == ["fastapi"]
    assert RuntimeTechnology.detect().architecture == "arm64"
    assert RuntimeTechnology.detect().language_version.count(".") == 1  # "3.12"


def test_backend_original_field_names_kept():
    b = Backend(redis_required=True, postgre_required=False, vector_store="pgvector", vector_dimensions=512)
    assert b.postgre_required is False
    with pytest.raises(ValidationError):
        Backend(redis_required=True, postgre_required=True, vector_dimensions=0)


def test_deployment_validation():
    ok = dict(
        live_url="http://a.sel.internal:8080",
        health_check_path="/health",
        readiness_check_path="/ready",
        port=8000,
    )
    assert DeploymentConfiguration(**ok).websocket_port is None
    for bad in [dict(port=0), dict(port=70000), dict(health_check_path="health"), dict(live_url="ftp://x")]:
        with pytest.raises(ValidationError):
            DeploymentConfiguration(**{**ok, **bad})


def test_docker_image_has_no_spaces_and_size_not_negative():
    assert Docker(image="ghcr.io/acme/x:1.0", dockerfile="./Dockerfile").size_mb is None
    with pytest.raises(ValidationError):
        Docker(image="bad image", dockerfile="./Dockerfile")
    with pytest.raises(ValidationError):
        Docker(image="a/b:1", dockerfile="./Dockerfile", size_mb=-1)


# ---- Config: names only, never values -----------------------------------------------------------


def test_config_accepts_names():
    c = Config(env_vars=["DATABASE_URL"], secrets=["OPENAI_API_KEY"], external_config=["./agent_card.json"])
    assert c.secrets == ["OPENAI_API_KEY"]


@pytest.mark.parametrize("pasted", ["sk-abcdef123456", "KEY=value", "my secret", "pa/th"])
def test_config_rejects_values_and_never_echoes_them(pasted):
    with pytest.raises(ValidationError) as ei:
        Config(secrets=[pasted])
    assert pasted not in str(ei.value)
    assert "never put a value here" in str(ei.value)


# ---- minimal card -------------------------------------------------------------------------------


def test_minimal_card_accepts_original_capitalised_key_and_old_class_name():
    data = {
        "identity": IDENTITY,
        "Specialization": {"primary": "code_review"},  # original (capitalised) key
        "capabilities": {"languages": ["Java"], "frameworks": ["springboot"], "platforms": ["JVM"]},
    }
    card = MiniMalAgentMetaCard.model_validate(data)
    assert MiniMalAgentMetaCard is MinimalAgentMetaCard
    assert card.specialization.primary is PrimarySpecialization.CODE_REVIEW
    assert "specialization" in card.model_dump()  # serialised with the fixed name
    assert card.tasks is None


def test_spec_to_minimal_card_requires_capabilities():
    from agentforge import ConfigurationError

    spec = AgentSpec(identity=identity(), specialization=Specialization(primary="code_review"))
    with pytest.raises(ConfigurationError, match="capabilities"):
        spec.to_minimal_card()
    spec.capabilities = Capabilities(languages=["Java"], frameworks=[], platforms=[])
    assert spec.to_minimal_card().capabilities.languages == ["Java"]


# ---- backward compatibility: a card written for the ORIGINAL schema still loads ----------------


def test_card_in_original_shape_loads():
    original_style = {
        "identity": {**IDENTITY, "short_name": "CodeX"},
        "specialization": {"primary": "code_review", "domain_specific": ["banking_transaction_validation"]},
        "tasks": {
            "task": [
                {
                    "name": "review_code",
                    "description": "Reviews code.",
                    "is_async": False,
                    "input_schema": "./i.json",
                    "output_schema": "./o.json",
                    "estimated_duration_sec": 30,
                    "requires_human_approval": True,
                    "idempotent": True,
                }
            ]
        },
        "runtime": {
            "language": "Java",
            "language_version": "17",
            "frameworks": ["springboot"],
            "os_type": "Linux",
            "architecture": "amd64",
        },
        "config": {
            "env_vars": ["DATABASE_URL"],
            "external_config": ["./agent_card.json"],
            "secrets": ["OPENAI_API_KEY"],
        },
        "ownership": {
            "org": "ABCD Labs",
            "sub_org": "development",
            "creator": "Aditya Kumar",
            "license": "Apache-2.0",
            "repository": "https://github.com/abcd/testing-agent",
        },
        "maintainers": {
            "maintainers": [
                {
                    "name": "Sayak Karui",
                    "contact": "sayak@abcd.com",
                    "role": "contributor",
                    "availability": "UTC-5 (EST)",
                }
            ]
        },
        "versioning": {"version": "2.3.1", "release_date": "01-01-2025", "status": "stable"},
        "backend": {
            "redis_required": True,
            "postgre_required": True,
            "vector_store": "pgvector",
            "vector_dimensions": 512,
            "redis_modules": ["RedisJSON"],
        },
        "docker": {
            "image": "ghcr.io/acme/junit-generator:2.3.1",
            "dockerfile": "./Dockerfile",
            "compose_file": "./docker-compose.yml",
            "base_image": "eclipse-temurin:17-jre-alpine",
            "size_mb": 245,
        },
        "deployment": {
            "live_url": "http://junit-generator.sel.internal:8080",
            "health_check_path": "/health",
            "readiness_check_path": "/ready",
            "port": 8000,
            "websocket_port": 8001,
        },
        "capabilities": {"languages": ["Java"], "frameworks": ["springboot"], "platforms": ["JVM"]},
    }
    spec = AgentSpec.model_validate(original_style)
    assert spec.runtime.language == "Java"  # explicit runtime is not overwritten by detection
    assert json.loads(spec.model_dump_json(exclude_none=True))["backend"]["postgre_required"] is True
