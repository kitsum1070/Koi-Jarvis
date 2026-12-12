"""Agent tools for quick lists: add, show, complete, reopen and rename entries.

These let any agent or channel handle requests such as "add oat milk to
shopping" or "what's on my shopping list" with the same rules as the
``/add``, ``/list``, ``/done`` and ``/reopen`` channel commands.
"""

from __future__ import annotations

from typing import Any, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.security.capabilities import Capability
from openjarvis.tools._stubs import BaseTool, ToolSpec

_NUMBER_PROPERTY = {
    "type": "integer",
    "description": "Entry number, shown as #number in list output.",
}


class _QuickListTool(BaseTool):
    """Shared plumbing: lazy service lookup and uniform error handling."""

    is_local = True
    _name = ""

    def __init__(self, service: Any = None) -> None:
        self._service = service

    def _get_service(self) -> Any:
        if self._service is None:
            from openjarvis.quick_lists.service import get_quick_lists

            self._service = get_quick_lists()
        return self._service

    def _result(self, success: bool, content: str, **metadata: Any) -> ToolResult:
        return ToolResult(
            tool_name=self._name,
            success=success,
            content=content,
            metadata=metadata,
        )

    def execute(self, **params: Any) -> ToolResult:
        from openjarvis.quick_lists.entries import ValidationError
        from openjarvis.quick_lists.service import ConfigError
        from openjarvis.quick_lists.store import EntryNotFound

        try:
            return self._run(self._get_service(), **params)
        except (ValidationError, EntryNotFound, ConfigError) as exc:
            return self._result(False, str(exc))
        except (TypeError, ValueError) as exc:
            return self._result(False, f"Invalid arguments: {exc}")

    def _run(self, service: Any, **params: Any) -> ToolResult:  # pragma: no cover
        raise NotImplementedError


def _number(params: dict) -> int:
    raw = params.get("number")
    if isinstance(raw, bool) or raw is None:
        raise ValueError("number is required")
    if isinstance(raw, str):
        from openjarvis.quick_lists.service import parse_number

        return parse_number(raw)
    return int(raw)


@ToolRegistry.register("quick_list_add")
class QuickListAddTool(_QuickListTool):
    """Add a task or a list item."""

    tool_id = "quick_list_add"
    _name = "quick_list_add"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._name,
            description=(
                "Add an entry to the user's quick lists. Give a list name "
                "(for example shopping, accommodation or inbox; any other name "
                "creates a new list) to add a list item, or leave it empty to "
                "add a task. Example: 'add oat milk to shopping' -> "
                "title='oat milk', list='shopping'."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "What to add, up to 300 characters.",
                    },
                    "list": {
                        "type": "string",
                        "description": "List name for a list item; empty for a task.",
                    },
                },
                "required": ["title"],
            },
            category="memory",
            required_capabilities=[Capability.MEMORY_WRITE.value],
        )

    def _run(self, service: Any, **params: Any) -> ToolResult:
        title = str(params.get("title") or "")
        list_name: Optional[str] = params.get("list") or params.get("list_name")
        entry = service.add(title, list_name=str(list_name) if list_name else None)
        return self._result(
            True, f"Added {service.describe(entry)}", entry=service.to_dict(entry)
        )


@ToolRegistry.register("quick_list_show")
class QuickListShowTool(_QuickListTool):
    """Show open entries, optionally for one list."""

    tool_id = "quick_list_show"
    _name = "quick_list_show"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._name,
            description=(
                "Show the user's quick lists. Without a list name it shows open "
                "tasks and every list with open items. Use list='tasks' for "
                "tasks only, list='done' for recently completed entries, or a "
                "list name such as 'shopping'. Each entry has a #number used to "
                "complete, reopen or rename it."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "list": {
                        "type": "string",
                        "description": "List name, 'tasks', 'done', or empty for all.",
                    },
                    "include_completed": {
                        "type": "boolean",
                        "description": "Also show completed entries of that list.",
                    },
                },
            },
            category="memory",
            required_capabilities=[Capability.MEMORY_READ.value],
        )

    def _run(self, service: Any, **params: Any) -> ToolResult:
        name = params.get("list") or params.get("list_name") or None
        include_completed = bool(params.get("include_completed", False))
        text = service.render_list(
            str(name) if name else None, include_completed=include_completed
        )
        return self._result(True, text, lists=service.known_lists())


@ToolRegistry.register("quick_list_complete")
class QuickListCompleteTool(_QuickListTool):
    """Mark an entry as done."""

    tool_id = "quick_list_complete"
    _name = "quick_list_complete"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._name,
            description=(
                "Mark a quick-list entry as done by its #number. Completing an "
                "entry that is already done changes nothing."
            ),
            parameters={
                "type": "object",
                "properties": {"number": _NUMBER_PROPERTY},
                "required": ["number"],
            },
            category="memory",
            required_capabilities=[Capability.MEMORY_WRITE.value],
        )

    def _run(self, service: Any, **params: Any) -> ToolResult:
        entry, changed = service.complete(_number(params))
        text = (
            f"Done: {service.describe(entry)}"
            if changed
            else f"{service.describe(entry)} was already done."
        )
        return self._result(True, text, entry=service.to_dict(entry))


@ToolRegistry.register("quick_list_reopen")
class QuickListReopenTool(_QuickListTool):
    """Reopen a completed entry."""

    tool_id = "quick_list_reopen"
    _name = "quick_list_reopen"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._name,
            description=(
                "Reopen a completed quick-list entry by its #number. Reopening an "
                "open entry changes nothing."
            ),
            parameters={
                "type": "object",
                "properties": {"number": _NUMBER_PROPERTY},
                "required": ["number"],
            },
            category="memory",
            required_capabilities=[Capability.MEMORY_WRITE.value],
        )

    def _run(self, service: Any, **params: Any) -> ToolResult:
        entry, changed = service.reopen(_number(params))
        text = (
            f"Reopened {service.describe(entry)}"
            if changed
            else f"{service.describe(entry)} is already open."
        )
        return self._result(True, text, entry=service.to_dict(entry))


@ToolRegistry.register("quick_list_rename")
class QuickListRenameTool(_QuickListTool):
    """Change the title of an entry."""

    tool_id = "quick_list_rename"
    _name = "quick_list_rename"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._name,
            description="Change the title of a quick-list entry by its #number.",
            parameters={
                "type": "object",
                "properties": {
                    "number": _NUMBER_PROPERTY,
                    "title": {
                        "type": "string",
                        "description": "New title, up to 300 characters.",
                    },
                },
                "required": ["number", "title"],
            },
            category="memory",
            required_capabilities=[Capability.MEMORY_WRITE.value],
        )

    def _run(self, service: Any, **params: Any) -> ToolResult:
        entry = service.rename(_number(params), str(params.get("title") or ""))
        return self._result(
            True, f"Renamed to {service.describe(entry)}", entry=service.to_dict(entry)
        )


QUICK_LIST_TOOL_CLASSES = (
    QuickListAddTool,
    QuickListShowTool,
    QuickListCompleteTool,
    QuickListReopenTool,
    QuickListRenameTool,
)


def build_quick_list_tools(service: Any = None) -> list:
    """Instantiate every quick-list tool, optionally bound to one service."""
    return [cls(service) for cls in QUICK_LIST_TOOL_CLASSES]


__all__ = [
    "QUICK_LIST_TOOL_CLASSES",
    "QuickListAddTool",
    "QuickListCompleteTool",
    "QuickListRenameTool",
    "QuickListReopenTool",
    "QuickListShowTool",
    "build_quick_list_tools",
]
