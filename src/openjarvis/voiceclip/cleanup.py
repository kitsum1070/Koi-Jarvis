"""Text clean-up applied to every recognised sentence.

Conservative, rule based: Cantonese and English filler removal, restart
collapsing, the Cantonese 係 fix, the user's own word fixes
(``replacements.txt``) and fuzzy snapping to their English terms
(``vocab.txt``). Both files are reloaded when they change, so edits apply from
the next sentence without a restart.
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Callable, Generic, TypeVar

PUNCT = "，。！？、；：,.!?;: "
HAN = "\u4e00-\u9fff"
_RULES = [
    # hesitation sounds that carry no meaning anywhere in Cantonese text
    (re.compile(r"[誒呃嗯唉哎噢喔]+"), ""),
    # 啊 / 呀 / 哦 standalone (start, or between punctuation) are fillers
    (re.compile(r"(^|[" + PUNCT + r"])[啊呀哦]+(?=[" + PUNCT + r"]|$)"), r"\1"),
    (re.compile(r"^[啊呀哦]+"), ""),
    # 啊 / 呀 in the middle of a clause (a Chinese character on both sides) is a
    # pause, e.g. 我諗住啊聽日. Sentence-final 啊 / 呀 (before punctuation or end)
    # is kept: 好啊, 係呀.
    (re.compile(r"(?<=[" + HAN + r"])[啊呀]+(?=[" + HAN + r"])"), ""),
    # 唔 needs a verb after it. "唔，係今日" is a stutter, so join it: 唔係今日.
    (re.compile(r"唔+[" + PUNCT + r"]+(?=[" + HAN + r"])"), "唔"),
    # a 唔 with nothing usable after it is a hum
    (re.compile(r"唔+(?=[" + PUNCT + r"]|$)"), ""),
    # a doubled 唔 (after the join above, or a stutter) is never meant
    (re.compile(r"唔{2,}"), "唔"),
    # English hesitations as whole words
    (re.compile(r"\b(u+m+|u+h+|e+r+m*|hmm+|mm+)\b[,.]?\s*", re.IGNORECASE), ""),
    # tidy up what is left behind
    (re.compile(r"\s*([，。！？、；：])\s*"), r"\1"),
    (re.compile(r"([，、；：])(?=[，。！？、；：])"), ""),
    (re.compile(r"([，。！？、；：,.!?;:]){2,}"), r"\1"),
    (re.compile(r"^[，。！？、；：,.!?;:\s]+"), ""),
    (re.compile(r"\s{2,}"), " "),
    # SenseVoice writes "well said ." with a space; a dot that starts a word
    # (.NET) stays
    (re.compile(r"\s+([,.!?;:])(?=\s|$)"), r"\1"),
]

# Cantonese 係 (to be). SenseVoice writes Simplified 系 and OpenCC keeps it,
# because 系 is also a Traditional character (系統). Convert unless it is part
# of such a word.
_XI_KEEP_BEFORE = "體學科派星直水語母父嫡旁世"
_XI_KEEP_AFTER = "統列"
_XI = re.compile(r"(?<![" + _XI_KEEP_BEFORE + r"])系(?![" + _XI_KEEP_AFTER + r"])")
# OpenCC also turns phrases like 都系 into 都繫; in speech 繫 only appears in
# 聯繫 / 維繫 / 連繫
_HAI2 = re.compile(r"(?<![聯維連])繫")


def fix_cantonese(text: str) -> str:
    return _HAI2.sub("係", _XI.sub("係", text))


# ---- user dictionaries ----

T = TypeVar("T")


class _FileCache(Generic[T]):
    """Parse a text file, re-parsing only when its modification time changes."""

    def __init__(self, path: Path | None, parse: Callable[[str], T], empty: T):
        self.path = Path(path) if path else None
        self._parse = parse
        self._empty = empty
        self._mtime = -1.0
        self._value = empty
        self._lock = threading.Lock()

    def get(self) -> T:
        if self.path is None:
            return self._empty
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            return self._empty
        with self._lock:
            if mtime != self._mtime:
                self._value = self._parse(self.path.read_text(encoding="utf-8"))
                self._mtime = mtime
            return self._value


def parse_replacements(content: str) -> list[tuple[re.Pattern, str]]:
    """``wrong => right`` per line; English matches ignore case."""
    rules = []
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=>" not in line:
            continue
        wrong, right = (x.strip() for x in line.split("=>", 1))
        if wrong:
            flags = re.IGNORECASE if wrong.isascii() else 0
            rules.append((re.compile(re.escape(wrong), flags), right))
    return rules


def parse_vocab(content: str) -> list[tuple[str, str]]:
    """One English term per line; terms under 7 letters are too risky."""
    terms = []
    for line in content.splitlines():
        term = line.split("#", 1)[0].strip()
        key = re.sub(r"[^a-z]", "", term.lower())
        if len(key) >= 7:
            terms.append((term, key))
    return terms


class UserDictionary:
    """The user's ``replacements.txt`` and ``vocab.txt`` (either may be absent)."""

    def __init__(
        self,
        replacements_path: Path | str | None = None,
        vocab_path: Path | str | None = None,
    ):
        self._repl = _FileCache(
            Path(replacements_path) if replacements_path else None,
            parse_replacements,
            [],
        )
        self._vocab = _FileCache(
            Path(vocab_path) if vocab_path else None, parse_vocab, []
        )

    def replacements(self) -> list[tuple[re.Pattern, str]]:
        return self._repl.get()

    def vocab(self) -> list[tuple[str, str]]:
        return self._vocab.get()


