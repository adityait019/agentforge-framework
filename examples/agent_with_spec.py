"""Run:  python examples/agent_with_spec.py

Shows SEL metadata on an agent: card export and fail-fast config validation.
"""

import tempfile
from pathlib import Path

from agentforge import (
    Agent,
    AgentIdentity,
    AgentSpec,
    Capabilities,
    ConfigurationError,
    MockLlm,
    Specialization,
)
from agentforge.spec import Config, Ownership, SemanticVersioning

spec = AgentSpec(
    identity=AgentIdentity(
        agent_id="org.bfsi_cto_kolkata.testing.code_reviewer.v2",
        name="Code Reviewer Agent",
        description="Review code and provide fixed code.",
        short_name="CodeX",
        agent_type="Testing",
    ),
    specialization=Specialization(primary="code_review"),
    capabilities=Capabilities(languages=["Python"], frameworks=["fastapi"], platforms=["Linux"]),
    ownership=Ownership(org="ABCD Labs", creator="Aditya Kumar", license="Apache-2.0"),
    versioning=SemanticVersioning(version="2.0.0", release_date="01-01-2026", status="beta"),
    # Names only. Values come from the environment / Docker secrets at runtime.
    config=Config(env_vars=["LOG_LEVEL"], secrets=["OPENAI_API_KEY"]),
)

agent = Agent(
    model=MockLlm(["LGTM."]),
    name="code_reviewer",
    instruction="You review code.",
    spec=spec,  # description defaults to spec.identity.description
)

with tempfile.TemporaryDirectory() as tmp:
    card = agent.write_agent_card(Path(tmp) / "agent_card.json")
    print(card.read_text()[:300], "...\n")

# Fail fast: report every missing item at once (names only, never values).
try:
    agent.validate_config(environ={})
except ConfigurationError as exc:
    print(exc)

# With the environment in place, the agent runs.
check = agent.validate_config(environ={"LOG_LEVEL": "INFO", "OPENAI_API_KEY": "x"})
print("\nconfig ok:", check.ok)
