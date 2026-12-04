from agentforge.models.base import LlmRequest, Message
from agentforge.models.config import LlmConfig
from agentforge.models.custom_adapter import CustomLlm, _from_gemini_response


def test_gemini_thought_parts_extracted():
    raw = {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [
                        {"thought": True, "text": "Analyzing system constraints and architecture."},
                        {"thought": True, "text": "Double check consistency with CRD."},
                        {"text": "The Solution Architecture is ready."},
                    ],
                },
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 50,
            "candidatesTokenCount": 100,
            "totalTokenCount": 150,
        },
    }

    response = _from_gemini_response(raw)
    assert response.message.thinking_content == (
        "Analyzing system constraints and architecture.\n"
        "Double check consistency with CRD."
    )
    assert response.message.content == "The Solution Architecture is ready."


def test_gemini_answer_parts_separated():
    raw = {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [
                        {"text": "Section 1: Architecture."},
                        {"text": "Section 2: API Contract."},
                    ],
                },
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 20,
            "candidatesTokenCount": 30,
            "totalTokenCount": 50,
        },
    }

    response = _from_gemini_response(raw)
    assert response.message.thinking_content is None
    assert response.message.content == "Section 1: Architecture.\nSection 2: API Contract."


def test_gemini_payload_thinking_budget():
    cfg = LlmConfig(
        model="gemini-2.0-flash-thinking-exp",
        thinking_budget_tokens=4096,
        temperature=0.7,
    )
    llm = CustomLlm(cfg, backend="gemini", api_key="fake-key")
    payload = llm._gemini_payload(LlmRequest(messages=[Message.user("Hello")]))

    assert "generationConfig" in payload
    gen = payload["generationConfig"]
    assert gen["temperature"] == 0.7
    assert gen["thinkingConfig"] == {"thinkingBudget": 4096}
