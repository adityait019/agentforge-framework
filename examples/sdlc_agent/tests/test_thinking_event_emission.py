import pytest

from agentforge.agents.llm_agent import Agent
from agentforge.events import EventKind
from agentforge.models.base import Message
from agentforge.models.config import LlmConfig
from agentforge.models.custom_adapter import from_openai_response
from agentforge.models.mock import MockLlm
from agentforge.runner import Runner
from agentforge.sessions.in_memory import InMemorySessionService


@pytest.mark.asyncio
async def test_thinking_event_emitted_when_thinking_content():
    reply = Message.assistant("Final Answer", thinking_content="Let me think through this...")
    llm = MockLlm([reply])
    agent = Agent(model=llm, name="thinking_agent")

    result = await agent.run("Solve this problem")

    kinds = [e.kind for e in result.events]
    assert EventKind.THINKING in kinds
    assert kinds == [EventKind.THINKING, EventKind.MESSAGE]

    thinking_evt = next(e for e in result.events if e.kind == EventKind.THINKING)
    assert thinking_evt.data == {"thinking_content": "Let me think through this..."}
    assert result.text == "Final Answer"


@pytest.mark.asyncio
async def test_no_thinking_event_for_standard_model():
    reply = Message.assistant("Standard answer without thinking", thinking_content=None)
    llm = MockLlm([reply])
    agent = Agent(model=llm, name="standard_agent")

    result = await agent.run("Hello")

    kinds = [e.kind for e in result.events]
    assert EventKind.THINKING not in kinds
    assert kinds == [EventKind.MESSAGE]
    assert result.text == "Standard answer without thinking"


@pytest.mark.asyncio
async def test_thinking_content_not_in_session_history():
    reply = Message.assistant("Final Answer", thinking_content="Secret internal thoughts")
    llm = MockLlm([reply])
    agent = Agent(model=llm, name="history_agent")

    svc = InMemorySessionService()
    runner = Runner(agent=agent, session_service=svc)

    await runner.run("Hello", session_id="ses_test", user_id="user_1")

    session = await svc.get_session(app_name=runner.app_name, user_id="user_1", session_id="ses_test")
    assert session is not None
    history = session.history()
    assert len(history) > 0

    for msg in history:
        assert msg.thinking_content is None


def test_deepseek_think_tag_extraction():
    raw = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": (
                        "<think>\nEvaluating user stories and dependencies.\n</think>\n"
                        "Derived 3 user stories successfully."
                    ),
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
    }

    response = from_openai_response(raw)
    assert response.message.thinking_content == "Evaluating user stories and dependencies."
    assert response.message.content == "Derived 3 user stories successfully."


@pytest.mark.asyncio
async def test_thinking_event_suppressed_when_disabled():
    reply = Message.assistant("Result", thinking_content="Thinking...")
    cfg = LlmConfig(model="o3-mini", emit_thinking_events=False)
    llm = MockLlm([reply])
    # Attach config to llm for the agent to inspect
    llm.config = cfg
    agent = Agent(model=llm, name="suppressed_agent")

    result = await agent.run("Hello")
    kinds = [e.kind for e in result.events]
    assert EventKind.THINKING not in kinds
    assert kinds == [EventKind.MESSAGE]
