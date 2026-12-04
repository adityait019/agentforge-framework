# Reasoning Model Support — Implementation Plan

### `agentforge-framework` Core Library

> [!IMPORTANT]
> **Goal**: Add native support for OpenAI `o1`/`o3-mini`/`o4`, Anthropic extended thinking, DeepSeek-R1, and Gemini Thinking models — without breaking any existing agent.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Phase 1 — `LlmConfig` Extension](#phase-1--llmconfig-extension)
3. [Phase 2 — `Message` Extension](#phase-2--message-extension)
4. [Phase 3 — `EventKind.THINKING`](#phase-3--eventkindthinking)
5. [Phase 4 — Custom Adapter Updates](#phase-4--custom-adapter-updates)
6. [Phase 5 — LiteLLM Adapter Updates](#phase-5--litellm-adapter-updates)
7. [Phase 6 — Agent Loop](#phase-6--agent-loop)
8. [Phase 7 — Session History Filtering](#phase-7--session-history-filtering)
9. [Phase 8 — SDLC Config Integration](#phase-8--sdlc-config-integration)
10. [Phase 9 — Tests](#phase-9--tests)
11. [Design Decisions](#design-decisions)
12. [Model Compatibility Matrix](#model-compatibility-matrix)
13. [Rollout Order](#rollout-order)

---

## Architecture Overview

```mermaid
flowchart TD
    A["Agent.run_async()"] --> B["_build_messages()"]
    B --> C["LiteLlm / CustomLlm.generate()"]
    C --> D{"Reasoning model?"}
    D -- Yes --> E["Omit temperature\nUse max_completion_tokens\nPass reasoning_effort"]
    D -- No --> F["Standard payload"]
    E --> G["API Response"]
    F --> G
    G --> H["_from_openai_response()\n_from_gemini_response()"]
    H --> I["LlmResponse\n+ message.thinking_content"]
    I --> J{"thinking_content set?"}
    J -- Yes --> K["Emit EventKind.THINKING"]
    J -- No --> L["Skip"]
    K --> M["Emit EventKind.MESSAGE / TOOL_CALL"]
    L --> M
    M --> N["Session history\n(thinking_content stripped)"]
```

**Key invariant**: `thinking_content` is _ephemeral per-turn_ — it flows to the UI via `EventKind.THINKING` but is **never stored in session history** and **never re-sent to the model**.

---

## Phase 1 — `LlmConfig` Extension

**File**: `agentforge-framework/agentforge/models/config.py`

### Changes

```python
# BEFORE (existing fields shown)
class LlmConfig(BaseModel):
    model: str
    temperature: float = 0.0
    max_tokens: int = 4096
    extra: dict = {}

# AFTER
from typing import Literal, Optional

REASONING_MODEL_PREFIXES = (
    "o1", "o3", "o4",          # OpenAI reasoning family
    "deepseek-r1",              # DeepSeek-R1
    "gemini-2.0-flash-thinking", # Gemini thinking
    "gemini-2.5",               # Gemini 2.5 (has thinking)
)

def is_reasoning_model(model_name: str) -> bool:
    """Heuristic: returns True if the model natively supports reasoning tokens."""
    name = model_name.lower().split("/")[-1]  # strip provider prefix
    return any(name.startswith(prefix) for prefix in REASONING_MODEL_PREFIXES)

class LlmConfig(BaseModel):
    model: str
    temperature: float = 0.0
    max_tokens: int = 4096
    extra: dict = {}

    # --- NEW FIELDS (all optional, default None for backward compat) ---
    reasoning_effort: Optional[Literal["low", "medium", "high"]] = None
    """OpenAI o-series: controls how many reasoning tokens to use."""

    thinking_budget_tokens: Optional[int] = None
    """Anthropic extended thinking: max reasoning tokens allocated."""

    emit_thinking_events: bool = True
    """Whether to emit EventKind.THINKING events for this agent."""
```

**Backward compatibility**: All new fields default to `None`/`False`. Existing `LlmConfig(model="gpt-4o")` calls are unchanged.

---

## Phase 2 — `Message` Extension

**File**: `agentforge-framework/agentforge/models/base.py`

### Changes

```python
# BEFORE
class Message(BaseModel):
    role: str
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    name: str | None = None

# AFTER
class Message(BaseModel):
    role: str
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    name: str | None = None

    # --- NEW ---
    thinking_content: str | None = None
    """Captured reasoning/chain-of-thought tokens. NEVER re-sent to the model."""
```

> [!WARNING]
> `thinking_content` must be explicitly **excluded** from every dict/payload construction that sends messages to the LLM. See Phase 7.

---

## Phase 3 — `EventKind.THINKING`

**File**: `agentforge-framework/agentforge/events.py`

### Changes

```python
# BEFORE
class EventKind(str, Enum):
    MESSAGE = "message"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    ERROR = "error"
    # ...

# AFTER — add one line
class EventKind(str, Enum):
    MESSAGE = "message"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    ERROR = "error"
    THINKING = "thinking"      # <-- NEW: reasoning/chain-of-thought tokens
    # ...
```

**Event structure** (no new model needed, reuse `Event`):

```python
Event(
    kind=EventKind.THINKING,
    author=agent_name,
    data={"thinking_content": "<chain of thought text>"},
)
```

---

## Phase 4 — Custom Adapter Updates

**File**: `agentforge-framework/agentforge/models/custom_adapter.py`

### 4a — `_openai_payload()` and `_azure_payload()`

Both methods need to be model-aware:

```python
def _openai_payload(self, request: LlmRequest) -> dict:
    cfg = request.config
    is_reasoning = is_reasoning_model(cfg.model) or cfg.reasoning_effort is not None

    payload = {
        "model": cfg.model,
        "messages": self._openai_messages(request.messages),
    }

    if is_reasoning:
        # o1/o3/o4 rules:
        # - temperature must be 1 (or omitted) — never 0
        # - use max_completion_tokens, not max_tokens
        # - pass reasoning_effort if set
        payload["temperature"] = 1          # required for API compliance
        payload["max_completion_tokens"] = cfg.max_tokens
        if cfg.reasoning_effort:
            payload["reasoning_effort"] = cfg.reasoning_effort
    else:
        payload["temperature"] = cfg.temperature
        payload["max_tokens"] = cfg.max_tokens

    # Pass any extra kwargs
    payload.update(cfg.extra)
    return payload
```

Apply the same pattern to `_azure_payload()`.

### 4b — `_from_openai_response()`

```python
def _from_openai_response(self, response) -> LlmResponse:
    choice = response.choices[0]
    msg = choice.message

    # Extract standard content
    content = msg.content or ""

    # --- NEW: capture reasoning tokens (OpenAI o-series) ---
    thinking_content = getattr(msg, "reasoning_content", None)

    message = Message(
        role="assistant",
        content=content,
        tool_calls=self._parse_tool_calls(msg),
        thinking_content=thinking_content,   # may be None for non-reasoning models
    )
    return LlmResponse(message=message, raw=response)
```

### 4c — `_gemini_payload()`

```python
def _gemini_payload(self, request: LlmRequest) -> dict:
    cfg = request.config
    payload = { ... }  # existing payload construction

    # --- NEW: Gemini thinking config ---
    if cfg.thinking_budget_tokens is not None:
        payload.setdefault("generationConfig", {})
        payload["generationConfig"]["thinkingConfig"] = {
            "thinkingBudget": cfg.thinking_budget_tokens
        }

    return payload
```

### 4d — `_from_gemini_response()`

```python
def _from_gemini_response(self, response) -> LlmResponse:
    # Gemini thinking parts have {"thought": true} in the part metadata
    thinking_parts = []
    answer_parts = []

    for part in response.candidates[0].content.parts:
        if getattr(part, "thought", False):
            thinking_parts.append(part.text)
        else:
            answer_parts.append(part.text)

    thinking_content = "\n".join(thinking_parts) if thinking_parts else None
    content = "\n".join(answer_parts)

    message = Message(
        role="assistant",
        content=content,
        thinking_content=thinking_content,
    )
    return LlmResponse(message=message, raw=response)
```

---

## Phase 5 — LiteLLM Adapter Updates

**File**: `agentforge-framework/agentforge/models/litellm_adapter.py`

### Changes to `generate()`

```python
async def generate(self, request: LlmRequest) -> LlmResponse:
    cfg = request.config
    is_reasoning = is_reasoning_model(cfg.model) or cfg.reasoning_effort is not None

    kwargs = {
        "model": cfg.model,
        "messages": to_openai_messages(request.messages),
    }

    if is_reasoning:
        kwargs["temperature"] = 1
        kwargs["max_completion_tokens"] = cfg.max_tokens
        if cfg.reasoning_effort:
            kwargs["reasoning_effort"] = cfg.reasoning_effort
    else:
        kwargs["temperature"] = cfg.temperature
        kwargs["max_tokens"] = cfg.max_tokens

    kwargs.update(cfg.extra)

    response = await litellm.acompletion(**kwargs)
    return from_openai_response(response)
```

### Changes to `from_openai_response()`

```python
def from_openai_response(response) -> LlmResponse:
    msg = response.choices[0].message
    thinking_content = getattr(msg, "reasoning_content", None)

    # DeepSeek-R1: thinking in <think>...</think> tags within content
    if thinking_content is None and msg.content:
        import re
        m = re.match(r"<think>(.*?)</think>\s*(.*)", msg.content, re.DOTALL)
        if m:
            thinking_content = m.group(1).strip()
            msg.content = m.group(2).strip()

    message = Message(
        role="assistant",
        content=msg.content or "",
        tool_calls=parse_tool_calls(msg),
        thinking_content=thinking_content,
    )
    return LlmResponse(message=message, raw=response)
```

---

## Phase 6 — Agent Loop

**File**: `agentforge-framework/agentforge/agents/llm_agent.py`

### Changes to `run_async()`

After receiving `LlmResponse`, emit a `THINKING` event **before** the message/tool event:

```python
async def run_async(self, ctx: AgentContext) -> AsyncIterator[Event]:
    # ... existing loop setup ...

    response: LlmResponse = await self._llm.generate(request)

    # --- NEW: emit thinking event if reasoning content present ---
    if (
        response.message.thinking_content
        and self._config.emit_thinking_events
    ):
        yield Event(
            kind=EventKind.THINKING,
            author=self.name,
            data={"thinking_content": response.message.thinking_content},
        )

    # ... existing: emit MESSAGE or TOOL_CALL events ...
```

**Order**: `THINKING` → `TOOL_CALL` or `MESSAGE`. This preserves stream ordering so UIs can show "Agent is thinking…" before the response.

---

## Phase 7 — Session History Filtering

**File**: `agentforge-framework/agentforge/models/custom_adapter.py` (and `litellm_adapter.py`)

The `_openai_messages()` / `to_openai_messages()` helpers convert `Message` objects into API dicts. They must **exclude** `thinking_content`:

```python
def _openai_messages(self, messages: list[Message]) -> list[dict]:
    result = []
    for msg in messages:
        d = {
            "role": msg.role,
            "content": msg.content,
        }
        if msg.tool_calls:
            d["tool_calls"] = [tc.model_dump() for tc in msg.tool_calls]
        if msg.tool_call_id:
            d["tool_call_id"] = msg.tool_call_id
        if msg.name:
            d["name"] = msg.name
        # thinking_content intentionally NOT included
        result.append(d)
    return result
```

> [!NOTE]
> `thinking_content` is never added to `ctx.session.history()`. It lives only in the `LlmResponse` object within the current turn's scope.

---

## Phase 8 — SDLC Config Integration

**File**: `agentforge-framework/examples/sdlc_agent/configs/settings.py`

Support env vars for configuring reasoning effort per-agent:

```python
# New env vars (all optional):
# SDLC_MODEL_USER_STORIES=o3-mini
# SDLC_MODEL_USER_STORY_REASONING_EFFORT=high   (low|medium|high)
# SDLC_MODEL_THINKING_BUDGET=8000               (Anthropic/Gemini only)

def get_sdlc_agent_model(role: str = "default") -> LlmConfig:
    model = os.getenv(f"SDLC_MODEL_{role.upper()}", os.getenv("SDLC_MODEL", "gpt-4.1-mini"))
    reasoning_effort = os.getenv(f"SDLC_MODEL_{role.upper()}_REASONING_EFFORT")
    thinking_budget = os.getenv("SDLC_MODEL_THINKING_BUDGET")

    return LlmConfig(
        model=model,
        reasoning_effort=reasoning_effort,          # None if not set
        thinking_budget_tokens=int(thinking_budget) if thinking_budget else None,
    )
```

**Usage in `user_story_agent.py`**:

```python
llm_config = get_sdlc_agent_model("USER_STORIES")
# When SDLC_MODEL_USER_STORIES=o3-mini, automatically uses reasoning payload
```

---

## Phase 9 — Tests

### 9a — `test_reasoning_model_config.py`

**Path**: `agentforge-framework/examples/sdlc_agent/tests/test_reasoning_model_config.py`

| Test                                      | What it verifies                                                                 |
| ----------------------------------------- | -------------------------------------------------------------------------------- |
| `test_is_reasoning_model_o3mini`          | `is_reasoning_model("o3-mini")` → `True`                                         |
| `test_is_reasoning_model_gpt4o`           | `is_reasoning_model("gpt-4o")` → `False`                                         |
| `test_is_reasoning_model_deepseek`        | `is_reasoning_model("deepseek-r1")` → `True`                                     |
| `test_is_reasoning_model_gemini_thinking` | `is_reasoning_model("gemini-2.0-flash-thinking-exp")` → `True`                   |
| `test_llmconfig_reasoning_effort_default` | `LlmConfig(model="gpt-4o").reasoning_effort` is `None`                           |
| `test_llmconfig_reasoning_effort_set`     | `LlmConfig(model="o3-mini", reasoning_effort="high").reasoning_effort == "high"` |

### 9b — `test_openai_payload_reasoning.py`

**Path**: `agentforge-framework/examples/sdlc_agent/tests/test_openai_payload_reasoning.py`

| Test                                      | What it verifies                                      |
| ----------------------------------------- | ----------------------------------------------------- |
| `test_o3mini_uses_max_completion_tokens`  | Payload has `max_completion_tokens`, NOT `max_tokens` |
| `test_o3mini_temperature_is_1`            | Payload has `temperature=1`, not `0.0`                |
| `test_o3mini_reasoning_effort_in_payload` | Payload has `reasoning_effort="high"`                 |
| `test_gpt4o_uses_max_tokens`              | Standard model still uses `max_tokens`                |
| `test_gpt4o_temperature_unchanged`        | Standard model uses configured `temperature`          |

### 9c — `test_thinking_event_emission.py`

**Path**: `agentforge-framework/examples/sdlc_agent/tests/test_thinking_event_emission.py`

| Test                                                | What it verifies                                                                  |
| --------------------------------------------------- | --------------------------------------------------------------------------------- |
| `test_thinking_event_emitted_when_thinking_content` | Mock `LlmResponse` with `thinking_content` → `EventKind.THINKING` in event stream |
| `test_no_thinking_event_for_standard_model`         | Mock response with `thinking_content=None` → no `THINKING` event                  |
| `test_thinking_content_not_in_session_history`      | After turn, `ctx.session.history()` messages have no `thinking_content`           |
| `test_deepseek_think_tag_extraction`                | Content `<think>...reasoning...</think>\nAnswer` → extracted correctly            |

### 9d — `test_gemini_thinking_response.py`

**Path**: `agentforge-framework/examples/sdlc_agent/tests/test_gemini_thinking_response.py`

| Test                                  | What it verifies                                                              |
| ------------------------------------- | ----------------------------------------------------------------------------- |
| `test_gemini_thought_parts_extracted` | Mock Gemini response with `thought=True` parts → `thinking_content` populated |
| `test_gemini_answer_parts_separated`  | Non-thought parts → standard `content` field                                  |

---

## Design Decisions

| Decision                         | Choice                                     | Rationale                                                                                                        |
| -------------------------------- | ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------- |
| **Thinking in session history?** | ❌ Never stored                            | Thinking tokens are model-internal; re-sending them causes API errors on some providers and inflates token count |
| **Backward compat**              | ✅ All new fields `Optional`/`None`        | Existing `LlmConfig(model="gpt-4o")` unchanged                                                                   |
| **Model detection**              | Heuristic prefix-match + explicit override | Simple, no external call needed; explicit `reasoning_effort != None` always wins                                 |
| **Anthropic extended thinking**  | 🕐 Future phase                            | Needs `betas=["thinking-2024-11-01"]` header — handle via `extra` dict for now                                   |
| **UI surface**                   | `EventKind.THINKING` events                | Consumers filter by kind; SDLC UI can display collapsible "Thinking…" sections                                   |
| **DeepSeek-R1 `<think>` tags**   | Strip in `from_openai_response`            | Keeps `Message.content` clean; thinking isolated in `thinking_content`                                           |
| **`emit_thinking_events` flag**  | Per-`LlmConfig`, default `True`            | Allows silent agents (e.g., internal validators) to suppress noisy thinking events                               |

---

## Model Compatibility Matrix

| Model                         | Provider  | `temperature` | Token param             | Thinking capture                     | Config                   |
| ----------------------------- | --------- | ------------- | ----------------------- | ------------------------------------ | ------------------------ |
| `gpt-4o`, `gpt-4.1-mini`      | OpenAI    | `0.0–2.0`     | `max_tokens`            | ❌ N/A                               | Standard                 |
| `o1`, `o1-mini`               | OpenAI    | Must be `1`   | `max_completion_tokens` | Via `reasoning_content`              | `reasoning_effort`       |
| `o3-mini`, `o3`               | OpenAI    | Must be `1`   | `max_completion_tokens` | Via `reasoning_content`              | `reasoning_effort`       |
| `o4-mini`                     | OpenAI    | Must be `1`   | `max_completion_tokens` | Via `reasoning_content`              | `reasoning_effort`       |
| `deepseek-r1`                 | DeepSeek  | Standard      | `max_tokens`            | `<think>` tag or `reasoning_content` | Auto-detected            |
| `gemini-2.0-flash-thinking-*` | Google    | Standard      | `maxOutputTokens`       | `thought=True` parts                 | `thinking_budget_tokens` |
| `gemini-2.5-pro`              | Google    | Standard      | `maxOutputTokens`       | `thought=True` parts                 | `thinking_budget_tokens` |
| `claude-3-7-sonnet`           | Anthropic | Standard      | `max_tokens`            | Extended thinking betas              | 🕐 Future                |

---

## Rollout Order

```mermaid
flowchart LR
    P1["Phase 1\nLlmConfig\nconfig.py"] --> P2["Phase 2\nMessage\nbase.py"]
    P2 --> P3["Phase 3\nEventKind\nevents.py"]
    P3 --> P4["Phase 4\nCustom Adapter\ncustom_adapter.py"]
    P3 --> P5["Phase 5\nLiteLLM Adapter\nlitellm_adapter.py"]
    P4 --> P6["Phase 6\nAgent Loop\nllm_agent.py"]
    P5 --> P6
    P6 --> P7["Phase 7\nHistory Filter\n_openai_messages()"]
    P7 --> P8["Phase 8\nSDLC Config\nsettings.py"]
    P8 --> P9["Phase 9\nTests"]
```

> [!TIP]
> Phases 4 and 5 (adapter updates) can be done in parallel. Each phase has a minimal footprint — the total changeset across all phases is estimated at ~200 lines of new/modified code.

---

## Files to Modify (Summary)

| File                                      | Phase | Change Type                            |
| ----------------------------------------- | ----- | -------------------------------------- |
| `agentforge/models/config.py`             | 1     | Add fields + helper function           |
| `agentforge/models/base.py`               | 2     | Add `thinking_content` field           |
| `agentforge/events.py`                    | 3     | Add `THINKING` enum value              |
| `agentforge/models/custom_adapter.py`     | 4     | Payload + response parsing             |
| `agentforge/models/litellm_adapter.py`    | 5     | Payload + response parsing             |
| `agentforge/agents/llm_agent.py`          | 6     | Emit `THINKING` event                  |
| `agentforge/models/custom_adapter.py`     | 7     | Filter `thinking_content` from history |
| `examples/sdlc_agent/configs/settings.py` | 8     | Env var + `LlmConfig` wiring           |

**New files** (tests only):

- `examples/sdlc_agent/tests/test_reasoning_model_config.py`
- `examples/sdlc_agent/tests/test_openai_payload_reasoning.py`
- `examples/sdlc_agent/tests/test_thinking_event_emission.py`
- `examples/sdlc_agent/tests/test_gemini_thinking_response.py`
