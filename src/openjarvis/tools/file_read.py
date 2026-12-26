"""File read tool — read file contents with path validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._paths import resolve_allowed_dirs
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.storage import readers

# Maximum file size to read (1 MB)
_MAX_SIZE_BYTES = 1_048_576
# Documents hold pictures too, so the file says little about the text in it.
_MAX_DOCUMENT_BYTES = 50 * _MAX_SIZE_BYTES
# About 20 full pages, more than a local model has room for at once.
_ENOUGH_CHARS = 50_000


@ToolRegistry.register("file_read")
class FileReadTool(BaseTool):
    """Read file contents with optional directory restrictions."""

    tool_id = "file_read"

    def __init__(
        self,
        allowed_dirs: Optional[List[str]] = None,
    ) -> None:
        self._allowed_dirs = [
            Path(d).expanduser().resolve() for d in resolve_allowed_dirs(allowed_dirs)
        ]

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="file_read",
            description=(
                "Read the contents of a file. Returns the text content, also of "
                "a PDF, Word or PowerPoint file."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path to the file to read.",
                    },
                    "max_lines": {
                        "type": "integer",
                        "description": ("Max lines to return (default: all)."),
                    },
                    "pages": {
                        "type": "string",
                        "description": (
                            "Only for a PDF: the pages to read, such as '3' or "
                            "'1-5'. Leave it out to read the whole file."
                        ),
                    },
                },
                "required": ["path"],
            },
            category="filesystem",
        )

    def _is_path_allowed(self, path: Path) -> bool:
        """Check if path is within allowed directories."""
        if not self._allowed_dirs:
            return True
        resolved = path.resolve()
        return any(
            resolved == d or resolved.is_relative_to(d) for d in self._allowed_dirs
        )

    def execute(self, **params: Any) -> ToolResult:
        file_path = params.get("path", "")
        if not file_path:
            return ToolResult(
                tool_name="file_read",
                content="No path provided.",
                success=False,
            )
        path = Path(file_path)
        if not path.is_absolute() and self._allowed_dirs:
            # A relative name means "inside the sandbox", not the process cwd.
            path = self._allowed_dirs[0] / path
        # Block sensitive files (secrets, credentials, keys)
        from openjarvis.security.file_policy import is_sensitive_file

        if is_sensitive_file(path):
            return ToolResult(
                tool_name="file_read",
                content=f"Access denied: {file_path} is a sensitive file.",
                success=False,
            )
        if not path.exists():
            return ToolResult(
                tool_name="file_read",
                content=f"File not found: {file_path}",
                success=False,
            )
        if not path.is_file():
            return ToolResult(
                tool_name="file_read",
                content=f"Not a file: {file_path}",
                success=False,
            )
        if not self._is_path_allowed(path):
            return ToolResult(
                tool_name="file_read",
                content=f"Access denied: {file_path} is outside allowed directories.",
                success=False,
            )
        # Check size
        try:
            size = path.stat().st_size
        except OSError as exc:
            return ToolResult(
                tool_name="file_read",
                content=f"Cannot stat file: {exc}",
                success=False,
            )
        is_document = path.suffix.lower() in readers.DOCUMENT_SUFFIXES
        largest = _MAX_DOCUMENT_BYTES if is_document else _MAX_SIZE_BYTES
        if size > largest:
            return ToolResult(
                tool_name="file_read",
                content=f"File too large: {size} bytes (max {largest}).",
                success=False,
            )
        if is_document:
            pages = str(params.get("pages") or "").strip()
            try:
                if path.suffix.lower() == ".pdf":
                    text = readers.read_pages(path, pages, _ENOUGH_CHARS)
                else:
                    text = readers.read_file(path)
            except (ImportError, OSError, readers.UnreadableDocument) as exc:
                return ToolResult(
                    tool_name="file_read",
                    content=f"Could not read {path.name}. {exc}.",
                    success=False,
                )
            return self._result(path, text or readers.NO_TEXT, size, params)
        try:
            from openjarvis._rust_bridge import get_rust_module

            _rust = get_rust_module()
            text = _rust.FileReadTool().execute(str(path))
        except ImportError:
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                text = path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return ToolResult(
                tool_name="file_read",
                content=f"Read error: {exc}",
                success=False,
            )
        return self._result(path, text, size, params)

    @staticmethod
    def _result(path: Path, text: str, size: int, params: dict[str, Any]) -> ToolResult:
        max_lines = params.get("max_lines")
        if max_lines is not None and max_lines > 0:
            lines = text.splitlines(keepends=True)
            text = "".join(lines[:max_lines])
        return ToolResult(
            tool_name="file_read",
            content=text,
            success=True,
            metadata={"path": str(path.resolve()), "size_bytes": size},
        )


__all__ = ["FileReadTool"]
