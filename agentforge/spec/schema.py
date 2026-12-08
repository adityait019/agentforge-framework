"""SEL Std Agent Meta Data Schema.

Cleaned-up version of sel_schema.py. JSON key names are unchanged, so existing agent cards still
load. What changed: optional fields really are optional, values are validated (agent_id, semver,
dates, enums, URLs, ports, env-var names), unknown keys are rejected (catches typos), and
`runtime`/`config` have sensible defaults.
"""

import platform
import re
import sys
from datetime import datetime
from enum import StrEnum
from typing import Self

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from agentforge.errors import ConfigurationError


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


_AGENT_ID = r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$"
_HUMAN_NAME = r"^[A-Za-z0-9 ]+$"
_IDENT = r"^[A-Za-z_][A-Za-z0-9_]*$"
_HTTP_URL = r"^https?://\S+$"
_SEMVER = (
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$"
)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_URL = re.compile(_HTTP_URL)


# ---- identity & ownership ---------------------------------------------------------------------


class AgentIdentity(_Model):
    """Every agent must have a unique identity."""

    agent_id: str = Field(
        min_length=10,
        pattern=_AGENT_ID,
        description="Globally unique id in reverse-DNS dot notation: lowercase letters, digits, "
        "'_' and at least two dot-separated segments.",
        examples=["org.bfsi_cto_kolkata.testing.code_reviewer.v2"],
    )
    name: str = Field(
        min_length=10,
        pattern=_HUMAN_NAME,
        description="Human-readable name: letters, digits and spaces only.",
        examples=["Code Reviewer Agent"],
    )
    description: str = Field(
        min_length=1,
        max_length=200,
        description="Concise summary, at most 200 characters.",
        examples=["Review code and provide fixed code."],
    )
    short_name: str | None = Field(
        default=None, max_length=20, description="UI-friendly name.", examples=["CodeX"]
    )
    agent_type: str = Field(
        min_length=1,
        max_length=20,
        description="SDLC phase the agent belongs to (free text; no fixed list is defined).",
        examples=["Testing", "Development"],
    )


class Ownership(_Model):
    """Attribution, for accountability and trust."""

    org: str = Field(min_length=4, description="Primary organization or community.", examples=["ABCD Labs"])
    sub_org: str | None = Field(
        default=None, min_length=4, description="Department, team or working group.", examples=["development"]
    )
    creator: str = Field(
        min_length=4, description="Individual or entity that created the agent.", examples=["Aditya Kumar"]
    )
    license: str | None = Field(
        default=None, min_length=2, description="Software license.", examples=["Apache-2.0", "MIT"]
    )
    repository: str | None = Field(
        default=None,
        min_length=10,
        pattern=_HTTP_URL,
        description="Public repository URL.",
        examples=["https://github.com/abcd/testing-agent"],
    )


class MaintainerRole(StrEnum):
    LEAD = "lead"
    CONTRIBUTOR = "contributor"
    REVIEWER = "reviewer"


class Maintainers(_Model):
    """A person responsible for supporting the agent."""

    name: str = Field(min_length=4, description="Full name.", examples=["Sayak Karui"])
    contact: str = Field(
        min_length=10,
        description="Email address or http(s) profile URL.",
        examples=["sayak@abcd.com", "https://github.com/sayak"],
    )
    role: MaintainerRole | None = Field(default=None, examples=["contributor"])
    availability: str | None = Field(
        default=None, description="Timezone or availability notes.", examples=["UTC-5 (EST)"]
    )

    @field_validator("contact")
    @classmethod
    def _contact_format(cls, v: str) -> str:
        if not (_EMAIL.match(v) or _URL.match(v)):
            raise ValueError("contact must be an email address or an http(s) URL")
        return v


class MaintainersConfig(_Model):
    maintainers: list[Maintainers] = Field(max_length=3, description="At most three maintainers.")


# ---- versioning -------------------------------------------------------------------------------


class ReleaseStatus(StrEnum):
    ALPHA = "alpha"  # experimental or limited testing
    BETA = "beta"  # functional with known limitations
    RC = "rc"  # release candidate, final testing
    STABLE = "stable"  # production-ready
    DEPRECATED = "deprecated"  # no longer maintained


