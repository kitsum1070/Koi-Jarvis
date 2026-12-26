"""Manage persistent agent memory (MEMORY.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openjarvis.core.paths import get_config_dir
from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.memory.note_files import change_note_text, read_note_file
from openjarvis.tools._stubs import BaseTool, ToolSpec


@ToolRegistry.register("memory_manage")
class MemoryManageTool(BaseTool):
    """Manage persistent agent memory (MEMORY.md)."""

    def __init__(self, memory_path: Path | str | None = None) -> None:
        if memory_path is None:
            memory_path = get_config_dir() / "MEMORY.md"
        self._memory_path = Path(memory_path).expanduser()

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="memory_manage",
            description=(
                "Read, add, update, or remove entries in persistent agent memory."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["read", "add", "update", "remove"],
                        "description": "Action to perform on memory.",
                    },
                    "entry": {
                        "type": "string",
                        "description": (
                            "The memory entry content (for add/update/remove)."
                        ),
                    },
                    "new_entry": {
                        "type": "string",
                        "description": (
                            "Replacement content (for update action only)."
                        ),
                    },
                },
                "required": ["action"],
            },
            category="memory",
        )

    def execute(self, **params: Any) -> ToolResult:
        action = params.get("action", "read")
        entry = params.get("entry", "")
        new_entry = params.get("new_entry", "")
        if action == "read":
            return self._read()
        elif action == "add":
            return self._add(entry)
        elif action == "update":
            return self._update(entry, new_entry)
        elif action == "remove":
            return self._remove(entry)
        return ToolResult(
            tool_name=self.spec.name,
            success=False,
            content=f"Unknown action: {action}",
        )

    def _result(self, success: bool, content: str) -> ToolResult:
        return ToolResult(tool_name=self.spec.name, success=success, content=content)

    def _read(self) -> ToolResult:
        return self._result(True, read_note_file(self._memory_path) or "(empty)")

    def _add(self, entry: str) -> ToolResult:
        if not entry:
            return self._result(False, "Entry cannot be empty.")
        change_note_text(
            self._memory_path, lambda text: text.rstrip() + f"\n- {entry}\n"
        )
        return self._result(True, f"Added: {entry}")

    def _update(self, old: str, new: str) -> ToolResult:
        if not self._memory_path.exists():
            return self._result(False, "Memory file does not exist.")
        found = change_note_text(
            self._memory_path,
            lambda text: text.replace(old, new, 1) if old in text else None,
        )
        if not found:
            return self._result(False, f"Entry not found: {old}")
        return self._result(True, f"Updated: {old} -> {new}")

    def _remove(self, entry: str) -> ToolResult:
        if not entry.strip():  # it would match every line
            return self._result(False, "Entry cannot be empty.")
        if not self._memory_path.exists():
            return self._result(False, "Memory file does not exist.")

        def without_entry(text: str) -> str | None:
            lines = text.split("\n")
            kept = [line for line in lines if entry not in line]
            return None if len(kept) == len(lines) else "\n".join(kept)

        if not change_note_text(self._memory_path, without_entry):
            return self._result(False, f"Entry not found: {entry}")
        return self._result(True, f"Removed: {entry}")
