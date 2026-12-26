"""Cleaning song titles and artists the way players and video sites report them.

YouTube and Bilibili titles carry tags ("(Official Video)", "【中字】",
"_哔哩哔哩_bilibili"), put the artist in the title ("Queen - Bohemian
Rhapsody", "周杰伦《晴天》") and report a channel or uploader as the artist.
``clean_song`` turns that into the title and artist a lyrics site knows,
plus hints about the version (live, sped up...) that must match too.

``fold`` makes two spellings comparable: width, case, punctuation and
Simplified or Traditional Chinese no longer matter.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

#: Version hints that must match on both sides (match.py).
VARIANTS = (
    "live",
    "acoustic",
    "remix",
    "instrumental",
    "sped up",
    "slowed",
    "nightcore",
)

# Bracketed or trailing words that only describe the upload. Checked on
# folded text (lower case, spaces kept).
_TAG_WORDS = (
    "official music video",
    "official video",
    "official audio",
    "official lyric video",
    "official lyrics video",
    "official mv",
    "official visualizer",
    "official visualiser",
    "official",
    "lyric video",
    "lyrics video",
    "lyrics",
    "lyric",
    "with lyrics",
    "audio",
    "video",
    "music video",
    "mv",
    "m/v",
    "pv",
    "hd",
    "hq",
    "4k",
    "8k",
    "1080p",
    "720p",
    "60fps",
    "visualizer",
    "visualiser",
    "full version",
    "full song",
    "color coded lyrics",
    "eng sub",
    "english sub",
    "engsub",
    "romanized",
    "romanization",
    "explicit",
    "clean",
    "radio edit",
    "single version",
    "album version",
    "extended",
    "extended version",
    "remastered",
    "remaster",
    "hi-res",
    "hi res",
    "dolby atmos",
    "spatial audio",
    "topic",
    "完整版",
    "高音质",
    "高音質",
    "无损",
    "無損",
    "无损音质",
    "無損音質",
    "中字",
    "中文字幕",
    "字幕",
    "歌词",
    "歌詞",
    "动态歌词",
    "動態歌詞",
    "歌词版",
    "歌詞版",
    "官方mv",
    "官方",
    "公式",
    "videoclip oficial",
    "video oficial",
    "clip officiel",
    "clipe oficial",
    "resmi video",
    "официальный клип",
    "официальный видеоклип",
    "премьера клипа",
    "حصريا",
    "فيديو كليب",
    "官方版",
    "首播",
    "中日字幕",
    "中英字幕",
    "双语字幕",
    "雙語字幕",
    "高清",
    "超清",
    "蓝光",
    "藍光",
    "音乐",
    "音樂",
    "mv版",
    "正式版",
    "完整版mv",
    "lyrics/歌词",
    "pinyin",
    "拼音",
)
_VARIANT_WORDS = {
    "live": (
        "live",
        "live at",
        "live from",
        "live in",
        "live version",
        "live performance",
        "现场",
        "現場",
        "演唱会",
        "演唱會",
        "concert",
        "ライブ",
        "live ver",
        "en vivo",
        "ao vivo",
        "en directo",
        "dal vivo",
    ),
    "acoustic": (
        "acoustic",
        "acoustic version",
        "unplugged",
        "不插电",
        "不插電",
        "アコースティック",
    ),
    "remix": ("remix", "rmx", "remixed"),
    "instrumental": (
        "instrumental",
        "inst",
        "inst.",
        "off vocal",
        "伴奏",
        "karaoke",
        "纯音乐",
        "純音樂",
        "カラオケ",
        "minus one",
        "mr",
    ),
    "sped up": ("sped up", "speed up", "sped-up", "加速版", "加速"),
    "slowed": (
        "slowed",
        "slowed + reverb",
        "slowed and reverb",
        "slowed reverb",
        "降速",
        "慢速版",
    ),
    "nightcore": ("nightcore",),
}
_COVER_WORDS = (
    "cover",
    "covered by",
    "翻唱",
    "翻自",
    "カバー",
    "歌ってみた",
    "cover by",
)
_NON_SONG = re.compile(
    r"\b(?:vlog|tutorial|lecture|podcast|episode|ep\.\s*\d|reaction|review|gameplay"
    r"|walkthrough|trailer|unboxing|interview|documentary|news|livestream|live stream"
    r"|radio|24/7|full album|playlist|compilation|hours?|study with me|asmr|lesson"
    r"|how to|explained|analysis)\b"
    r"|(?<!re)\bmix\b|合集|歌单|歌單|教程|直播|解说|解說|开箱|開箱|测评|評測|评测|串烧|串燒|小时|小時",
    re.IGNORECASE,
)
_SITE_SUFFIX = re.compile(
    r"(?:[\s_\-|]*哔哩哔哩[\s_]*bilibili|[\s_]*_bilibili|\s*[-|]\s*youtube(?:\s+music)?)\s*$",
    re.IGNORECASE,
)
_BRACKETS = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]|【([^【】]*)】|〔([^〔〕]*)〕")
_QUOTES = re.compile(
    r"《([^《》]+)》|「([^「」]+)」|『([^『』]+)』|〈([^〈〉]+)〉"
    r"|(?:^|(?<=\s))['‘]([^'‘’]{1,80})['’](?=\s|$)"
    r"|(?:^|(?<=\s))[\"“]([^\"“”]{1,80})[\"”](?=\s|$)"
)
_FEAT = re.compile(r"\s*\b(?:feat\.?|ft\.?|featuring)\s+(.+)$", re.IGNORECASE)
_DASH = re.compile(
    r"\s+[-_\N{HYPHEN}\N{NON-BREAKING HYPHEN}\N{EN DASH}\N{EM DASH}~]\s+"
)
_BAR = re.compile(r"\s*[|｜]\s*")
_ARTIST_SPLIT = re.compile(
    r"\s*(?:,|&|、|/|;|\+|×|\bx\b|\bfeat\.?|\bft\.?|\bfeaturing\b|\bwith\b|\band\b|和|与|與)\s*",
    re.IGNORECASE,
)
#: Indian labels name the film a song is from: (From "Baaghi 2").
_FROM_FILM = re.compile(r"\(from\s+[\"\N{LEFT DOUBLE QUOTATION MARK}]", re.IGNORECASE)
_CHANNEL_MARKS = re.compile(
    r"(?:\s*-\s*topic|vevo|\s*official(?:\s+(?:youtube\s+)?channel)?|\s*官方(?:频道|頻道)?"
    r"|\s*music\s+official)\s*$",
    re.IGNORECASE,
)
_EDGE_PUNCT = " -|:.,!~*" + "".join(map(chr, (0x2013, 0x2014, 0xB7)))
_ADVERT_TITLES = {"advertisement", "advert", "ad", "spotify", "广告", "廣告", "広告"}


@lru_cache(maxsize=2)
def _converter(config: str):
    try:
        from opencc import OpenCC  # noqa: PLC0415

        return OpenCC(config)
    except Exception:  # noqa: BLE001 - Chinese folding is best effort
        return None


@lru_cache(maxsize=4096)
def to_simplified(text: str) -> str:
    conv = _converter("t2s")
    return conv.convert(text) if conv and has_han(text) else text


@lru_cache(maxsize=4096)
def to_traditional(text: str) -> str:
    conv = _converter("s2t")
    return conv.convert(text) if conv and has_han(text) else text


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").strip()


def has_han(text: str) -> bool:
    return any("一" <= ch <= "鿿" or "㐀" <= ch <= "䶿" for ch in text or "")


def has_kana(text: str) -> bool:
    return any("぀" <= ch <= "ヿ" or "ㇰ" <= ch <= "ㇿ" for ch in text or "")


def has_hangul(text: str) -> bool:
    return any(
        "가" <= ch <= "힯" or "ᄀ" <= ch <= "ᇿ" or "㄰" <= ch <= "㆏" for ch in text or ""
    )


def is_latin(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    return bool(letters) and all(ord(ch) < 0x250 for ch in letters)


@lru_cache(maxsize=8192)
def fold(text: str) -> str:
    """Comparable form: NFKC, case folded, Simplified Chinese, letters and digits."""
    text = to_simplified(nfkc(text).casefold())
    return "".join(ch for ch in text if unicodedata.category(ch)[0] in ("L", "N"))


def _fold_spaced(text: str) -> str:
    """Lower case with single spaces, for matching tag phrases."""
    text = nfkc(text).casefold()
    text = re.sub(r"[\s_]+", " ", text)
    return text.strip(_EDGE_PUNCT)


def script_lang(text: str) -> str:
    """A ``lang`` for the buddy's fonts (ja, ko, zh-Hans, zh-Hant, ar, he, th, hi)."""
    if not text:
        return ""
    if has_kana(text):
        return "ja"
    if has_hangul(text):
        return "ko"
    if has_han(text):
        han = "".join(ch for ch in text if has_han(ch))
        trad = sum(1 for a, b in zip(han, to_simplified(han)) if a != b)
        simp = sum(1 for a, b in zip(han, to_traditional(han)) if a != b)
        return "zh-Hant" if trad > simp else "zh-Hans"
    for lo, hi, lang in (
        ("؀", "ۿ", "ar"),
        ("֐", "׿", "he"),
        ("฀", "๿", "th"),
        ("ऀ", "ॿ", "hi"),
    ):
        if any(lo <= ch <= hi for ch in text):
            return lang
    return ""


