"""Every name a title or an artist can be read as.

The same song is "ピースサイン - Peace Sign" on YouTube Music, "ピースサイン" on a
lyrics site and "Kenshi Yonezu 米津玄師 - Peace Sign (Official Video)" as an
upload. ``read_title`` lists what such a string can be called and which
version it is; ``read_artist`` does the same for performers. Whether two
strings mean the same song is decided by comparing those lists (match.py), so
nothing here has to guess which reading is the right one.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from openjarvis.lyrics.normalise import (
    _BAR,
    _DASH,
    _SITE_SUFFIX,
    _VARIANT_WORDS,
    _fold_spaced,
    _phrase_kind,
    clean_artist,
    fold,
    has_han,
    has_hangul,
    has_kana,
    is_latin,
    nfkc,
    split_artists,
)

_ENCLOSED = re.compile(
    r"\(([^()]*)\)|\[([^\[\]]*)\]|【([^【】]*)】|〔([^〔〕]*)〕|《([^《》]*)》|「([^「」]*)」"
    r"|『([^『』]*)』|〈([^〈〉]*)〉|“([^“”]*)”"
    r"|(?:^|(?<=\s))‘([^‘]{1,80})’(?=[\s)\]]|$)"
    r"|(?:^|(?<=\s))'([^']{1,80})'(?=[\s)\]]|$)|(?:^|(?<=\s))\"([^\"]{1,80})\"(?=\s|$)"
)
#: Brackets that put a name in quotes rather than adding a remark.
_QUOTE_MARKS = "【〔《「『〈“‘'\""
_SPLIT = re.compile(r"\s+/\s+|(?<=\S)\s*_\s+|:\s+")
#: Uploads also write "Artist- Title".
_LOOSE_DASH = re.compile(
    r"\s+[-_~\N{HYPHEN}\N{EN DASH}\N{EM DASH}]\s*"
    r"|\s*[-_~\N{HYPHEN}\N{EN DASH}\N{EM DASH}]\s+"
    r"|(?<=[A-Za-z])-(?=[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af])"
    r"|(?<=[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af])-"
)
_WAVE = re.compile(r"\s*[~\N{WAVE DASH}\N{FULLWIDTH TILDE}]\s*")

#: "Japanese ver.", "(國)", "[English Version]": the words are in this language.
_LANGUAGES = (
    ("ja", r"japan(?:ese)?|jpn?|日本語|日文|日语|日語|일본어"),
    ("en", r"english|eng|英文|英語|英语|영어"),
    ("ko", r"korean?|kor|kr|韓文|韩文|韓語|한국어"),
    (
        "zh",
        r"chinese|mandarin|cantonese|chn|國語?|国语?|粵語?|粤语?|中文|中国語|중국어",
    ),
    ("es", r"spanish|espa[nñ]ol"),
    ("fr", r"french|fran[cç]ais"),
    ("de", r"german|deutsch"),
    ("pt", r"portugu[eê]se?|portugu[eê]s"),
    ("it", r"italian[oe]?"),
    ("ru", r"russian"),
    ("uk", r"ukrainian"),
)
_VERSION_WORD = r"(?:ver(?:sion|\.)?|versi[oó]n|版|バージョン|버전|edition|cover)"
_LANGUAGE_TAGS = tuple(
    (
        code,
        re.compile(
            rf"^\W*(?:{words})\W*$"
            rf"|(?:^|[\s\-(])(?:in\s+)?(?:{words})[\s.\-]*{_VERSION_WORD}",
            re.IGNORECASE,
        ),
    )
    for code, words in _LANGUAGES
)
#: Subtitles offered with a video say nothing about the language sung.
_SUBTITLES = re.compile(
    r"\bsub(?:s|bed|titles?|titulad[oa])?\b|vietsub|字幕|中字|\blyrics?\b|歌詞|歌词"
    r"|가사|\bcc\b|\bkan\b|\brom\b|\bhan\b",
    re.IGNORECASE,
)

#: "[Han,Rom,Eng]", "[가사/발음/해석]": what the subtitles hold.
_SUBTITLE_LIST = re.compile(
    r"^\W*(?:(?:kan(?:ji)?|rom(?:aji)?|han(?:gul)?|eng(?:lish)?|esp|sub|viet|가사|발음|해석"
    r"|자막|번역|歌詞|和訳|日本語字幕)\W*)+$",
    re.IGNORECASE,
)
_LENGTH_NAME = re.compile(r"\b\d+\s*min(?:ute)?s?\b", re.IGNORECASE)
#: "Spring Day -Japanese Ver.-", "SONG ~Acoustic ver.~"
_DASHED = re.compile(r"\s[-~]\s?([^-~]{2,40}?)\s?[-~]\s*$")
#: Remarks that name the occasion or the edition, not another song.
_SOFT = re.compile(
    r"^(?:from|из|к/ф|theme|opening|ending|(?:op|ed)\s?\d*$|ost\b|taken from)"
    r"|より\W*$|^(?:19|20)\d\d$"
    r"|\b(?:ver\.?|version|edit|mix|master|session|sessions|soundtrack|ost|theme"
    r"|single|deluxe|bonus(?: track)?|ep)\W*$"
    r"|主題曲|主题曲|插曲|片尾曲|片頭曲|片头曲|主題歌|挿入歌|テーマ|電影|电影|映画|アニメ|劇集"
    r"|\bver\b|版\W*$|\bot\s*:|\bprod\b|特別演出|\bfrom\b",
    re.IGNORECASE,
)
#: Played, not sung: there are no words to show with these.
_PLAYED = re.compile(
    r"\b(?:piano|guitar|violin|cello|drum|bass|orchestral?|instrumental|saxophone|sax"
    r"|ukulele|harp|flute|music\s?box|marimba|8[\s-]?bit)\s+(?:cover|version|ver\b"
    r"|solo|tutorial|arrangement|playthrough)|オルゴール|(?:钢琴|鋼琴|吉他|小提琴|古筝|古箏|纯音乐)"
    r"(?:版|演奏|cover|翻弹)|叩いてみた|弾いてみた|\bdrum\s?cover\b|\bdance\s+cover\b|踊ってみた",
    re.IGNORECASE,
)
_KARAOKE = re.compile(
    r"\bkaraoke\b|カラオケ|伴奏|off\s?vocal|minus\s?one|노래방", re.IGNORECASE
)
_LIVE_PLACE = re.compile(
    r"\blive\b|\bconcert\b|\bunplugged\b|\btour\b|演唱会|演唱會|现场|現場|ライブ",
    re.IGNORECASE,
)
_ROMAN = {
    "i": "1",
    "ii": "2",
    "iii": "3",
    "iv": "4",
    "v": "5",
    "vi": "6",
    "vii": "7",
    "viii": "8",
    "ix": "9",
}
_PART = re.compile(
    r"\b(?:pts?|parts?)\b\.?\s*(\d+|[ivx]+)\b(?:\s*(?:-|to|&|and)\s*(\d+|[ivx]+)\b)?",
    re.IGNORECASE,
)
_ALL_VARIANTS = tuple(
    (name, word) for name, words in _VARIANT_WORDS.items() for word in words
)


def fold_title(text: str) -> str:
    """``fold`` with "Pt. II", "Part 2" and "&" / "and" spelt one way."""

    def part(m: re.Match[str]) -> str:
        nums = [_ROMAN.get(g.lower(), g) for g in m.groups() if g]
        return "part" + "to".join(nums)

    text = _PART.sub(part, nfkc(text))
    return fold(re.sub(r"\s*&\s*", " and ", text))


def _native(ch: str) -> bool:
    return has_han(ch) or has_kana(ch) or has_hangul(ch)


def split_scripts(text: str) -> tuple[str, str]:
    """("晴天", "Sunny Day") for "晴天 Sunny Day"; ("", "") without one clear border."""
    kinds = [
        "n" if _native(ch) else "l" if ch.isalpha() and is_latin(ch) else ""
        for ch in text
    ]
    runs: list[tuple[str, int]] = []
    for i, kind in enumerate(kinds):
        if kind and (not runs or runs[-1][0] != kind):
            runs.append((kind, i))
    if len(runs) != 2:
        return "", ""
    border = runs[1][1]
    left, right = text[:border].strip(" -/|:"), text[border:].strip(" -/|:")
    native, latin = (left, right) if runs[0][0] == "n" else (right, left)
    if sum(ch.isalpha() for ch in latin) < 2:
        return "", ""
    return native, latin


def _other_script(a: str, b: str) -> bool:
    """One of the two is written in Latin letters and the other is not."""
    if not fold(a) or not fold(b):
        return False
    return is_latin(a) != is_latin(b)


def variants_in(phrase: str) -> set[str]:
    """Every version a remark names: "Acoustic Live" is both."""
    low = _fold_spaced(phrase)
    found = set()
    for name, word in _ALL_VARIANTS:
        if is_latin(word):
            if re.search(rf"(?:^|[\s(\-+/]){re.escape(word)}(?:$|[\s)\-,.+/;:])", low):
                found.add(name)
        elif word in low:
            found.add(name)
    if "instrumental" in found and re.search(r"\bmr\b", low):
        # Korean for a backing track, and everyone else's title.
        found = (
            found if low in ("mr", "mr ver", "mr version") else found - {"instrumental"}
        )
    if "instrumental" in found and _KARAOKE.search(low):
        found.discard("instrumental")
        found.add("karaoke")
    return found


def language_tag(phrase: str) -> str:
    if _SUBTITLES.search(phrase):
        return ""
    for code, pattern in _LANGUAGE_TAGS:
        if pattern.search(phrase):
            return code
    return ""


@dataclass(frozen=True)
class TitleNames:
    #: Readable names, the likeliest first: what to search for.
    names: tuple[str, ...] = ()
    #: Folded names the song goes by.
    full: frozenset[str] = frozenset()
    #: Folded names with a subtitle or a second half left out: these only count
    #: together with a sure artist.
    loose: frozenset[str] = frozenset()
    variants: frozenset[str] = frozenset()
    #: The language the title says it is sung in ("" when it does not say).
    language: str = ""
    cover: bool = False
    #: An arrangement without singing.
    played: bool = False


@dataclass
class _Reader:
    video: bool
    names: list[str] = field(default_factory=list)
    loose: list[str] = field(default_factory=list)
    variants: set[str] = field(default_factory=set)
    language: str = ""
    cover: bool = False

    def remark(self, text: str) -> bool:
        """Takes in what a bracket or a trailing part says; False when it is a name."""
        text = text.strip()
        if not text or not fold(text):
            return True
        if _LENGTH_NAME.search(text):
            return False  # other words, not only another cut
        if _SUBTITLE_LIST.match(text):
            return True
        tag = language_tag(text)
        if tag:
            self.language = self.language or tag
        found = variants_in(text)
        self.variants |= found
        kind, _variant = _phrase_kind(text)
        if kind == "cover":
            self.cover = True
        return bool(tag or found or kind != "text" or _SOFT.search(text))

    def name(self, text: str) -> None:
        text = text.strip(" -|/:,.!~*_\"'") or text.strip()
        text = _drop_symbols(text)
        if not fold(text):
            return
        self.names.append(text)
        native, latin = split_scripts(text)
        if native:
            (self.names if self.video else self.loose).extend((native, latin))


def _drop_symbols(text: str) -> str:
    text = "".join(" " if unicodedata.category(ch) == "So" else ch for ch in text)
    return re.sub(r"\s+", " ", text).strip()


def _trim_tail(reader: _Reader, text: str) -> str:
    """ "Song Official MV", "Song live": trailing remarks without brackets."""
    for _ in range(4):
        words = text.split(" ")
        for n in (3, 2, 1):
            if len(words) <= n or words[-1].isdigit():
                continue
            tail = " ".join(words[-n:])
            kind, _variant = _phrase_kind(tail)
            sure = n == 1 or _fold_spaced(tail) in _TAIL_PHRASES
            if kind in ("tag", "variant") and sure and reader.remark(tail):
                text = " ".join(words[:-n]).strip(" -|/")
                break
        else:
            return text
    return text


_TAIL_PHRASES = frozenset(
    w for words in _VARIANT_WORDS.values() for w in words if " " in w
) | {
    "official music video",
    "official video",
    "official audio",
    "official mv",
    "official lyric video",
    "music video",
    "lyric video",
    "lyrics video",
    "performance video",
    "color coded lyrics",
    "full song",
    "full version",
}


@lru_cache(maxsize=4096)
def read_title(title: str, *, video: bool = False, album: str = "") -> TitleNames:
    """What a title can be called. ``video`` is for uploads, whose titles also hold
    the artist and remarks in any order: every part then counts as a name."""
    reader = _Reader(video)
    text = _SITE_SUFFIX.sub("", nfkc(title).replace("\u3000", " ")).strip()
    whole = text
    quoted: list[str] = []
    extra: list[str] = []

    dashed = _DASHED.search(text)
    if dashed and reader.remark(dashed.group(1)):
        text = text[: dashed.start()]
    for _ in range(6):
        m = _ENCLOSED.search(text)
        if m is None:
            break
        content = next((g for g in m.groups() if g is not None), "").strip()
        mark = m.group(0)[0]
        before, after = text[: m.start()], text[m.end() :]
        is_quote = mark in _QUOTE_MARKS
        if is_quote and not video and mark in "'\"“‘" and (before.strip() or after):
            text = f"{before}{content}{after}"  # quotes inside an ordinary title
            continue
        if is_quote and (_ENCLOSED.search(content) or not reader.remark(content)):
            quoted.append(content)
        elif is_quote or reader.remark(content):
            pass
        elif _other_script(before.strip() or after.strip(), content):
            extra.append(content)  # "Through the Night(밤편지)"
        elif video:
            extra.append(content)
        else:
            # "(I Can't Get No) Satisfaction": part of the name, though often left out.
            joined = re.sub(r"\s+", " ", f"{before} {content} {after}").strip()
            reader.loose.append(_drop_remarks(f"{before} {after}"))
            text = joined
            continue
        # A border on both sides, so what stood around it is not read as one name.
        text = f"{before} | {after}" if is_quote or video else f"{before} {after}"
    text = re.sub(r"\s+", " ", text).strip()

    for q in quoted:
        inner = read_title(q) if _ENCLOSED.search(q) else None
        for name in inner.names if inner else (q,):
            reader.name(name)
        if inner:
            reader.variants |= inner.variants
            reader.language = reader.language or inner.language
    feat = re.search(r"\s\b(?:feat\.?|ft\.?|featuring)\s+.+$", text, re.IGNORECASE)
    if feat:
        text = text[: feat.start()]
    bars = [p for p in _BAR.split(text) if p and p.strip()]
    dash = _LOOSE_DASH if video else _DASH
    pieces = [p for bar in bars for p in dash.split(bar) if p.strip(" -|")]
    if video:
        pieces = [q for p in pieces for q in _SPLIT.split(p) if q and q.strip()]
        for p in pieces:
            p = _trim_tail(reader, p.strip())
            if not reader.remark(p):
                reader.name(p)
    elif pieces:
        first = _trim_tail(reader, pieces[0].strip())
        rest = [p.strip() for p in pieces[1:]]
        kept = [p for p in rest if not reader.remark(p)]
        same = [
            p
            for p in kept
            if _other_script(first, p) or fold_title(p) == fold_title(first)
        ]
        if len(same) == len(kept):
            reader.name(first)  # "原名 - Name", or nothing but remarks after it
            for p in same:
                reader.name(p)
        else:
            reader.name(" - ".join([first, *kept]))
            for p in same:
                reader.loose.append(p)
    for e in extra:
        reader.name(e)
    for n in list(reader.names):
        parts = [p for p in _WAVE.split(n) if fold(p)]
        if len(parts) > 1:  # 真夜中のドア〜stay with me
            reader.loose.append(parts[0])
    if album and _LIVE_PLACE.search(album) and not video:
        reader.variants.add("live")
    if not reader.names and fold(whole):
        reader.names.append(whole)
    names = tuple(dict.fromkeys(reader.names))
    full = frozenset(fold_title(n) for n in names) - {""}
    return TitleNames(
        names=names,
        full=full,
        loose=frozenset(fold_title(n) for n in reader.loose) - full - {""},
        variants=frozenset(reader.variants),
        language=reader.language,
        cover=reader.cover
        or bool(re.search(r"\bcover(?:ed)?\b|翻唱|歌ってみた", whole, re.I)),
        played=bool(_PLAYED.search(whole)),
    )


def _drop_remarks(text: str) -> str:
    reader = _Reader(False)
    out = _ENCLOSED.sub(
        lambda m: (
            " "
            if reader.remark(next((g for g in m.groups() if g is not None), ""))
            else m.group(0)
        ),
        text,
    )
    return re.sub(r"\s+", " ", out).strip()


# ---------------------------------------------------------------------------
# Artists
# ---------------------------------------------------------------------------


def _spaced(text: str) -> str:
    """Folded words with single spaces around each, for whole word searches."""
    text = "".join(
        ch
        for ch in unicodedata.normalize("NFD", nfkc(text).casefold())
        if unicodedata.category(ch) != "Mn" or not ch.isascii() and _native(ch)
    )
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"(?<=\w)[.'\N{RIGHT SINGLE QUOTATION MARK}](?=\w)", "", text)
    words = re.findall(r"[^\W_]+", text)
    return f" {' '.join(words)} " if words else ""


@lru_cache(maxsize=4096)
def read_artist(artist: str) -> frozenset[str]:
    """Spaced, folded names of everyone credited, in every script given."""
    text = nfkc(artist)
    if not text:
        return frozenset()
    names: set[str] = set()

    def add(name: str) -> None:
        name = clean_artist(name)[0]
        spaced = _spaced(name)
        if not spaced:
            return
        names.add(spaced)
        if spaced.startswith(" the ") and len(spaced) > 8:
            names.add(spaced[4:])
        native, latin = split_scripts(name)
        if native:
            names.add(_spaced(native))
            names.add(_spaced(latin))

    add(re.sub(r"[()\[\]]", " ", text))
    outside = _ENCLOSED.sub(" ", text)
    for m in _ENCLOSED.finditer(text):
        for name in split_artists(next((g for g in m.groups() if g), "")):
            add(re.sub(r"^(?:feat|ft)\.?\s+", "", name, flags=re.IGNORECASE))
    for name in [*split_artists(outside), *_DASH.split(outside)]:
        add(name)
    return frozenset(n for n in names if n.strip())


def _same_name(a: str, b: str) -> bool:
    if a == b or a.replace(" ", "") == b.replace(" ", ""):
        return True
    if sorted(a.split()) == sorted(b.split()):
        return True  # "Chan, Eason"
    short, long = sorted((a, b), key=len)
    core = short.strip()
    if any(_native(ch) for ch in core):
        return len(core) >= 2 and fold(core) in fold(long)
    # A whole run of words, as "Boney M" in "Majestic x Boney M"; two letters
    # are too few for that ("IU", "V").
    return len(core) >= 3 and short in long


def names_meet(a: frozenset[str], b: frozenset[str]) -> bool:
    folded = {fold(x) for x in a}
    return any(fold(y) in folded for y in b) or any(
        _same_name(x, y) for x in a for y in b
    )


def named_in(names: frozenset[str], text: str) -> bool:
    """Whether one of the names stands in a video's title or channel."""
    spaced = _spaced(text)
    squashed = fold(text)
    for name in names:
        core = name.strip()
        if any(_native(ch) for ch in core):
            if len(core) >= 2 and fold(core) in squashed:
                return True
        elif len(core) >= 2 and name in spaced:
            return True
        elif len(core) >= 6 and core.replace(" ", "") in squashed:
            return True  # "TaylorSwiftVEVO"
    return False


__all__ = [
    "TitleNames",
    "fold_title",
    "language_tag",
    "named_in",
    "names_meet",
    "read_artist",
    "read_title",
    "split_scripts",
    "variants_in",
]
