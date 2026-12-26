"""When a managed agent has used up its budget."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _limit(value: Any) -> float:
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return value if number else 0


def over_budget(agent: Mapping[str, Any]) -> bool:
    """Whether the agent's lifetime cost or tokens passed its limits.

    A limit of 0, or none, means there is no limit. ``max_tokens`` is not one
    of them: it is the length of a single reply, as it is for every engine.
    """
    config = agent.get("config") or {}
    max_cost = _limit(config.get("max_cost"))
    max_tokens = _limit(config.get("max_total_tokens"))
    return (max_cost > 0 and (agent.get("total_cost") or 0) > max_cost) or (
        max_tokens > 0 and (agent.get("total_tokens") or 0) > max_tokens
    )


def budget_message(agent: Mapping[str, Any]) -> str:
    """What to tell someone who asks an agent over its budget for something."""
    max_cost = _limit((agent.get("config") or {}).get("max_cost"))
    spent = agent.get("total_cost") or 0
    if max_cost > 0 and spent > max_cost:
        used = f"its budget of ${max_cost:.2f}"
    else:
        used = "its token limit"
    return (
        f"{agent.get('name') or 'This agent'} has used up {used}. "
        "Raise the limit in the agent's settings to carry on."
    )


__all__ = ["budget_message", "over_budget"]
