"""JSON helpers shared by the persistent session stores."""

from typing import Any

from pydantic_core import PydanticSerializationError, to_json

from agentforge.errors import SessionError


def state_to_json(state: dict[str, Any]) -> str:
    """Session state must be JSON-serialisable to be stored. Fail loudly instead of corrupting it."""
    try:
        return to_json(state).decode("utf-8")
    except PydanticSerializationError as exc:
        bad = next((k for k, v in state.items() if not _serialisable(v)), "?")
        raise SessionError(
            f"session state key {bad!r} cannot be stored as JSON ({exc}); keep only plain data "
            "(str, numbers, bool, None, list, dict, datetime) in ctx.state"
        ) from None


def _serialisable(value: Any) -> bool:
    try:
        to_json(value)
        return True
    except PydanticSerializationError:
        return False
