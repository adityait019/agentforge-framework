"""Model price table used to put a cost on LLM spans.

agentforge ships NO built-in prices: provider pricing changes, and a stale number on a trace
is worse than none. Register the prices you pay and LLM spans get ``gen_ai.usage.cost_usd``::

    from agentforge.tracing import register_model_price
    register_model_price("my-model", prompt_per_m=2.0, completion_per_m=8.0)   # USD per 1M tokens

Matching is by the longest registered prefix of the model id, case-insensitively, so
``"gpt-4o"`` also prices ``"gpt-4o-2024-08-06"`` unless a longer prefix is registered.
"""

from __future__ import annotations

import json
from pathlib import Path

# The rough, model-agnostic estimate the evals recorder has always used for reports. It is a
# placeholder for "some cost number", not a price list; real spans use registered prices only.
DEFAULT_ESTIMATE_PER_M: tuple[float, float] = (2.5, 10.0)

_prices: dict[str, tuple[float, float]] = {}


def register_model_price(model_prefix: str, *, prompt_per_m: float, completion_per_m: float) -> None:
    """Set USD per 1M prompt / completion tokens for models starting with ``model_prefix``."""
    if prompt_per_m < 0 or completion_per_m < 0:
        raise ValueError("prices must be >= 0")
    _prices[model_prefix.lower()] = (float(prompt_per_m), float(completion_per_m))


def load_model_prices(path: str | Path) -> int:
    """Register prices from JSON ``{"prefix": [prompt_per_m, completion_per_m], ...}``."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for prefix, pair in data.items():
        prompt_per_m, completion_per_m = pair
        register_model_price(prefix, prompt_per_m=prompt_per_m, completion_per_m=completion_per_m)
    return len(data)


def clear_model_prices() -> None:
    _prices.clear()


def model_price(model: str | None) -> tuple[float, float] | None:
    """(prompt_per_m, completion_per_m) for ``model``, or None if no prefix matches."""
    if not model:
        return None
    name = model.lower()
    best = max((p for p in _prices if name.startswith(p)), key=len, default=None)
    return _prices[best] if best is not None else None


def estimate_cost_usd(model: str | None, prompt_tokens: int, completion_tokens: int) -> float | None:
    """Cost of one call in USD, or None when the model has no registered price."""
    price = model_price(model)
    if price is None:
        return None
    return (prompt_tokens * price[0] + completion_tokens * price[1]) / 1_000_000
