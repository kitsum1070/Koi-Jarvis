"""Document ingestion — file reading, type detection, directory walking."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from openjarvis.tools.storage import readers
from openjarvis.tools.storage.chunking import Chunk, ChunkConfig, chunk_text
from openjarvis.tools.storage.versions import (
    is_new_version,
    names_folder,
    names_same_file,
    same_text,
)

logger = logging.getLogger(__name__)

# Directories to skip when walking a tree
_SKIP_DIRS = frozenset(
    {
        "__pycache__",
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        ".tox",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "__pypackages__",
        ".eggs",
        "*.egg-info",
    }
)

# Extension -> file-type mapping
_CODE_EXTS = frozenset(
    {
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".rs",
        ".go",
        ".java",
        ".c",
        ".cpp",
        ".h",
        ".hpp",
        ".rb",
        ".sh",
        ".bash",
        ".zsh",
        ".lua",
        ".swift",
        ".kt",
        ".scala",
        ".cs",
        ".r",
        ".sql",
        ".yaml",
        ".yml",
        ".toml",
        ".json",
        ".xml",
        ".html",
        ".css",
    }
)


# Empty text files are common and worth no mention. An empty one of these means
# that its words could not be found.
_OFFICE_TYPES = {"pdf", "word", "slides"}


@dataclass(slots=True)
class DocumentMeta:
    """Metadata about an ingested document."""

    path: str
    file_type: str
    size_bytes: int
    line_count: int


def detect_file_type(path: Path) -> str:
    """Map a file extension to one of: text, markdown, pdf, word, slides, code."""
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown", ".mdx"}:
        return "markdown"
    if suffix == ".pdf":
        return "pdf"
    if suffix == ".docx":
        return "word"
    if suffix == ".pptx":
        return "slides"
    if suffix in _CODE_EXTS:
        return "code"
    return "text"


def read_document(path: Path) -> Tuple[str, DocumentMeta]:
    """Read a file and return ``(text, metadata)``.

    Raises
    ------
    ImportError
        If the file is a PDF and ``pdfplumber`` is not installed.
    FileNotFoundError
        If *path* does not exist.
    ValueError
        If the file is damaged, or of a kind that cannot be read.
    """
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    ftype = detect_file_type(path)
    try:
        text = readers.read_file(path)
    except readers.UnreadableDocument as exc:
        raise ValueError(f"Could not read {path}: {exc}") from exc

    line_count = text.count("\n") + 1 if text else 0
    meta = DocumentMeta(
        path=str(path),
        file_type=ftype,
        size_bytes=path.stat().st_size,
        line_count=line_count,
    )
    return text, meta


def _should_skip_dir(name: str) -> bool:
    """Return True if directory *name* should be skipped."""
    if name.startswith("."):
        return True
    if name in _SKIP_DIRS:
        return True
    if name.endswith(".egg-info"):
        return True
    return False


def _skip_reason(exc: Exception) -> str:
    if isinstance(exc, ImportError):
        return readers.NO_PDF_READER
    if isinstance(exc.__cause__, readers.UnreadableDocument):
        return str(exc.__cause__)
    if isinstance(exc, PermissionError):
        return "No permission to open it"
    if isinstance(exc, OSError):
        return exc.strerror or "It could not be opened"
    return readers.DAMAGED


def ingest_path(
    path: Path,
    *,
    config: Optional[ChunkConfig] = None,
    on_skip: Optional[Callable[[Path, str], None]] = None,
) -> List[Chunk]:
    """Ingest a file or directory into chunks.

    If *path* is a file, reads and chunks it.
    If *path* is a directory, recursively walks it (skipping hidden and
    common non-content directories) and chunks each file. A file in it that
    cannot be read is left out, and *on_skip* gets its path and the reason.
    """
    if not path.exists():
        raise FileNotFoundError(f"Path not found: {path}")

    if path.is_file():
        text, _meta = read_document(path)
        return chunk_text(text, source=str(path), config=config)

    # Directory: recursive walk
    all_chunks: List[Chunk] = []
    for child in sorted(path.rglob("*")):
        # Skip directories themselves — rglob yields files too
        if child.is_dir():
            continue

        # Check if any parent directory should be skipped
        rel = child.relative_to(path)
        skip = False
        for part in rel.parts[:-1]:
            if _should_skip_dir(part):
                skip = True
                break
        if skip:
            continue

        # Skip hidden files, and the marker Office leaves next to an open file
        if child.name.startswith((".", "~$")):
            continue

        # Skip sensitive files (secrets, credentials, keys)
        from openjarvis.security.file_policy import is_sensitive_file

        if is_sensitive_file(child):
            continue

        # Skip binary-looking files
        if child.suffix.lower() in {
            ".png",
            ".jpg",
            ".jpeg",
            ".gif",
            ".bmp",
            ".ico",
            ".mp3",
            ".mp4",
            ".wav",
            ".avi",
            ".mov",
            ".zip",
            ".tar",
            ".gz",
            ".bz2",
            ".7z",
            ".exe",
            ".dll",
            ".so",
            ".dylib",
            ".o",
            ".pyc",
            ".pyo",
            ".class",
            ".wasm",
        }:
            continue

        try:
            text, _meta = read_document(child)
            chunks = chunk_text(text, source=str(child), config=config)
            all_chunks.extend(chunks)
            reason = ""
            if not text.strip() and detect_file_type(child) in _OFFICE_TYPES:
                reason = readers.NO_TEXT
        except (ImportError, OSError, ValueError) as exc:
            logger.warning("Skipped %s: %s", child, exc)
            reason = _skip_reason(exc)
        if reason and on_skip is not None:
            on_skip(child, reason)

    return all_chunks


def _older_copy(known: List[str], source: str) -> Optional[str]:
    """The source that names the file *source* by a relative path, if one does.

    Files added from a terminal used to be stored under the path as it was typed.
    """
    fits = [old for old in known if names_same_file(old, source)]
    return fits[0] if len(fits) == 1 else None


def store_chunks(
    backend: Any,
    chunks: List[Chunk],
    *,
    track: Callable[[Iterable[Any]], Iterable[Any]] = iter,
    on_replaced: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, List[str]]:
    """Store *chunks* and return the ids they got, by the file they came from.

    A file that was added before is replaced, so adding a folder again brings it
    up to date instead of storing everything twice. *track* goes around the files
    while they are stored, to show progress. *on_replaced* hears of each copy
    stored under a short path that went, and the full path that took its place.
    """
    by_source: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    for chunk in chunks:
        details = {**chunk.metadata, "offset": chunk.offset, "index": chunk.index}
        by_source.setdefault(chunk.source, []).append((chunk.content, details))
    replace = getattr(backend, "replace_source", None)
    sources = getattr(backend, "sources", None)
    known = sources() if callable(sources) else []
    stored: Dict[str, List[str]] = {}
    for source, documents in track(by_source.items()):
        if not callable(replace):
            stored[source] = [
                backend.store(content, source=source, metadata=details)
                for content, details in documents
            ]
            continue
        stored[source] = replace(source, documents)
        old = _older_copy(known, source)
        if old is None:
            continue
        # Another folder can hold a file with the same name. A bare file name
        # says nothing about the folder, so then the text has to be the same.
        same = is_new_version if names_folder(old) else same_text
        if same(backend.source_texts(old), [content for content, _ in documents]):
            replace(old, [])
            known.remove(old)
            logger.info("Replaced the copy stored as %s by %s", old, source)
            if on_replaced is not None:
                on_replaced(old, source)
    return stored


__all__ = [
    "DocumentMeta",
    "detect_file_type",
    "ingest_path",
    "read_document",
    "store_chunks",
]