def _phrase_kind(content: str) -> tuple[str, Optional[str]]:
    """What a bracketed or trailing phrase is, and its variant.

    The kind is 'tag', 'variant', 'cover', 'feat' or 'text'.
    """
    low = _fold_spaced(content)
    if not low:
        return "tag", None
    if re.match(r"^(?:feat\.?|ft\.?|featuring)\s", low):
        return "feat", None
    for variant, words in _VARIANT_WORDS.items():
        for w in words:
            if (
                low == w
                or re.search(rf"(?:^|[\s(\-]){re.escape(w)}(?:$|[\s)\-,])", low)
                or (not is_latin(w) and w in low)
            ):
                return "variant", variant
    if any(
        low == w or (not is_latin(w) and w in low) for w in _COVER_WORDS
    ) or re.search(r"\bcover\b", low):
        return "cover", None
    words = re.split(r"\s*[/,+&|]\s*|\s+", low)
    remastered = "remastered" if re.search(r"\bremaster(?:ed)?\b", low) else None
    if low in _TAG_WORDS or all(w in _TAG_WORDS or w.isdigit() for w in words if w):
        return "tag", remastered
    if low in _TAG_WORDS or all(w in _TAG_WORDS or w.isdigit() for w in words if w):
        return "tag", None
    if any(t in low for t in _TAG_WORDS if not is_latin(t) and len(t) >= 2):
        return "tag", None
    if (
        re.search(
            r"\b(?:official|lyrics?|audio|video|remaster(?:ed)?|mv|visuali[sz]er)\b",
            low,
        )
        and len(low) <= 40
    ):
        if re.search(r"\bremaster(?:ed)?\b", low):
            return "tag", "remastered"
        return "tag", None
    return "text", None


