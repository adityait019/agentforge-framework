"""Opt-in capture of prompt / response / tool-result *content* on spans.

By default spans carry only metadata (model, token counts, tool name, arguments). Content is
what a developer needs to debug an agent, but it is also where PII lives, so it is OFF unless
asked for::

    from agentforge.tracing import configure_content_capture
    configure_content_capture(enabled=True)          # or: AGENTFORGE_TRACE_CONTENT=1

Secrets stored under sensitive-looking *keys* (``api_key``, ``password`` ...) are still redacted
by ``Span.set_attribute``. Free text is not scanned, so leave capture off in production.
"""
from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

ENV_ENABLE = "AGENTFORGE_TRACE_CONTENT"
ENV_MAX_CHARS = "AGENTFORGE_TRACE_CONTENT_MAX_CHARS"
DEFAULT_MAX_CHARS = 8_000  # per message / tool result
TOTAL_BUDGET_FACTOR = 8  # a whole prompt may use up to this many times the per-message limit

_enabled: bool | None = None
_max_chars: int | None = None


def configure_content_capture(*, enabled: bool | None = None, max_chars: int | None = None) -> None:
    """Turn content capture on or off, and/or set the per-message character limit.

    Passing ``None`` leaves a setting alone; call ``reset_content_capture()`` to go back to
    the environment defaults.
    """
    global _enabled, _max_chars
    if enabled is not None:
        _enabled = enabled
    if max_chars is not None:
        if max_chars < 1:
            raise ValueError("max_chars must be >= 1")
        _max_chars = max_chars


def reset_content_capture() -> None:
    """Forget explicit settings; fall back to ``AGENTFORGE_TRACE_CONTENT`` and defaults."""
    global _enabled, _max_chars
    _enabled = None
    _max_chars = None


def content_capture_enabled() -> bool:
    if _enabled is not None:
        return _enabled
    return os.environ.get(ENV_ENABLE, "").strip().lower() in {"1", "true", "yes", "on"}


def content_max_chars() -> int:
    if _max_chars is not None:
        return _max_chars
    raw = os.environ.get(ENV_MAX_CHARS, "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_MAX_CHARS


def clip(text: str | None, limit: int | None = None) -> str | None:
    """Cut ``text`` to ``limit`` chars, saying how much was dropped."""
    if text is None:
        return None
    limit = limit or content_max_chars()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}…[+{len(text) - limit} chars]"


def _message_dict(message: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"role": message.role}
    if message.content is not None:
        out["content"] = clip(message.content)
    if message.tool_calls:
        out["tool_calls"] = [
            {"id": c.id, "name": c.name, "arguments": dict(c.arguments)} for c in message.tool_calls
        ]
    if message.tool_call_id:
        out["tool_call_id"] = message.tool_call_id
    if message.name:
        out["name"] = message.name
    return out


def _size(d: dict[str, Any]) -> int:
    return len(d.get("content") or "") + sum(
        len(str(c["arguments"])) for c in d.get("tool_calls", [])
    )


def capture_messages(messages: Sequence[Any]) -> list[dict[str, Any]]:
    """Plain-dict copy of an LLM request's messages, clipped to a total budget.

    When the prompt is longer than the budget the first message (normally the system prompt)
    and the most recent messages are kept, and an ``omitted`` marker replaces the middle.
    """
    dicts = [_message_dict(m) for m in messages]
    budget = content_max_chars() * TOTAL_BUDGET_FACTOR
    if sum(_size(d) for d in dicts) <= budget or len(dicts) <= 2:
        return dicts

    head, rest = dicts[0], dicts[1:]
    used = _size(head)
    tail: list[dict[str, Any]] = []
    for d in reversed(rest):
        if used + _size(d) > budget and tail:
            break
        tail.append(d)
        used += _size(d)
    tail.reverse()
    omitted = len(rest) - len(tail)
    marker = {
        "role": "system",
        "content": f"[{omitted} earlier message(s) omitted from trace]",
        "omitted": omitted,
    }
    return [head, marker, *tail] if omitted else [head, *tail]
