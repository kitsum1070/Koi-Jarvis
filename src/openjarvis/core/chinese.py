"""Chinese text in names, notes and searches.

Chinese is written without spaces, so code that looks for words finds none in
it. The helpers here cut Chinese text into pairs of characters, which is how a
search can match 論文 inside 今日要交論文大綱, and treat Traditional and
Simplified spellings of a name as the same name.

The two scripts are only matched to each other when OpenCC is installed (it
comes with the ``voiceclip`` and ``lyrics`` extras). Without it each script
still works by itself.
"""

from __future__ import annotations

import math
import re
from typing import Any, Iterable, Sequence

# Chinese characters, the less common blocks used in Cantonese and in names,
# and Japanese kana, which are also written without spaces.
_RANGES = (
    ("\u3040", "\u30ff"),
    ("\u3400", "\u4dbf"),
    ("\u4e00", "\u9fff"),
    ("\uf900", "\ufaff"),
    ("\U00020000", "\U000323af"),
)
CHARS = "".join(f"{first}-{last}" for first, last in _RANGES)
_RUN = re.compile(f"[{CHARS}]+")

# The usual BM25 constants, the same as SQLite's own ranking.
_K1 = 1.2
_B = 0.75


def has_chinese(text: str) -> bool:
    return bool(_RUN.search(text or ""))


def without_chinese(text: str) -> str:
    """*text* with a space in place of each stretch of Chinese."""
    return _RUN.sub(" ", text or "")


def to_simplified(text: str) -> str:
    """*text* in Simplified characters, to compare names in either script."""
    if not has_chinese(text):
        return text
    from openjarvis.lyrics import normalise

    return normalise.to_simplified(text)


def _to_traditional(text: str) -> str:
    from openjarvis.lyrics import normalise

    return normalise.to_traditional(text)


def search_terms(query: str) -> list[str]:
    """The pairs of characters to look for (a lone character stays alone)."""
    terms: dict[str, None] = {}
    for run in _RUN.findall(query or ""):
        if len(run) == 1:
            terms[run] = None
        for i in range(len(run) - 1):
            terms[run[i : i + 2]] = None
    return list(terms)


def spellings(term: str) -> tuple[str, ...]:
    """*term* as written, and in the other script when that differs."""
    return tuple(dict.fromkeys((term, to_simplified(term), _to_traditional(term))))


def other_script(text: str) -> str:
    """The Chinese in *text* in the script it is not written in, or ""."""
    runs = " ".join(_RUN.findall(text or ""))
    if not runs:
        return ""
    return " ".join(s for s in spellings(runs) if s != runs)


def sql_filter(*columns: str) -> str:
    """An SQL condition for rows with Chinese in any of *columns*.

    Used both for a partial index and for the search that reads it. SQLite
    only uses the index when the two are written the same way.
    """
    return "(" + " OR ".join(f"{c} GLOB '*[{CHARS}]*'" for c in columns) + ")"


def _length(text: str) -> float:
    """The length of *text* in words, more or less.

    English words count once, and so does each Chinese character.
    """
    chinese = sum(map(len, _RUN.findall(text)))
    return chinese + (len(text) - chinese) / 6


def rank(terms: Sequence[str], rows: Iterable[tuple[Any, str]]) -> dict[Any, float]:
    """BM25 scores, by row id, for the rows that have any of *terms*."""
    looks = [spellings(t) for t in terms]
    found: list[tuple[Any, float, list[int]]] = []
    total = 0
    length = 0.0
    seen_in = [0] * len(looks)
    for row_id, text in rows:
        size = _length(text)
        total += 1
        length += size
        counts = [sum(text.count(s) for s in look) for look in looks]
        if any(counts):
            found.append((row_id, size, counts))
            for i, count in enumerate(counts):
                seen_in[i] += bool(count)
    if not found:
        return {}
    weight = [math.log(1 + (total - n + 0.5) / (n + 0.5)) for n in seen_in]
    average = length / total
    return {
        row_id: sum(
            w * c * (_K1 + 1) / (c + _K1 * (1 - _B + _B * size / average))
            for w, c in zip(weight, counts)
            if c
        )
        for row_id, size, counts in found
    }


__all__ = [
    "CHARS",
    "has_chinese",
    "other_script",
    "rank",
    "search_terms",
    "spellings",
    "sql_filter",
    "to_simplified",
    "without_chinese",
]
