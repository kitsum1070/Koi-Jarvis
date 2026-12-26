"""Files sent along with a message, as the model reads them."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from openjarvis.core.types import Document, Message

# A file must not be able to end itself and go on as if the user wrote it.
_MARK_RE = re.compile(r"\[(?=\s*(?:start|end) of the file\b)", re.IGNORECASE)


def _in_a_name(name: str) -> str:
    return " ".join(name.replace('"', "'").replace("[", "(").replace("]", ")").split())


def _written(document: Document) -> str:
    name = _in_a_name(document.name)
    parts = " (only some parts, as it is too long)" if document.left_out else ""
    text = _MARK_RE.sub("(", document.text)
    return f'[Start of the file "{name}"{parts}]\n{text}\n[End of the file "{name}"]'


def write_out(messages: Sequence[Message]) -> list[Message]:
    """*messages* with the files of each one written before its words."""
    return [
        replace(
            message,
            content="\n\n".join([*map(_written, message.documents), message.text]),
            documents=None,
        )
        if message.documents
        else message
        for message in messages
    ]


__all__ = ["write_out"]
