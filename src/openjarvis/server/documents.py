"""Files attached in chat: reading them, and which models may be sent them.

A file is read once, when it is attached. The client keeps the text and sends it
with each request, so the server stores nothing. Like pictures, files stay on
this PC, and a request that would send one anywhere else is refused here.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from openjarvis.server.models import ChatDocument, ChatMessage
from openjarvis.server.pictures import away_from_this_pc
from openjarvis.tools.storage import readers

MAX_DOCUMENTS = 4
MAX_FILE_BYTES = 50 * 1024 * 1024
# About 400 pages of plain text. The model reads a small part of one this long.
MAX_CHARS = 1_000_000


class DocumentError(ValueError):
    """The files in a request cannot be used; the text says why."""


def read_attached(name: str, data: bytes) -> ChatDocument:
    """The text of an attached file. Raises ``DocumentError`` with the reason."""
    if len(data) > MAX_FILE_BYTES:
        size = MAX_FILE_BYTES // (1024 * 1024)
        raise DocumentError(f"{name} is larger than {size} MB.")
    try:
        text = readers.read_bytes(name, data, number_pages=True).strip()
    except (ImportError, readers.UnreadableDocument) as exc:
        raise DocumentError(f"{name} could not be read. {exc}.") from exc
    if not text:
        is_document = name.lower().endswith(readers.DOCUMENT_SUFFIXES)
        why = readers.NO_TEXT if is_document else "It is empty"
        raise DocumentError(f"{name} could not be read. {why}.")
    if len(text) > MAX_CHARS:
        raise DocumentError(f"{name} is too long for a chat. Attach a part of it.")
    return ChatDocument(name=name, text=text)


def check_documents(messages: Sequence[ChatMessage]) -> bool:
    """Whether *messages* hold files. Raises ``DocumentError`` for unusable ones."""
    count = 0
    for message in messages:
        if not message.documents:
            continue
        if message.role != "user":
            raise DocumentError("Only user messages can hold files.")
        count += len(message.documents)
        if count > MAX_DOCUMENTS:
            raise DocumentError(f"Send at most {MAX_DOCUMENTS} files at a time.")
        if any(len(document.text) > MAX_CHARS for document in message.documents):
            raise DocumentError("A file is too long for a chat.")
    return count > 0


def document_refusal(engine: Any, model: str) -> str | None:
    """Why *model* on *engine* may not be sent files, or None if it may.

    Raises ``EngineConnectionError`` if Ollama does not answer.
    """
    return away_from_this_pc(engine, model, "files")


__all__ = [
    "MAX_CHARS",
    "MAX_DOCUMENTS",
    "MAX_FILE_BYTES",
    "DocumentError",
    "check_documents",
    "document_refusal",
    "read_attached",
]
