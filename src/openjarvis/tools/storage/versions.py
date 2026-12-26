"""Tell a document that was added before from another one with the same name.

Keeping an old copy costs little, but the text of another document would be
lost. A name alone proves nothing: two bills share a name and most of their
words. So an old copy only goes by itself when its text is the same, or when
the folder it is in also fits and most of its text is still there.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from openjarvis.core.chinese import CHARS

_WORD_RE = re.compile(rf"[{CHARS}]|[^\W{CHARS}]+")
# Single words say little: two documents about one subject share most of them.
_RUN = 4
_SHARED = 0.75


def _runs(parts: Iterable[str]) -> set[tuple[str, ...]]:
    """Every run of four words in *parts*, or a whole part that is shorter."""
    runs: set[tuple[str, ...]] = set()
    for part in parts:
        words = _WORD_RE.findall(part.casefold())
        for start in range(max(1, len(words) - _RUN + 1)):
            runs.add(tuple(words[start : start + _RUN]))
    runs.discard(())
    return runs


def is_new_version(old: Iterable[str], new: Iterable[str]) -> bool:
    """Whether *new* is the document *old*, unchanged or edited.

    Both are the parts a document was split into for the index.
    """
    before = _runs(old)
    return bool(before) and len(before & _runs(new)) >= _SHARED * len(before)


def same_text(old: Iterable[str], new: Iterable[str]) -> bool:
    """Whether *old* and *new* hold the same text, however it was split."""
    before = " ".join(" ".join(old).split())
    return bool(before) and before == " ".join(" ".join(new).split())


def names_folder(relative: str) -> bool:
    """Whether the path *relative* says which folder its file is in."""
    return len([name for name in re.split(r"[\\/]+", relative) if name]) > 1


def names_same_file(relative: str, full: str) -> bool:
    """Whether the path *full* ends with the whole path *relative*."""
    if re.match(r"[\\/]|[A-Za-z]:", relative):
        return False
    end = re.split(r"[\\/]+", relative.casefold())
    return bool(relative) and re.split(r"[\\/]+", full.casefold())[-len(end) :] == end


__all__ = ["is_new_version", "names_folder", "names_same_file", "same_text"]
