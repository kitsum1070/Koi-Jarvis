"""What an agent can do by itself, without anyone agreeing first.

Nobody can answer a confirmation in a chat with an agent or in a messaging
app, so there the agent's tool calls are all approved.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openjarvis.agents.tool_resolver import configured_tool_names
from openjarvis.core.registry import AgentRegistry, ToolRegistry
from openjarvis.core.tool_selection import FILE_ONLY


def runs_code(agent_type: str) -> bool:
    """Whether agents of this type run code themselves, whatever their tools."""
    import openjarvis.agents  # noqa: F401  (registers the agent types)

    if not AgentRegistry.contains(agent_type):
        return False
    needed = getattr(AgentRegistry.get(agent_type), "required_capabilities", ())
    return "code:execute" in needed


def _asks_first(name: str) -> bool:
    try:
        return bool(ToolRegistry.get(name)().spec.requires_confirmation)
    except Exception:  # noqa: BLE001 - not installed, or needs a set-up first
        return False


def unasked_tools(config: Mapping[str, Any]) -> dict[str, str]:
    """The agent's tools that change something or cost money, with the reason."""
    import openjarvis.tools  # noqa: F401  (registers the tools)

    found: dict[str, str] = {}
    for name in sorted(configured_tool_names(config.get("tools"))):
        if name in FILE_ONLY:
            found[name] = FILE_ONLY[name][1]
        elif _asks_first(name):
            found[name] = "Asks before it acts elsewhere"
    return found


__all__ = ["runs_code", "unasked_tools"]