class SemanticVersioning(_Model):
    version: str = Field(
        default="1.0.0",
        pattern=_SEMVER,
        description="Semantic version MAJOR.MINOR.PATCH (pre-release/build suffixes allowed).",
        examples=["2.3.1"],
    )
    release_date: str | None = Field(
        default=None, description="Release date, DD-MM-YYYY.", examples=["01-01-2025"]
    )
    changelog_url: str | None = Field(
        default=None,
        description="URL or path of CHANGELOG.md.",
        examples=["https://example.com/CHANGELOG.md"],
    )
    status: ReleaseStatus | None = Field(default=None, description="Production readiness.")

    @field_validator("release_date")
    @classmethod
    def _date_format(cls, v: str | None) -> str | None:
        if v is not None:
            try:
                datetime.strptime(v, "%d-%m-%Y")
            except ValueError:
                raise ValueError("release_date must be a real date formatted DD-MM-YYYY") from None
        return v


# ---- specialization & capabilities ------------------------------------------------------------

_CATEGORIES: dict[str, tuple[str, ...]] = {
    "Code Engineering": ("code_generation", "refactoring", "code_review", "code_smell_detection"),
    "Testing": ("test_case_generation", "test_data_generation", "test_execution", "test_result_analysis"),
    "Architecture": ("architecture_extraction", "architecture_design", "reverse_engineering"),
    "Documentation": ("documentation_generation", "api_documentation", "specification_writing"),
    "Security": ("security_review", "vulnerability_review", "penetration_testing", "compliance_audit"),
    "Analysis": ("static_analysis", "dynamic_analysis", "performance_optimization", "log_intelligence"),
    "DevOps": ("ci_cd_automation", "devops_automation", "monitoring_integration", "iac_generation"),
    "Data": ("data_modeling", "migration", "etl_pipeline_generation"),
    "Requirements": (
        "requirement_interpretation",
        "user_story_generation",
        "acceptance_criteria_generation",
    ),
    "API": ("api_design", "api_generation", "api_testing"),
    "Release": ("release_engineering", "deployment_automation", "rollback_automation"),
}
_CATEGORY_OF: dict[str, str] = {v: cat for cat, vs in _CATEGORIES.items() for v in vs}


class PrimarySpecialization(StrEnum):
    # Code Engineering
    CODE_GENERATION = "code_generation"
    REFACTORING = "refactoring"
    CODE_REVIEW = "code_review"
    CODE_SMELL_DETECTION = "code_smell_detection"
    # Testing
    TEST_CASE_GENERATION = "test_case_generation"
    TEST_DATA_GENERATION = "test_data_generation"
    TEST_EXECUTION = "test_execution"
    TEST_RESULT_ANALYSIS = "test_result_analysis"
    # Architecture
    ARCHITECTURE_EXTRACTION = "architecture_extraction"
    ARCHITECTURE_DESIGN = "architecture_design"
    REVERSE_ENGINEERING = "reverse_engineering"
    # Documentation
    DOCUMENTATION_GENERATION = "documentation_generation"
    API_DOCUMENTATION = "api_documentation"
    SPECIFICATION_WRITING = "specification_writing"
    # Security
    SECURITY_REVIEW = "security_review"
    VULNERABILITY_REVIEW = "vulnerability_review"
    PENETRATION_TESTING = "penetration_testing"
    COMPLIANCE_AUDIT = "compliance_audit"
    # Analysis
    STATIC_ANALYSIS = "static_analysis"
    DYNAMIC_ANALYSIS = "dynamic_analysis"
    PERFORMANCE_OPTIMIZATION = "performance_optimization"
    LOG_INTELLIGENCE = "log_intelligence"
    # DevOps
    CI_CD_AUTOMATION = "ci_cd_automation"
    DEVOPS_AUTOMATION = "devops_automation"
    MONITORING_INTEGRATION = "monitoring_integration"
    IAC_GENERATION = "iac_generation"
    # Data
    DATA_MODELING = "data_modeling"
    MIGRATION = "migration"
    ETL_PIPELINE_GENERATION = "etl_pipeline_generation"
    # Requirements
    REQUIREMENT_INTERPRETATION = "requirement_interpretation"
    USER_STORY_GENERATION = "user_story_generation"
    ACCEPTANCE_CRITERIA_GENERATION = "acceptance_criteria_generation"
    # API
    API_DESIGN = "api_design"
    API_GENERATION = "api_generation"
    API_TESTING = "api_testing"
    # Release
    RELEASE_ENGINEERING = "release_engineering"
    DEPLOYMENT_AUTOMATION = "deployment_automation"
    ROLLBACK_AUTOMATION = "rollback_automation"

    @property
    def category(self) -> str:
        return _CATEGORY_OF[self.value]


