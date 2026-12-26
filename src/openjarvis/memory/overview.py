"""Everything Jarvis remembers about the user, in one list.

Memories live in four places, and each reaches a reply in its own way:

* ``learned``: facts picked up from chats (``memory_facts.jsonl``). The store is
  read again for every reply.
* ``saved``: text saved with the ``memory_store`` tool or typed on the Data
  Sources page (``memory.db``). It is found through a full-text index, which
  the backend updates together with the text.
* ``notes`` and ``profile``: entries in ``MEMORY.md`` and ``USER.md``. They are
  part of the system prompt, which a running agent keeps until
  :func:`openjarvis.prompt.builder.refresh_prompt_files` is called.

``memory.db`` also holds passages of indexed files. Those are counted by file
and are not listed as memories.

A memory is identified by its text, never by its position, which may change
between reading the list and deleting from it. Exact copies in one place count
as one memory, because leaving a copy behind would leave the memory in use.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from openjarvis.memory.note_files import change_note_file, decode_note
from openjarvis.memory.store import FactStore, fact_key

LEARNED = "learned"
SAVED = "saved"
NOTES = "notes"
PROFILE = "profile"

_BULLET = re.compile(r"\s*(?:[-*+]|\d{1,3}[.)])\s+")
_HEADING_OR_RULE = re.compile(r"#{1,6}(?:\s|$)|([-*_])(?:\s*\1){2,}\s*$")
_DOCUMENT_ENDINGS = frozenset(
    {".csv", ".log", ".markdown", ".md", ".mdx", ".pdf", ".rst", ".tex", ".txt"}
)
# Julian day of 1 January 1970: the backend stamps rows with julianday('now').
_UNIX_EPOCH_JULIAN_DAY = 2440587.5
_LATEST_JULIAN_DAY = 10_000_000


@dataclass(frozen=True, slots=True)
class Memory:
    """One thing Jarvis remembers."""

    id: str
    place: str
    text: str
    created_at: float | None = None
    # Stored, but kept out of replies because its text looked like an attack.
    held_back: bool = False


@dataclass(frozen=True, slots=True)
class IndexedFile:
    """A file whose text is in the search index."""

    name: str
    passages: int


def _text_id(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


# -- learned from chats -------------------------------------------------------


def learned_memories(store: FactStore) -> list[Memory]:
    """Facts picked up from chats, newest first."""
    found: dict[str, Memory] = {}
    for fact in store.list():
        key = fact_key(fact.text)
        if key in found and not (found[key].held_back and fact.trusted_for_recall):
            continue  # the same words again
        found[key] = Memory(
            id=key,
            place=LEARNED,
            text=fact.text,
            created_at=fact.created_at or None,
            held_back=not fact.trusted_for_recall,
        )
    return list(found.values())[::-1]


# -- saved text and indexed files ---------------------------------------------


def _file_name(source: str | None, metadata: str | None) -> str | None:
    """The file a row was read from, or None for text saved on its own.

    The model can put any words in *source*, so only what the indexers write
    counts: a position in the file, a full path or the name of a document.
    """
    try:
        details = json.loads(metadata or "{}")
    except ValueError:
        details = {}
    if not isinstance(details, dict):
        details = {}
    name = str(details.get("source") or source or "")
    if "offset" in details or "index" in details:
        return name or "Unknown file"
    windows_path = PureWindowsPath(name)
    is_file = (
        PurePosixPath(name).is_absolute()
        or windows_path.is_absolute()
        or windows_path.suffix.lower() in _DOCUMENT_ENDINGS
    )
    return name if is_file else None


def _open_read_only(db_path: Path) -> sqlite3.Connection:
    # Looking at the list must not create or change the database.
    conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.create_function("file_name", 2, _file_name, deterministic=True)
    return conn


def _unix_time(stamp: Any) -> float | None:
    if not isinstance(stamp, (int, float)) or stamp <= 0:
        return None
    if stamp < _LATEST_JULIAN_DAY:
        return (stamp - _UNIX_EPOCH_JULIAN_DAY) * 86400
    return float(stamp)


def _has_documents(conn: sqlite3.Connection) -> bool:
    query = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'documents'"
    return conn.execute(query).fetchone() is not None


def saved_memories(db_path: Path) -> tuple[list[Memory], list[IndexedFile]]:
    """Text saved on its own, newest first, and the files in the same index."""
    if not db_path.exists():
        return [], []
    with closing(_open_read_only(db_path)) as conn:
        if not _has_documents(conn):
            return [], []
        memories = [
            Memory(
                id=_text_id(content),
                place=SAVED,
                text=content,
                created_at=_unix_time(created_at),
            )
            for content, created_at in conn.execute(
                "SELECT content, MAX(created_at) FROM documents"
                " WHERE file_name(source, metadata) IS NULL"
                " GROUP BY content ORDER BY MAX(created_at) DESC, MAX(rowid) DESC"
            )
        ]
        files = [
            IndexedFile(name, passages)
            for name, passages in conn.execute(
                "SELECT file_name(source, metadata) AS name, COUNT(*) FROM documents"
                " WHERE name IS NOT NULL GROUP BY name ORDER BY name"
            )
        ]
    return memories, files


def delete_saved(db_path: Path, backend: Any, memory_id: str) -> bool:
    """Delete saved text through *backend*, which also clears its index entry."""
    if not db_path.exists():
        return False
    with closing(_open_read_only(db_path)) as conn:
        if not _has_documents(conn):
            return False
        rows = [
            row_id
            for row_id, content in conn.execute(
                "SELECT id, content FROM documents"
                " WHERE file_name(source, metadata) IS NULL"
            )
            if _text_id(content) == memory_id
        ]
    deleted = [backend.delete(row_id) for row_id in rows]
    return any(deleted)


# -- MEMORY.md and USER.md ----------------------------------------------------


def _note_entries(lines: list[bytes]) -> Iterator[tuple[int, int, str]]:
    """Yield the first line, the line after the last, and the text of each entry.

    An entry is a list item with everything indented under it, or a paragraph.
    """
    start: int | None = None
    level: int | None = None  # indent of the open list item; None in a paragraph
    parts: list[str] = []
    for number, raw in enumerate([*lines, b""]):
        line = decode_note(raw).expandtabs(4).rstrip()
        indent = len(line) - len(line.lstrip())
        bullet = _BULLET.match(line)
        if bullet and start is not None and level is not None and indent > level + 1:
            bullet = None  # part of the item above
        divider = not line or bool(_HEADING_OR_RULE.match(line))
        if start is not None and (divider or bullet):
            yield start, number, "\n".join(parts)
            start = None
        if divider:
            continue
        if start is None:
            start = number
            level = indent if bullet else None
            parts = [line[bullet.end() :] if bullet else line.strip()]
        else:
            parts.append(line.strip())


def note_memories(path: Path, place: str) -> list[Memory]:
    """The entries of a notes file, in the file's order."""
    try:
        lines = path.read_bytes().split(b"\n")
    except FileNotFoundError:
        return []
    found: dict[str, Memory] = {}
    for _, _, text in _note_entries(lines):
        memory = Memory(id=_text_id(text), place=place, text=text)
        found.setdefault(memory.id, memory)
    return list(found.values())


def delete_note(path: Path, memory_id: str) -> bool:
    """Remove one entry's lines from a notes file; nothing else changes."""

    def without_entry(data: bytes) -> bytes | None:
        lines = data.split(b"\n")
        gone = {
            number
            for start, end, text in _note_entries(lines)
            if _text_id(text) == memory_id
            for number in range(start, end)
        }
        if not gone:
            return None
        return b"\n".join(
            line for number, line in enumerate(lines) if number not in gone
        )

    return path.exists() and change_note_file(path, without_entry)


__all__ = [
    "LEARNED",
    "NOTES",
    "PROFILE",
    "SAVED",
    "IndexedFile",
    "Memory",
    "delete_note",
    "delete_saved",
    "learned_memories",
    "note_memories",
    "saved_memories",
]
