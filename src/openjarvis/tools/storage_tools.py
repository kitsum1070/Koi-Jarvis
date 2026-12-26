"""Storage MCP tools — expose MemoryBackend operations as BaseTool instances.

These tools wrap the ``MemoryBackend`` ABC so that memory operations
(store, retrieve, search, index) are discoverable and callable via MCP.
"""

from __future__ import annotations

import os
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.storage._stubs import MemoryBackend


@ToolRegistry.register("memory_store")
class MemoryStoreTool(BaseTool):
    """MCP-exposed tool: store content into memory backend."""

    tool_id = "memory_store"

    def __init__(self, backend: MemoryBackend | None = None) -> None:
        self._backend = backend

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="memory_store",
            description="Store content in the memory backend for later retrieval.",
            parameters={
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "The text content to store.",
                    },
                    "source": {
                        "type": "string",
                        "description": "Optional source identifier for the content.",
                    },
                },
                "required": ["content"],
            },
            category="storage",
        )

    def execute(self, **params: Any) -> ToolResult:
        if self._backend is None:
            return ToolResult(
                tool_name="memory_store",
                content="No memory backend configured.",
                success=False,
            )
        content = params.get("content", "")
        if not content:
            return ToolResult(
                tool_name="memory_store",
                content="No content provided.",
                success=False,
            )
        try:
            doc_id = self._backend.store(
                content,
                source=params.get("source", ""),
            )
            return ToolResult(
                tool_name="memory_store",
                content=f"Stored as {doc_id}",
                success=True,
            )
        except Exception as exc:
            return ToolResult(
                tool_name="memory_store",
                content=f"Store error: {exc}",
                success=False,
            )


@ToolRegistry.register("memory_retrieve")
class MemoryRetrieveTool(BaseTool):
    """MCP-exposed tool: retrieve from memory backend."""

    tool_id = "memory_retrieve"

    def __init__(self, backend: MemoryBackend | None = None) -> None:
        self._backend = backend

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="memory_retrieve",
            description="Retrieve relevant content from the memory backend.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The search query.",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Number of results to return (default 5).",
                    },
                },
                "required": ["query"],
            },
            category="storage",
        )

    def execute(self, **params: Any) -> ToolResult:
        if self._backend is None:
            return ToolResult(
                tool_name="memory_retrieve",
                content="No memory backend configured.",
                success=False,
            )
        query = params.get("query", "")
        if not query:
            return ToolResult(
                tool_name="memory_retrieve",
                content="No query provided.",
                success=False,
            )
        try:
            top_k = int(params.get("top_k", 5))
            results = self._backend.retrieve(query, top_k=top_k)
            if not results:
                return ToolResult(
                    tool_name="memory_retrieve",
                    content="No results found.",
                    success=True,
                )
            formatted = "\n---\n".join(f"[{r.score:.2f}] {r.content}" for r in results)
            return ToolResult(
                tool_name="memory_retrieve",
                content=formatted,
                success=True,
            )
        except Exception as exc:
            return ToolResult(
                tool_name="memory_retrieve",
                content=f"Retrieve error: {exc}",
                success=False,
            )


@ToolRegistry.register("memory_search")
class MemorySearchTool(BaseTool):
    """MCP-exposed tool: search memory with agent-friendly formatting."""

    tool_id = "memory_search"

    def __init__(self, backend: MemoryBackend | None = None) -> None:
        self._backend = backend

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="memory_search",
            description=(
                "Search what the user asked you to remember, and the notes,"
                " slides and documents added to memory. Use it when they ask"
                " about something they told you, wrote down or were taught, also"
                " if a list or the calendar does not have it."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The search query.",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Number of results (default 5).",
                    },
                },
                "required": ["query"],
            },
            category="storage",
        )

    def execute(self, **params: Any) -> ToolResult:
        if self._backend is None:
            return ToolResult(
                tool_name="memory_search",
                content="No memory backend configured.",
                success=False,
            )
        query = params.get("query", "")
        if not query:
            return ToolResult(
                tool_name="memory_search",
                content="No query provided.",
                success=False,
            )
        try:
            top_k = int(params.get("top_k", 5))
            results = self._backend.retrieve(query, top_k=top_k)
            if not results:
                return ToolResult(
                    tool_name="memory_search",
                    content="No results found.",
                    success=True,
                )
            lines = []
            for i, r in enumerate(results, 1):
                source = f" (source: {r.source})" if r.source else ""
                lines.append(f"{i}. [{r.score:.2f}]{source} {r.content}")
            return ToolResult(
                tool_name="memory_search",
                content="\n".join(lines),
                success=True,
            )
        except Exception as exc:
            return ToolResult(
                tool_name="memory_search",
                content=f"Search error: {exc}",
                success=False,
            )


