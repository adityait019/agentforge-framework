# How-To: Creating an Agent

This step-by-step guide walks you through creating a production-grade agent in `agentforge-framework`.

---

## Step 1: Configure the Model

First, define your model settings. You can use declarative `LlmConfig` or load settings from your `.env` file via `load_llm_config()`:

```python
from agentforge import load_llm_config

# Reads AZURE_OPENAI_* or GEMINI_* settings automatically
model = load_llm_config()
```

Or configure manually:

```python
from agentforge import LlmConfig

# Direct HTTP adapter (no external SDK or litellm required)
model = LlmConfig(
    model="gpt-4o-mini",
    provider="custom_azure",  # or "custom_gemini", "custom_openai"
    api_key_env="AZURE_OPENAI_API_KEY",
    api_base="https://your-resource.openai.azure.com/",
    temperature=0.2,
    extra={"api_version": "2024-08-01-preview"},
)
```

---

## Step 2: Craft System Instructions

System prompts can be static strings or dynamic callables:

```python
# Static instruction
instruction = (
    "You are a Level-2 IT Support Agent. Assist employees with password resets, "
    "VPN diagnostics, and software provisioning. Follow company security policies strictly."
)

# Dynamic instruction (receives InvocationContext)
def dynamic_instruction(ctx) -> str:
    user_dept = ctx.session.state.get("department", "Engineering")
    return f"{instruction} The current employee belongs to the '{user_dept}' department."
```

---

## Step 3: Implement Domain Tools

Convert business logic functions into tools using `@tool` or `@task`:

```python
from agentforge import tool, ToolContext

@tool
def check_vpn_status(username: str, ctx: ToolContext) -> dict:
    """Check connectivity and active VPN tunnels for an employee.

    Args:
        username: Corporate employee username.
    """
    return {"username": username, "status": "active", "gateway": "us-east-vpn"}
```

---

## Step 4: Add SEL Metadata & Governance

Declare runtime requirements and metadata using `AgentSpec`:

```python
from agentforge import AgentIdentity, AgentSpec, Capabilities, Specialization
from agentforge.spec import Config

spec = AgentSpec(
    identity=AgentIdentity(
        agent_id="corp.it.support_agent.v1",
        name="IT Support Assistant",
        description="Assists employees with corporate IT troubleshooting.",
        agent_type="CustomerService",
    ),
    specialization=Specialization(primary="customer_support"),
    capabilities=Capabilities(languages=["Python"], frameworks=["fastapi"]),
    config=Config(env_vars=["CORP_VPN_ENDPOINT"], secrets=["IT_API_TOKEN"]),
)
```

---

## Step 5: Instantiate the Agent

Assemble the components:

```python
from agentforge import Agent

agent = Agent(
    model=model,
    name="it_support_bot",
    instruction=dynamic_instruction,
    tools=[check_vpn_status],
    spec=spec,
    max_steps=10,
)
```

---

## Step 6: Validate Configuration at Startup

Fail fast if required environment variables or secrets are missing:

```python
# Validates that CORP_VPN_ENDPOINT and IT_API_TOKEN are set
agent.validate_config()
```

---

## Step 7: Run and Test

```python
import asyncio

async def main():
    result = await agent.run("Is my VPN tunnel working? Username: jdoe")
    print(result.text)

asyncio.run(main())
```

---

## Step 8: Export Agent Card

Publish `agent_card.json` and generated task schemas for documentation or microservice catalogs:

```python
agent.write_agent_card("agent_card.json")
```
