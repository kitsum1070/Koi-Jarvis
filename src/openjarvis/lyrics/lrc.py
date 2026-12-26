"""LRC parsing: timed lines, metadata, offsets, and LRCLIB's ``lyricsfile``.

Everything here is plain text in, plain data out. Text is never treated as
markup; the buddy renders it as text only.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Optional

from openjarvis.lyrics.language import scripts

MAX_BYTES = 256 * 1024
MAX_LINES = 3000
#: A line with no end (and no next line) is hidden this long after it starts.
DEFAULT_LINE_MS = 8000
#: Lines stamped past the song's end by more than this are dropped.
PAST_END_MS = 5000

_STAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
# [h:mm:ss.xx] needs its dot: [mm:ss:xx] is the colon form of minutes and seconds.
_HOUR_STAMP = re.compile(r"\[(\d{1,2}):(\d{1,2}):(\d{1,2})\.(\d{1,3})\]")
_TAG = re.compile(r"^\[([a-zA-Z#]+):(.*)\]\s*$")
_WORD = re.compile(r"<(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?>")
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_GAP_TEXT = {"", "♪", "♫", "♬", "...", "…", "-", "*"}
_SECTION = re.compile(
    r"^[\[(（【]\s*(?:chorus|verse|pre[- ]?chorus|bridge|intro|outro|hook|refrain"
    r"|instrumental"
    r"|interlude|副歌|主歌|间奏|間奏|前奏|尾奏)(?:\s*\d+)?\s*[\])）】]$",
    re.IGNORECASE,
)
#: Lines before a credit among this many first lines are a heading, not lyrics.
_HEAD_LINES = 4
_CREDIT = re.compile(
    r"^\s*(?:作词|作詞|作曲|编曲|編曲|词|詞|曲|制作人|製作人|监制|監製|混音|和声|和聲|吉他|贝斯|貝斯|鼓|弦乐|弦樂|录音|錄音|母带|母帶|OP|SP|出品|发行|發行"
    r"|lyricist|lyrics by|lyrics|written by|composer|composed by|music by"
    r"|arranger|arranged by"
    r"|producer|produced by|mixed by|mastered by|vocals?)\s*[:：/]",
    re.IGNORECASE,
)


@dataclass
class Word:
    start_ms: int
    text: str


@dataclass
class LyricLine:
    start_ms: int
    text: str
    end_ms: Optional[int] = None
    #: Word timing, kept for later word highlighting; not shown in v1.
    words: list[Word] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"startMs": self.start_ms, "endMs": self.end_ms, "text": self.text}


@dataclass
class ParsedLyrics:
    lines: list[LyricLine]
    meta: dict[str, str]
    #: The file's own ``[offset:]`` in ms; positive shows lyrics earlier.
    offset_ms: int = 0
    has_word_timing: bool = False
    has_end_times: bool = False


class LyricsTooLarge(ValueError):
    pass


def _ms(minutes: str, seconds: str, frac: Optional[str], hours: str = "0") -> int:
    frac = frac or "0"
    if len(frac) == 1:
        frac_ms = int(frac) * 100
    elif len(frac) == 2:
        frac_ms = int(frac) * 10
    else:
        frac_ms = int(frac[:3])
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + frac_ms


def clean_text(text: str) -> str:
    """CRLF, byte order marks, zero width and control characters removed."""
    text = _ZERO_WIDTH.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    return _CONTROL.sub("", unicodedata.normalize("NFC", text))


def is_gap(text: str) -> bool:
    return text.strip() in _GAP_TEXT or set(text.strip()) <= {
        "♪",
        "♫",
        "♬",
        " ",
        ".",
        "…",
    }


def _leading_stamps(line: str) -> tuple[list[int], str]:
    stamps: list[int] = []
    rest = line.strip()
    while rest.startswith("["):
        m = _HOUR_STAMP.match(rest)
        if m:
            stamps.append(_ms(m.group(2), m.group(3), m.group(4), m.group(1)))
            rest = rest[m.end() :]
            continue
        m = _STAMP.match(rest)
        if not m:
            break
        stamps.append(_ms(m.group(1), m.group(2), m.group(3)))
        rest = rest[m.end() :]
    return stamps, rest


def _words(text: str, line_start: int) -> tuple[str, list[Word]]:
    if "<" not in text:
        return text, []
    words: list[Word] = []
    pieces = _WORD.split(text)
    # split gives [before, m, s, f, text, m, s, f, text, ...]
    shown = pieces[0]
    if pieces[0].strip():
        words.append(Word(line_start, pieces[0]))
    for i in range(1, len(pieces) - 3, 4):
        piece = pieces[i + 3]
        shown += piece
        if piece:
            words.append(Word(_ms(pieces[i], pieces[i + 1], pieces[i + 2]), piece))
    return shown, words


def parse_lrc(
    text: str,
    *,
    duration_ms: Optional[int] = None,
    keep_translation: bool = False,
) -> ParsedLyrics:
    """Timed lines from LRC text, sorted, with gaps, credits and section tags removed.

    Raises ``LyricsTooLarge`` past 256 KB or 3,000 lines.
    """
    if len(text.encode("utf-8", "ignore")) > MAX_BYTES:
        raise LyricsTooLarge("Lyrics file too large.")
    text = clean_text(text)
    raw_lines = text.split("\n")
    if len(raw_lines) > MAX_LINES:
        raise LyricsTooLarge("Too many lines.")
    meta: dict[str, str] = {}
    timed: list[tuple[int, int, str, list[Word]]] = []  # (stamp, order, text, words)
    order = 0
    for raw in raw_lines:
        stamps, rest = _leading_stamps(raw)
        if not stamps:
            tag = _TAG.match(raw.strip())
            if tag:
                meta[tag.group(1).lower()] = tag.group(2).strip()
            continue
        for stamp in stamps:
            shown, words = _words(rest, stamp)
            timed.append((stamp, order, shown.strip(), words))
            order += 1
    offset = 0
    try:
        offset = int(meta.get("offset", "0").strip().lstrip("+") or 0)
    except ValueError:
        offset = 0
    timed.sort(key=lambda t: (t[0], t[1]))
    # The same stamp twice with different text: one of them is a translation or
    # a romanisation, nearly always the second.
    main = main_script("\n".join(t[2] for t in timed))
    lines: list[LyricLine] = []
    for stamp, _order, shown, words in timed:
        if lines and lines[-1].start_ms == stamp and not is_gap(shown):
            if not keep_translation:
                if in_script(shown, main) and not in_script(lines[-1].text, main):
                    lines[-1] = LyricLine(stamp, shown, words=words)
                continue
        lines.append(LyricLine(stamp, shown, words=words))
    if not keep_translation:
        lines = _own_lines(lines)
    lines = _drop_credits(lines)
    if duration_ms:
        lines = [ln for ln in lines if ln.start_ms <= duration_ms + PAST_END_MS]
    return ParsedLyrics(
        lines=finish_lines(lines, duration_ms),
        meta=meta,
        offset_ms=offset,
        has_word_timing=any(ln.words for ln in lines),
    )


def main_script(text: str) -> str:
    """The writing system of the words when it is not Latin letters, else ""."""
    count = scripts(text)
    total = sum(count.values())
    kana = count.pop("KATAKANA", 0) + count.pop("HIRAGANA", 0)
    if kana:
        count["CJK"] = count.get("CJK", 0) + kana
    count.pop("LATIN", None)
    if not count:
        return ""
    script, letters = count.most_common(1)[0]
    return script if letters >= 0.15 * total else ""


def in_script(text: str, script: str) -> bool:
    if not script:
        return False
    found = scripts(text)
    if script == "CJK" and (found.get("KATAKANA") or found.get("HIRAGANA")):
        return True
    return bool(found.get(script))


def _own_lines(lines: list[LyricLine]) -> list[LyricLine]:
    """Lines without the translation some uploads put next to or under each one."""
    sung = [ln for ln in lines if not is_gap(ln.text)]
    if len(sung) < 6:
        return lines
    joined = sum(1 for ln in sung if "^" in ln.text)
    if joined >= 0.5 * len(sung):  # "original^translation"
        return [
            LyricLine(ln.start_ms, ln.text.split("^", 1)[0].strip(), ln.end_ms)
            if "^" in ln.text
            else ln
            for ln in lines
        ]
    script = main_script("\n".join(ln.text for ln in sung))
    if not script:
        return lines
    own = [in_script(ln.text, script) for ln in sung]
    changes = sum(1 for a, b in zip(own, own[1:]) if a != b)
    # Songs mix in English lines, but not every other line all the way through.
    if changes < 0.85 * (len(sung) - 1):
        return lines
    return [ln for ln in lines if is_gap(ln.text) or in_script(ln.text, script)]


def own_words(text: str) -> str:
    """Untimed words without credits, tags or a translation under each line."""
    lines = [LyricLine(i, ln) for i, ln in enumerate(plain_text(text).split("\n"))]
    lines = _own_lines(lines)
    return "\n".join(ln.text for ln in _drop_credits(lines)).strip()


def _drop_credits(lines: list[LyricLine]) -> list[LyricLine]:
    """Credit lines at the start (作词, Composer...) and section tags anywhere."""
    out: list[LyricLine] = []
    leading = True
    # A heading such as "古巨基 - 必杀技" often comes before the credits: whatever
    # precedes a credit among the first few lines is not sung either.
    words = [i for i, ln in enumerate(lines) if not is_gap(ln.text.strip())][
        :_HEAD_LINES
    ]
    credits = [i for i in words if _CREDIT.match(lines[i].text.strip())]
    head_end = credits[-1] if credits else -1
    for i, ln in enumerate(lines):
        text = ln.text.strip()
        if i < head_end and not _SECTION.match(text):
            if is_gap(text):
                out.append(ln)
            continue
        if _SECTION.match(text):
            out.append(LyricLine(ln.start_ms, ""))  # still ends the line before it
            continue
        if leading and (_CREDIT.match(text) or is_gap(text)):
            if is_gap(text):
                out.append(ln)
            continue
        if not is_gap(text):
            leading = False
        out.append(ln)
    return out


def finish_lines(
    lines: list[LyricLine], duration_ms: Optional[int] = None
) -> list[LyricLine]:
    """Sets each line's end and removes gap markers.

    A line ends at its own end time when the file gave one, else at the next
    line (a gap marker included), else ``DEFAULT_LINE_MS`` after it starts.
    """
    out: list[LyricLine] = []
    for i, ln in enumerate(lines):
        if is_gap(ln.text):
            continue
        nxt = lines[i + 1].start_ms if i + 1 < len(lines) else None
        end = ln.end_ms
        if end is None or end <= ln.start_ms:
            end = (
                nxt
                if nxt is not None and nxt > ln.start_ms
                else ln.start_ms + DEFAULT_LINE_MS
            )
        if nxt is not None and nxt > ln.start_ms:
            end = min(end, nxt)
        end = min(end, ln.start_ms + DEFAULT_LINE_MS * 2)
        if duration_ms:
            end = min(end, duration_ms + PAST_END_MS)
        out.append(LyricLine(ln.start_ms, ln.text, end, ln.words))
    return out


def parse_lyricsfile(
    text: str, *, duration_ms: Optional[int] = None
) -> Optional[ParsedLyrics]:
    """LRCLIB's YAML ``lyricsfile`` (lines with ``start_ms`` and ``end_ms``).

    Returns None when the shape is not the one expected, so the caller falls
    back to the plain LRC text.
    """
    if not text or len(text.encode("utf-8", "ignore")) > MAX_BYTES:
        return None
    try:
        import yaml  # noqa: PLC0415

        data = yaml.safe_load(clean_text(text))
    except Exception:  # noqa: BLE001 - missing PyYAML or an unexpected shape
        return None
    if not isinstance(data, dict) or not isinstance(data.get("lines"), list):
        return None
    rows = data["lines"]
    if len(rows) > MAX_LINES:
        return None
    lines: list[LyricLine] = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        start = row.get("start_ms")
        end = row.get("end_ms")
        text_value = row.get("text")
        if not isinstance(start, int) or not isinstance(text_value, (str, int, float)):
            return None
        words: list[Word] = []
        for w in row.get("words") or []:
            if isinstance(w, dict) and isinstance(w.get("start_ms"), int):
                words.append(Word(w["start_ms"], str(w.get("text") or "")))
        lines.append(
            LyricLine(
                start,
                clean_text(str(text_value)).strip(),
                end if isinstance(end, int) else None,
                words,
            )
        )
    lines.sort(key=lambda ln: ln.start_ms)
    lines = _drop_credits(_own_lines(lines))
    if duration_ms:
        lines = [ln for ln in lines if ln.start_ms <= duration_ms + PAST_END_MS]
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    return ParsedLyrics(
        lines=finish_lines(lines, duration_ms),
        meta={str(k): str(v) for k, v in (meta or {}).items()},
        has_word_timing=any(ln.words for ln in lines),
        has_end_times=any(ln.end_ms is not None for ln in lines),
    )


def plain_text(parsed_or_text: Any) -> str:
    """The words without timing, for "show the full lyrics"."""
    if isinstance(parsed_or_text, ParsedLyrics):
        return "\n".join(ln.text for ln in parsed_or_text.lines)
    text = clean_text(str(parsed_or_text or ""))
    out = []
    for raw in text.split("\n"):
        _stamps, rest = _leading_stamps(raw)
        if _TAG.match(raw.strip()) and not _stamps:
            continue
        out.append(_WORD.sub("", rest).strip())
    return "\n".join(out).strip()


__all__ = [
    "LyricLine",
    "LyricsTooLarge",
    "ParsedLyrics",
    "finish_lines",
    "is_gap",
    "own_words",
    "parse_lrc",
    "parse_lyricsfile",
    "plain_text",
]