EMPTY_DICTIONARY = UserDictionary()

REPLACEMENTS_TEMPLATE = """\
# Words the model keeps getting wrong. One per line:  wrong => right
# English matches ignore case. Lines starting with # are ignored.
# Edit and save; the server picks it up on the next sentence, no restart needed.
# Example:
# bristle station => Bristol station
"""

VOCAB_TEMPLATE = """\
# English terms you use that the model misspells. One per line, # for comments.
# A run of English words spelled close to a term is replaced by it
# ("reinforce learning" => "reinforcement learning").
# Terms under 7 letters are ignored here (too risky); put those in
# replacements.txt instead.
# Saved changes apply from the next sentence, no restart needed.
"""


def seed_dictionaries(replacements: Path, vocab: Path) -> None:
    """Create commented templates the first time, never overwrite."""
    for path, text in ((replacements, REPLACEMENTS_TEMPLATE), (vocab, VOCAB_TEMPLATE)):
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")


# ---- vocabulary snapping ----
# A run of 1-3 English words spelled close to a term is replaced by it, e.g.
# "reinforce learning" => "reinforcement learning". Short terms are strict so
# that ordinary words are never touched: under 7 letters must match exactly
# (so no-op), 7-9 letters allow 1 wrong letter, longer terms 1 per 4 letters.
_WORD = re.compile(r"[A-Za-z]+")