class Specialization(_Model):
    """Exactly one primary specialization per agent."""

    primary: PrimarySpecialization = Field(
        description="The agent's single primary specialization.", examples=["test_case_generation"]
    )
    domain_specific: list[str] | None = Field(
        default=None,
        description="Expertise in regulated or industry-specific engineering contexts.",
        examples=[["banking_transaction_validation"]],
    )


class Capabilities(_Model):
    """Languages, frameworks and platforms the agent can work with."""

    languages: list[str] = Field(
        description="Programming languages supported.", examples=[["Java", "Python"]]
    )
    frameworks: list[str] = Field(
        description="Frameworks or libraries supported.", examples=[["springboot", "fastapi"]]
    )
    platforms: list[str] = Field(description="Target platforms.", examples=[["JVM", "Android"]])


# ---- tasks ------------------------------------------------------------------------------------


class Task(_Model):
    """A discrete, executable action the agent can perform."""

    name: str = Field(
        pattern=_IDENT, description="Unique task identifier.", examples=["generate_unit_tests_from_method"]
    )
    description: str = Field(
        min_length=1,
        description="Human-readable description.",
        examples=["Generates JUnit 5 unit tests for a Java method with edge cases and mocks."],
    )
    is_async: bool = Field(description="True if execution takes longer than 60 seconds.", examples=[True])
    input_schema: str = Field(
        min_length=1,
        description="Path or URL of the JSON schema for inputs.",
        examples=["./schemas/generate_unit_tests_input.json"],
    )
    output_schema: str = Field(
        min_length=1,
        description="Path or URL of the JSON schema for outputs.",
        examples=["./schemas/generate_unit_tests_output.json"],
    )
    estimated_duration_sec: int | None = Field(
        default=None, gt=0, description="Estimated seconds to complete.", examples=[120]
    )
    requires_human_approval: bool | None = Field(
        default=None, description="Whether a human must review/approve.", examples=[True]
    )
    idempotent: bool | None = Field(
        default=None, description="Whether the task can be retried safely.", examples=[True]
    )


class TaskConfig(_Model):
    task: list[Task] = Field(description="The tasks this agent offers; names must be unique.")

    @model_validator(mode="after")
    def _unique_names(self) -> Self:
        seen: set[str] = set()
        for t in self.task:
            if t.name in seen:
                raise ValueError(f"duplicate task name {t.name!r}")
            seen.add(t.name)
        return self


# ---- runtime, backend, config -----------------------------------------------------------------

_ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


class RuntimeTechnology(_Model):
    """Technology stack the agent runs on."""

    language: str = Field(description="Primary programming language.", examples=["Python"])
    language_version: str = Field(description="Language version.", examples=["3.12"])
    frameworks: list[str] = Field(description="Core frameworks used.", examples=[["agentforge", "fastapi"]])
    os_type: str = Field(description="Operating system.", examples=["Linux"])
    architecture: str = Field(description="CPU architecture.", examples=["amd64"])

    @classmethod
    def detect(cls, frameworks: list[str] | None = None) -> Self:
        """Describe the interpreter and machine we are running on right now."""
        machine = platform.machine().lower()
        return cls(
            language="Python",
            language_version=f"{sys.version_info.major}.{sys.version_info.minor}",
            frameworks=frameworks if frameworks is not None else ["agentforge"],
            os_type=platform.system() or "Unknown",
            architecture=_ARCH.get(machine, machine or "unknown"),
        )


class Backend(_Model):
    """Open-source, cloud-agnostic backend components the agent needs."""

    redis_required: bool = Field(description="JSON storage, transcripts, session state, queues, cache.")
    postgre_required: bool = Field(description="Relational metadata, audit logs, execution history.")
    vector_store: str | None = Field(default=None, examples=["pgvector"])
    vector_dimensions: int | None = Field(default=None, gt=0, examples=[512])
    redis_modules: list[str] | None = Field(default=None, examples=[["RedisSearch", "RedisJSON"]])