def _is_alias(text: str, m: re.Match[str], content: str) -> bool:
    """A name repeated in another script, as in "IU(아이유)" or "BTS (방탄소년단)"."""
    content = content.strip()
    if not content or len(content) > 20 or m.group(0)[0] != "(":
        return False
    before = text[: m.start()].rstrip()
    word = before.split(" ")[-1] if before else ""
    if not word:
        return False
    cjk = has_han(content) or has_kana(content) or has_hangul(content)
    return (cjk and is_latin(word)) or (is_latin(content) and not is_latin(word))


@dataclass
class CleanSong:
    title: str
    artist: str
    artists: list[str] = field(default_factory=list)
    #: The artist was a channel or uploader, not the singer: match by title and length.
    artist_from_uploader: bool = False
    variants: frozenset[str] = frozenset()
    #: Something says this is a song (tags, quotes, "Artist - Title", a Topic channel).
    song_evidence: bool = False
    #: Something says it is not (vlog, podcast, playlist, hours...).
    non_song: bool = False
    cover: bool = False
    hints: frozenset[str] = frozenset()


def clean_artist(artist: str) -> tuple[str, bool]:
    """(cleaned name, whether it carried channel marks such as VEVO or - Topic)."""
    text = nfkc(artist)
    marked = False
    for _ in range(3):
        new = _CHANNEL_MARKS.sub("", text).strip(" -|")
        if new == text:
            break
        marked = True
        text = new
    if marked and " " not in text and re.search(r"[a-z][A-Z]", text):
        text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    return text.strip(), marked


