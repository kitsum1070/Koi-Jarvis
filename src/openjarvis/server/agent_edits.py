"""Checks on a change to a saved agent, made before it is stored."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

from openjarvis.agents.risks import runs_code
from openjarvis.agents.tool_resolver import configured_tool_names, switch_tools


class EditRefused(ValueError):
    """A change that must not be saved; the message is for the user."""


def merge_changes(
    config: Mapping[str, Any],
    changes: Mapping[str, Any] | None = None,
    tools_on: Iterable[str] = (),
    tools_off: Iterable[str] = (),
) -> dict[str, Any]:
    """*config* with only the changed settings replaced; ``None`` removes one.

    The page that sends the changes may have been opened before other settings
    were saved elsewhere, so it never sends those back.
    """
    merged = {**config, **(changes or {})}
    for key, value in (changes or {}).items():
        if value is None:
            del merged[key]
    on, off = list(tools_on), list(tools_off)
    if on or off:
        merged["tools"] = switch_tools(merged.get("tools"), on, off)
    return merged


def check_budget(config: Mapping[str, Any]) -> None:
    limit = config.get("max_cost")
    if limit is None:
        return
    number = isinstance(limit, (int, float)) and not isinstance(limit, bool)
    if not number or not math.isfinite(limit) or limit < 0:
        raise EditRefused("The budget must be 0 or more.")


def check_type(agent_type: str) -> None:
    """Refuse a type that would run code in a chat without asking."""
    if runs_code(agent_type):
        raise EditRefused(
            f"An agent of the type {agent_type} runs code without asking first, "
            "so it cannot be set up here. Use 'jarvis agents create' in a terminal."
        )


def tools_needing_review(
    before: Mapping[str, Any], after: Mapping[str, Any]
) -> list[str]:
    """Tools the change would switch on that Settings would not switch either.

    A chat with an agent approves the agent's tool calls, so a tool that asks
    first elsewhere would act there without asking.
    """
    added = configured_tool_names(after.get("tools")) - configured_tool_names(
        before.get("tools")
    )
    refused: list[str] = []
    if added:
        from openjarvis.server.tool_selection_routes import switchable_tools

        refused = sorted(added - set(switchable_tools()))
    if before.get("mcp_tools", True) is False and (
        after.get("mcp_tools", True) is not False
    ):
        refused.append("MCP tools")
    return refused


# What an agent of this type is given whatever its config says; all only read.
_GRANTED = {
    "deep_research": ("knowledge_search", "knowledge_sql", "scan_chunks", "think")
}


def new_agent_tools_refused(agent_type: str, config: Mapping[str, Any]) -> list[str]:
    """Tools a new agent may not be given from the dashboard."""
    nothing_yet = {"tools": list(_GRANTED.get(agent_type, ())), "mcp_tools": False}
    return tools_needing_review(nothing_yet, config)


__all__ = [
    "EditRefused",
    "check_budget",
    "check_type",
    "merge_changes",
    "new_agent_tools_refused",
    "tools_needing_review",
]
