"""Safe reading and writing of MEMORY.md and USER.md.

The model's tools, the dashboard and the prompt builder all use these files, so
they share one way to decode them and one lock around every change.
"""

from __future__ import annotations

import locale
from collections.abc import Callable
from pathlib import Path

from openjarvis.memory.store import _cross_process_lock, write_atomically


def decode_note(data: bytes) -> str:
    """Decode UTF-8 text, or a line that older versions wrote in the code page."""
    return "\n".join(_decode_line(line) for line in data.split(b"\n"))


def _decode_line(line: bytes) -> str:
    for encoding in ("utf-8-sig", locale.getencoding()):
        try:
            return line.decode(encoding)
        except UnicodeDecodeError:
            continue
    return line.decode("cp1252", "replace")


def read_note_file(path: Path) -> str:
    """The file's text with plain newlines, or "" when there is no file."""
    try:
        return decode_note(path.read_bytes()).replace("\r\n", "\n")
    except FileNotFoundError:
        return ""


def change_note_file(path: Path, change: Callable[[bytes], bytes | None]) -> bool:
    """Replace the file with what *change* makes of it; None leaves it alone.

    The lock covers reading as well as writing. Otherwise two changes at once
    could undo each other, and bring back an entry that was deleted.
    """
    path = path.resolve()  # replace the file a link points to, not the link
    with _cross_process_lock(path.with_name(path.name + ".lock")):
        try:
            before = path.read_bytes()
        except FileNotFoundError:
            before = b""
        after = change(before)
        if after is None:
            return False
        write_atomically(path, after)
    return True


def change_note_text(path: Path, change: Callable[[str], str | None]) -> bool:
    """Like :func:`change_note_file`, for text with plain newlines."""

    def edit(data: bytes) -> bytes | None:
        after = change(decode_note(data).replace("\r\n", "\n"))
        return None if after is None else after.encode("utf-8")

    return change_note_file(path, edit)


__all__ = ["change_note_file", "change_note_text", "decode_note", "read_note_file"]