class Config(_Model):
    """Names of everything the agent needs from its environment. NAMES ONLY, never values.

    Values come from environment variables, a secrets manager or mounted files at runtime.
    Input values are hidden in validation errors so a pasted secret is never echoed back.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)

    env_vars: list[str] = Field(
        default_factory=list,
        description="Required environment variable names.",
        examples=[["DATABASE_URL", "REDIS_URL", "LOG_LEVEL"]],
    )
    external_config: list[str] = Field(
        default_factory=list,
        description="Paths of external configuration files that must exist.",
        examples=[["./agent_card.json"]],
    )
    secrets: list[str] = Field(
        default_factory=list, description="Required secret NAMES (not values).", examples=[["OPENAI_API_KEY"]]
    )

    @field_validator("env_vars", "secrets")
    @classmethod
    def _names_only(cls, names: list[str]) -> list[str]:
        for n in names:
            if not re.match(_IDENT, n):
                raise ValueError(
                    "entries must be variable NAMES (letters, digits, '_'); never put a value here"
                )
        return names


class Docker(_Model):
    """How the agent is built and packaged. Descriptive only; no build logic."""

    image: str = Field(
        pattern=r"^\S+$",
        description="Fully qualified container image URI.",
        examples=["ghcr.io/acme/junit-generator:2.3.1"],
    )
    dockerfile: str = Field(
        min_length=1, description="Dockerfile path in the repo.", examples=["./Dockerfile"]
    )
    compose_file: str | None = Field(default=None, examples=["./docker-compose.yml"])
    base_image: str | None = Field(default=None, examples=["python:3.12-slim"])
    size_mb: int | None = Field(default=None, ge=0, examples=[245])


class DeploymentConfiguration(_Model):
    """Where and how a live agent is exposed. Descriptive only."""

    live_url: str = Field(
        pattern=_HTTP_URL,
        description="Base URL of the deployment.",
        examples=["http://agent.sel.internal:8080"],
    )
    health_check_path: str = Field(pattern=r"^/\S*$", examples=["/health"])
    readiness_check_path: str = Field(pattern=r"^/\S*$", examples=["/ready"])
    port: int = Field(ge=1, le=65535, description="Primary HTTP port.", examples=[8000])
    websocket_port: int | None = Field(
        default=None, ge=1, le=65535, description="Dedicated WebSocket port, if different.", examples=[8001]
    )


# ---- skills -----------------------------------------------------------------------------------


class SkillRef(_Model):
    """A skill the agent carries (instructions it reads on demand). Generated from the code."""

    name: str = Field(
        pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$",
        max_length=64,
        examples=["refund-policy"],
        description="Skill name: lowercase letters, digits and hyphens.",
    )
    description: str = Field(min_length=1, max_length=1024, description="When to use the skill.")
    digest: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="SHA-256 over every file in the skill folder: identifies the exact version.",
    )
    version: str | None = Field(default=None, max_length=64, examples=["1.2.0"])


# ---- the spec ---------------------------------------------------------------------------------


class AgentSpec(_Model):
    """Full agent metadata. Only identity and specialization are required."""

    identity: AgentIdentity
    specialization: Specialization
    tasks: TaskConfig | None = None
    runtime: RuntimeTechnology = Field(default_factory=RuntimeTechnology.detect)
    config: Config = Field(default_factory=Config)
    ownership: Ownership | None = None
    maintainers: MaintainersConfig | None = None
    versioning: SemanticVersioning | None = None
    backend: Backend | None = None
    docker: Docker | None = None
    deployment: DeploymentConfiguration | None = None
    capabilities: Capabilities | None = None
    skills: list[SkillRef] | None = None

    @model_validator(mode="after")
    def _unique_skill_names(self) -> Self:
        names = [k.name for k in self.skills or []]
        if len(names) != len(set(names)):
            raise ValueError("duplicate skill name")
        return self

    def to_minimal_card(self) -> "MinimalAgentMetaCard":
        if self.capabilities is None:
            raise ConfigurationError("capabilities are required to build a minimal card")
        return MinimalAgentMetaCard(
            identity=self.identity,
            specialization=self.specialization,
            tasks=self.tasks,
            capabilities=self.capabilities,
        )


class MinimalAgentMetaCard(_Model):
    identity: AgentIdentity
    specialization: Specialization = Field(validation_alias=AliasChoices("specialization", "Specialization"))
    tasks: TaskConfig | None = None
    capabilities: Capabilities


MiniMalAgentMetaCard = MinimalAgentMetaCard  # original (misspelled) name, kept for compatibility