# A folder of photos and programs could leave out thousands.
_MAX_SKIPPED_SHOWN = 10


@ToolRegistry.register("memory_index")
class MemoryIndexTool(BaseTool):
    """MCP-exposed tool: index a file or directory into memory."""

    tool_id = "memory_index"

    def __init__(self, backend: MemoryBackend | None = None) -> None:
        self._backend = backend

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="memory_index",
            description=(
                "Add a file or a whole folder to memory, so that memory_search "
                "finds what is in it. Reads PDF, Word, PowerPoint and text files. "
                "Adding one again brings it up to date."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path of the file or folder.",
                    },
                    "chunk_size": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Words in each part (default 512).",
                    },
                    "chunk_overlap": {
                        "type": "integer",
                        "minimum": 0,
                        "description": "Words two parts share (default 64).",
                    },
                },
                "required": ["path"],
            },
            category="storage",
        )

    def execute(self, **params: Any) -> ToolResult:
        if self._backend is None:
            return ToolResult(
                tool_name="memory_index",
                content="No memory backend configured.",
                success=False,
            )
        path = params.get("path", "")
        if not path:
            return ToolResult(
                tool_name="memory_index",
                content="No path provided.",
                success=False,
            )
        if not os.path.exists(path):
            return ToolResult(
                tool_name="memory_index",
                content=f"Path does not exist: {path}",
                success=False,
            )
        from openjarvis.security.file_policy import is_sensitive_file

        if os.path.isfile(path) and is_sensitive_file(path):
            return ToolResult(
                tool_name="memory_index",
                content=f"Access denied: {path} is a sensitive file.",
                success=False,
            )
        try:
            from pathlib import Path

            from openjarvis.tools.storage.chunking import ChunkConfig
            from openjarvis.tools.storage.ingest import ingest_path, store_chunks

            chunk_size = params.get("chunk_size", 512)
            chunk_overlap = params.get("chunk_overlap", 64)
            chunk_cfg = ChunkConfig(
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
            skipped: list[str] = []
            # The full path, so that adding a file again finds the old copy.
            chunks = ingest_path(
                Path(path).expanduser().resolve(),
                config=chunk_cfg,
                on_skip=lambda file, why: skipped.append(f"{file.name}: {why}."),
            )
            files = len(store_chunks(self._backend, chunks))
            lines = [
                f"Added {files} file{'' if files == 1 else 's'} from {path} "
                f"({len(chunks)} part{'' if len(chunks) == 1 else 's'})."
            ]
            if skipped:
                lines.append(f"Left out {len(skipped)}:")
                lines += [f"- {line}" for line in skipped[:_MAX_SKIPPED_SHOWN]]
                if len(skipped) > _MAX_SKIPPED_SHOWN:
                    lines.append(f"- and {len(skipped) - _MAX_SKIPPED_SHOWN} more")
            return ToolResult(
                tool_name="memory_index",
                content="\n".join(lines),
                success=bool(files),
            )
        except Exception as exc:
            return ToolResult(
                tool_name="memory_index",
                content=f"Index error: {exc}",
                success=False,
            )


__all__ = [
    "MemoryIndexTool",
    "MemoryRetrieveTool",
    "MemorySearchTool",
    "MemoryStoreTool",
]
