"""Agent card export/import: the JSON document other systems read to discover an agent."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from agentforge.spec.schema import AgentSpec


def build_card(spec: AgentSpec, *, minimal: bool = False) -> dict[str, Any]:
    """JSON-ready dict. Unset optional fields are omitted; enums become their string values."""
    model = spec.to_minimal_card() if minimal else spec
    return model.model_dump(mode="json", exclude_none=True)


def write_card(spec: AgentSpec, path: str | Path, *, minimal: bool = False) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(build_card(spec, minimal=minimal), indent=2, ensure_ascii=False)
    out.write_text(text + "\n", encoding="utf-8")
    return out


def load_spec(source: str | Path | Mapping[str, Any]) -> AgentSpec:
    """Load and validate an AgentSpec from a JSON file path or a dict."""
    if isinstance(source, Mapping):
        return AgentSpec.model_validate(source)
    return AgentSpec.model_validate_json(Path(source).read_text(encoding="utf-8"))


def spec_json_schema() -> dict[str, Any]:
    """JSON Schema of AgentSpec, for publishing or editor validation."""
    return AgentSpec.model_json_schema()