def split_artists(artist: str) -> list[str]:
    parts = [p.strip() for p in _ARTIST_SPLIT.split(nfkc(artist)) if p and p.strip()]
    return parts or ([artist.strip()] if artist.strip() else [])


def clean_song(
    title: str,
    artist: str = "",
    *,
    site: str = "",
    album: str = "",
) -> CleanSong:
    """The title and artist to look up, from what a player reports.

    ``site`` is "youtube", "bilibili", "youtube_music", "browser" (a browser
    tab of unknown site) or "" (a music app such as Spotify).
    """
    text = nfkc(title)
    text = _SITE_SUFFIX.sub("", text).strip()
    variants: set[str] = set()
    hints: set[str] = set()
    feats: list[str] = []
    evidence = site == "youtube_music"
    cover = False
    bracket_names: list[str] = []

    def apply(kind: str, variant: Optional[str], content: str) -> bool:
        nonlocal evidence, cover
        if kind == "variant" and variant:
            variants.add(variant)
            hints.add(variant)
            evidence = True
            return True
        if kind == "cover":
            cover = True
            hints.add("cover")
            evidence = True
            return True
        if kind == "feat":
            m = _FEAT.match(" " + content.strip())
            if m:
                feats.extend(split_artists(m.group(1)))
            evidence = True
            return True
        if kind == "tag":
            low = _fold_spaced(content)
            if variant:
                hints.add(variant)
            if "mv" in low.split() or "mv" in low or "m/v" in low:
                hints.add("mv")
            if low and low not in ("hd", "hq", "4k", "1080p", "720p"):
                evidence = True
            return True
        return False

    # Bracketed tags: (Official Video), [Lyrics], 【中字】, (Live at X), (feat. X).
    def strip_brackets(value: str) -> str:
        def repl(m: re.Match[str]) -> str:
            content = next(g for g in m.groups() if g is not None)
            is_lenticular = m.group(0).startswith("【") or m.group(0).startswith("〔")
            kind, variant = _phrase_kind(content)
            if apply(kind, variant, content):
                return " "
            if _is_alias(value, m, content):
                return " "
            if is_lenticular:
                bracket_names.append(content.strip())
                return " "
            return m.group(0)

        for _ in range(3):
            new = _BRACKETS.sub(repl, value)
            if new == value:
                break
            value = new
        return re.sub(r"\s+", " ", value).strip()

    text = strip_brackets(text)

    # Title quotes: 周杰伦《晴天》MV -> title 晴天, artist 周杰伦.
    title_artist = ""
    m = _QUOTES.search(text)
    if m:
        quoted = next(g for g in m.groups() if g is not None).strip()
        before = text[: m.start()].strip(" -|:：")
        after = text[m.end() :].strip()
        if after:
            kind, variant = _phrase_kind(after)
            apply(kind, variant, after)
        if before:
            kind, variant = _phrase_kind(before)
            if not apply(kind, variant, before) and len(before) <= 40:
                title_artist = before
        text = quoted
        evidence = True

    # feat. outside brackets.
    fm = _FEAT.search(text)
    if fm:
        feats.extend(split_artists(fm.group(1)))
        text = text[: fm.start()].strip()
        evidence = True

    # Tags without brackets: "Song MV", "Song Official Video", "MV Song".
    for _ in range(4):
        parts = text.rsplit(" ", 1)
        if len(parts) == 2:
            kind, variant = _phrase_kind(parts[1])
            if kind in ("tag", "variant", "cover") and parts[0].strip():
                apply(kind, variant, parts[1])
                text = parts[0].strip(" -|")
                continue
        for n in (3, 2):
            words = text.split(" ")
            if len(words) > n:
                tail = " ".join(words[-n:])
                kind, variant = _phrase_kind(tail)
                if kind in ("tag", "variant") and _fold_spaced(
                    tail
                ) in _TAG_WORDS + tuple(
                    w for ws in _VARIANT_WORDS.values() for w in ws
                ):
                    apply(kind, variant, tail)
                    text = " ".join(words[:-n]).strip(" -|")
                    break
        else:
            break
    words = text.split(" ", 1)
    if len(words) == 2:
        kind, variant = _phrase_kind(words[0])
        if kind == "tag" and _fold_spaced(words[0]) in ("mv", "m/v", "pv", "官方mv"):
            apply(kind, variant, words[0])
            text = words[1]

    clean_name, channel_marked = clean_artist(artist)
    if channel_marked or _FROM_FILM.search(title):
        evidence = True

    # "Artist - Title" (or "Title | tags").
    # "Title | channel | tags": the first part that is not a tag is the title.
    bars = [p.strip() for p in _BAR.split(text) if p.strip()]
    if len(bars) >= 2:
        for p in bars:
            kind, variant = _phrase_kind(p)
            if not apply(kind, variant, p):
                text = p
                break
    pieces = [p.strip() for p in _DASH.split(text) if p.strip()]
    if len(pieces) >= 2:
        rest_kinds = [_phrase_kind(p) for p in pieces[1:]]
        if all(k in ("tag", "variant", "cover", "feat") for k, _ in rest_kinds):
            for p, (k, v) in zip(pieces[1:], rest_kinds):
                apply(k, v, p)
            text = pieces[0]
        else:
            left, right = pieces[0], " - ".join(pieces[1:])
            video = site in ("youtube", "bilibili", "browser")
            left_is_artist = (
                clean_name
                and fold(left)
                and (
                    fold(left) == fold(clean_name)
                    or any(fold(a) == fold(left) for a in split_artists(clean_name))
                )
            )
            right_kind = _phrase_kind(right)
            if right_kind[0] in ("tag", "variant", "cover"):
                apply(right_kind[0], right_kind[1], right)
                text = left
            elif video or left_is_artist or channel_marked:
                title_artist = title_artist or left
                text = right
                evidence = True
            # A music app's "Song - Remastered 2011" style was handled above; other
            # dashes are part of the title.
    text = strip_brackets(text).strip(" -|:：~")

    # Who sings it.
    from_uploader = False
    if title_artist:
        name, _ = clean_artist(title_artist)
        final_artist = name
    elif site == "bilibili":
        name = next((b for b in bracket_names if _phrase_kind(b)[0] == "text"), "")
        final_artist = clean_artist(name)[0] if name and len(name) <= 20 else ""
        from_uploader = not final_artist
    else:
        final_artist = clean_name
        if site in ("youtube", "browser") and not channel_marked:
            from_uploader = True
    if cover and not title_artist:
        from_uploader = True
        if site in ("bilibili", "youtube", "browser"):
            final_artist = ""
    if from_uploader and site == "bilibili":
        final_artist = ""

    artists = split_artists(final_artist)
    for f in feats:
        if f and f not in artists:
            artists.append(f)
    low_title = nfkc(title)
    non_song = bool(_NON_SONG.search(low_title))
    if album and any(
        w in _fold_spaced(album)
        for w in ("live", "演唱会", "演唱會", "concert", "现场", "現場")
    ):
        variants.add("live")
    return CleanSong(
        title=text.strip(),
        artist=final_artist.strip(),
        artists=artists,
        artist_from_uploader=from_uploader,
        variants=frozenset(variants),
        song_evidence=evidence,
        non_song=non_song,
        cover=cover,
        hints=frozenset(hints),
    )


def is_advert(title: str, artist: str) -> bool:
    return not (artist or "").strip() and _fold_spaced(title) in _ADVERT_TITLES


def other_script(text: str) -> str:
    """The same Chinese text in the other script ("" without Han or a converter)."""
    if not has_han(text):
        return ""
    simp = to_simplified(text)
    if simp != text:
        return simp
    trad = to_traditional(text)
    return trad if trad != text else ""


__all__ = [
    "CleanSong",
    "VARIANTS",
    "clean_artist",
    "clean_song",
    "fold",
    "has_han",
    "is_advert",
    "nfkc",
    "other_script",
    "script_lang",
    "split_artists",
    "to_simplified",
    "to_traditional",
]