def _edits(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def snap_vocab(text: str, vocab: list[tuple[str, str]]) -> str:
    if not vocab:
        return text
    words = list(_WORD.finditer(text))
    found, i = [], 0
    while i < len(words):
        best = None
        for n in (3, 2, 1):
            run = words[i : i + n]
            if len(run) < n or any(
                text[a.end() : b.start()] != " " for a, b in zip(run, run[1:])
            ):
                continue  # only words separated by single spaces
            cand = "".join(w.group().lower() for w in run)
            for term, key in vocab:
                allowed = 1 if len(key) <= 9 else len(key) // 4
                if abs(len(cand) - len(key)) > allowed or cand.startswith(key):
                    # too different in length, or an inflection (terminated,
                    # intractably)
                    continue
                d = _edits(cand, key)
                if 0 < d <= allowed and (best is None or d < best[0]):
                    best = (d, n, term)
        if best:
            found.append((words[i].start(), words[i + best[1] - 1].end(), best[2]))
            i += best[1]
        else:
            i += 1
    for start, end, term in reversed(found):
        text = text[:start] + term + text[end:]
    return text


_HAN_ASCII = re.compile(
    r"(?<=[" + HAN + r"])(?=[A-Za-z])|(?<=[A-Za-z])(?=[" + HAN + r"])"
)


def apply_replacements(text: str, dictionary: UserDictionary = EMPTY_DICTIONARY) -> str:
    for rx, right in dictionary.replacements():
        text = rx.sub(right, text)
    text = snap_vocab(text, dictionary.vocab())
    # keep a space between Chinese and English words, as the model itself does
    return _HAN_ASCII.sub(" ", text)


# Restarts while thinking: 聽日聽日, 我咁我咁, "can you send me Can you send me".
# Only phrases of 2-4 Chinese characters or 2-6 English words; single doubled
# characters (慢慢, 啱啱) and single English words (very very) are normal
# speech. Verb + 下 reduplication (行下行下) is meant.
_REPEAT_HAN = re.compile(r"([" + HAN + r"]{1,3}[" + HAN + r"])\1+")
_REPEAT_EN = re.compile(
    r"\b((?:[A-Za-z']+\s+){1,5}[A-Za-z']+)([\s,.]+\1\b)+", re.IGNORECASE
)


def collapse_repeats(text: str) -> str:
    text = _REPEAT_HAN.sub(
        lambda m: (
            m.group(0)
            if m.group(1)[-1] in "下吓" or len(m.group(1)) < 2
            else m.group(1)
        ),
        text,
    )
    return _REPEAT_EN.sub(r"\1", text)


def clean_text(
    text: str, lang: str = "", dictionary: UserDictionary = EMPTY_DICTIONARY
) -> str:
    for rx, rep in _RULES:
        text = rx.sub(rep, text)
    text = collapse_repeats(text)
    # Cantonese spoken with the EN key still gets the 係 fix
    if lang == "yue" or (lang == "en" and re.search("[" + HAN + "]", text)):
        text = fix_cantonese(text)
    text = apply_replacements(text, dictionary)
    text = text.strip()
    if text[:1].islower():  # a removed "Um, " leaves a lower-case start
        text = text[0].upper() + text[1:]
    return text


# "自動加標點" switched off on the phone (punct=0): drop the sentence punctuation
# the recogniser added. Full-width marks go without a trace, except that a space
# replaces one sitting between a Chinese character and an English word, so the
# words stay apart. An ASCII mark goes only when it ends a word, so 3.5, .NET,
# don't and e-mail are left alone.
_PUNCT_FW = re.compile(r"[，。！？、；：]+")
_PUNCT_ASCII = re.compile(r"(?<=\S)[,.!?;:]+(?=\s|$)")
_HAN_OR_ASCII_PAIR = re.compile(
    r"(?<=[" + HAN + r"])[A-Za-z0-9]|(?<=[A-Za-z0-9])[" + HAN + r"]"
)


def strip_punct(text: str) -> str:
    def fw(m: re.Match) -> str:
        before, after = text[m.start() - 1 : m.start()], text[m.end() : m.end() + 1]
        return " " if _HAN_OR_ASCII_PAIR.search(before + after) else ""

    text = _PUNCT_FW.sub(fw, text)
    text = _PUNCT_ASCII.sub("", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def short_language(code: str) -> str:
    """Map a browser language tag (yue-Hant-HK, en-GB, cmn-Hans-CN) to yue/zh/en."""
    if code.startswith(("yue", "zh-HK")):
        return "yue"
    if code.startswith(("zh", "cmn")):
        return "zh"
    if code.startswith("en"):
        return "en"
    return ""
