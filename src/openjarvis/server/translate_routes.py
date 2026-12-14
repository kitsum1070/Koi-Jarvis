"""Translation for the dashboard and the desktop buddy.

Two routes, both backed by Google Translate's public endpoints (no key):

* ``POST /v1/translate/lookup`` looks up a word or a short phrase: the
  translation, the source pronunciation, dictionary meanings by part of
  speech, English definitions and example sentences. Chinese comes without
  pinyin, and ``zh-HK`` gets Hong Kong wording (see ``chinese_script``).
* ``POST /v1/translate/text`` translates a whole reply written in Markdown.
  Code, maths and link targets are kept as they are, and list markers,
  headings and bold or italic text survive.

Text the user picks is sent to Google; nothing else is. Results are cached in
memory so looking up the same word again costs no request.

Like every ``/v1/`` route these sit behind the API key middleware, and they
only accept ``application/json`` bodies, which a page on another site cannot
send without a CORS preflight.
"""

from __future__ import annotations

import html
import logging
import re
from collections import OrderedDict
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from openjarvis.server.chinese_script import finish, google_target, is_chinese
from openjarvis.server.client_contract import (
    TRANSLATE_DEFAULT_TARGET,
    TRANSLATE_MAX_LOOKUP_CHARS,
    TRANSLATE_MAX_TEXT_CHARS,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/translate", tags=["translate"])

DICT_URL = "https://clients5.google.com/translate_a/single"
SINGLE_URL = "https://translate.googleapis.com/translate_a/single"
BATCH_URL = "https://translate.googleapis.com/translate_a/t"

#: Longest text the lookup route takes; longer text goes to ``/text``.
MAX_LOOKUP_CHARS = TRANSLATE_MAX_LOOKUP_CHARS
#: Longest reply the text route takes.
MAX_TEXT_CHARS = TRANSLATE_MAX_TEXT_CHARS
#: Dictionary meanings are only asked for up to this length, and not for sentences.
DICT_MAX_CHARS = 60
#: Characters per batch request; Google refuses much larger bodies.
BATCH_CHARS = 4_000
#: Segments asked for again one at a time when a batch left them empty.
MAX_RETRIES = 8
CACHE_SIZE = 512
TIMEOUT_S = 10.0

LANG_PATTERN = r"^(auto|[A-Za-z]{2,3}(-[A-Za-z0-9]{2,4})?)$"

#: Set by tests to answer without the network.
_transport: Optional[httpx.AsyncBaseTransport] = None
_cache: "OrderedDict[tuple, dict]" = OrderedDict()


class LookupRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_LOOKUP_CHARS)
    target: str = Field(TRANSLATE_DEFAULT_TARGET, pattern=LANG_PATTERN)
    source: str = Field("auto", pattern=LANG_PATTERN)
    #: Used instead when the text is already in the target language.
    fallback: str = Field("en", pattern=LANG_PATTERN)


class TextRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_TEXT_CHARS)
    target: str = Field(TRANSLATE_DEFAULT_TARGET, pattern=LANG_PATTERN)
    fallback: str = Field("en", pattern=LANG_PATTERN)


class TranslateUnavailable(Exception):
    """Google could not be reached or sent something unusable."""


def _require_json(request: Request) -> None:
    content_type = request.headers.get("content-type", "")
    if content_type.split(";")[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="Send a JSON body.")


def family(lang: str) -> str:
    """Language family, so zh-TW, zh-CN and yue all count as Chinese."""
    base = (lang or "").split("-")[0].lower()
    return "zh" if base in {"zh", "yue"} else base


def _cache_get(key: tuple) -> Optional[dict]:
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
    return hit


def _cache_put(key: tuple, value: dict) -> None:
    _cache[key] = value
    if len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT_S, transport=_transport)


# ---------------------------------------------------------------------------
# Lookup
# ---------------------------------------------------------------------------

_TAG = re.compile(r"<[^>]+>")


def _strip_tags(text: str) -> str:
    return html.unescape(_TAG.sub("", text or ""))


def _clean(value: Any) -> str:
    return value if isinstance(value, str) and value != "null" else ""


def _wants_dictionary(text: str) -> bool:
    return len(text) <= DICT_MAX_CHARS and not re.search(r"[.!?。！？]\s*\S", text)


def parse_lookup(data: dict, text: str) -> dict:
    """Turns Google's dictionary reply into the shape the clients show."""
    sentences = data.get("sentences") or []
    translation = "".join(
        s["trans"] for s in sentences if isinstance(s.get("trans"), str)
    )
    if not translation.strip():
        raise TranslateUnavailable("Google sent no translation.")
    roman = next((s for s in sentences if "translit" in s or "src_translit" in s), {})
    meanings = []
    for d in (data.get("dict") or [])[:4]:
        entries = d.get("entry") or [{"word": w} for w in d.get("terms") or []]
        terms = [
            {
                "word": e.get("word", ""),
                "back": list(e.get("reverse_translation") or [])[:4],
            }
            for e in entries[:6]
            if e.get("word")
        ]
        if terms:
            meanings.append({"pos": d.get("pos", ""), "terms": terms})
    definitions = []
    for d in (data.get("definitions") or [])[:3]:
        entries = [
            {"gloss": e.get("gloss", ""), "example": _strip_tags(e.get("example", ""))}
            for e in (d.get("entry") or [])[:2]
            if e.get("gloss")
        ]
        if entries:
            definitions.append({"pos": d.get("pos", ""), "entries": entries})
    examples = [
        _strip_tags(e.get("text", ""))
        for e in ((data.get("examples") or {}).get("example") or [])[:2]
        if e.get("text")
    ]
    return {
        "text": text,
        "translation": translation,
        "source": data.get("src") or "",
        "translit": _clean(roman.get("translit")),
        "src_translit": _clean(roman.get("src_translit")),
        "meanings": meanings,
        "definitions": definitions,
        "examples": examples,
    }


async def _google_lookup(text: str, source: str, target: str) -> dict:
    params: list[tuple[str, str]] = [
        ("client", "dict-chrome-ex"),
        ("sl", source),
        ("tl", target),
        ("dj", "1"),
        ("q", text),
    ]
    kinds = ["t", "rm", "bd", "md", "ex"] if _wants_dictionary(text) else ["t", "rm"]
    params += [("dt", k) for k in kinds]
    async with _client() as client:
        try:
            res = await client.get(DICT_URL, params=params)
            res.raise_for_status()
            return parse_lookup(res.json(), text)
        except (httpx.HTTPError, ValueError, TranslateUnavailable) as exc:
            logger.info("Dictionary lookup failed, trying plain translation: %s", exc)
        # The plain endpoint: translation and romanisation only.
        try:
            res = await client.get(
                SINGLE_URL,
                params=[
                    ("client", "gtx"),
                    ("sl", source),
                    ("tl", target),
                    ("dj", "1"),
                    ("dt", "t"),
                    ("dt", "rm"),
                    ("q", text),
                ],
            )
            res.raise_for_status()
            return parse_lookup(res.json(), text)
        except (httpx.HTTPError, ValueError) as exc:
            raise TranslateUnavailable(str(exc)) from exc


async def lookup(
    text: str, target: str, source: str = "auto", fallback: str = "en"
) -> dict:
    """Looks up ``text``; text already in ``target`` goes to ``fallback``."""
    text = text.strip()
    key = ("lookup", text, target, source, fallback)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    result = await _google_lookup(text, source, google_target(target))
    result["switched"] = False
    if (
        fallback
        and family(result["source"]) == family(target)
        and family(fallback) != family(target)
    ):
        result = await _google_lookup(text, source, google_target(fallback))
        target = fallback
        result["switched"] = True
    result["target"] = target
    _finish_lookup(result)
    _cache_put(key, result)
    return result


def _finish_lookup(result: dict) -> None:
    """Chinese in the asked-for script and wording, and no pinyin."""
    target = result["target"]
    result["translation"] = finish(result["translation"], target)
    for meaning in result["meanings"]:
        # Taiwan and Hong Kong words can meet (軟體 and 軟件): list each once.
        terms: dict[str, dict] = {}
        for term in meaning["terms"]:
            word = finish(term["word"], target)
            if word in terms:
                merged = terms[word]["back"] + term["back"]
                terms[word]["back"] = list(dict.fromkeys(merged))[:4]
            else:
                terms[word] = {**term, "word": word}
        meaning["terms"] = list(terms.values())
    # Romanisation of Chinese is Mandarin pinyin, which Hong Kong readers do not use.
    if is_chinese(target):
        result["translit"] = ""
    if is_chinese(result["source"]):
        result["src_translit"] = ""


# ---------------------------------------------------------------------------
# Markdown text
# ---------------------------------------------------------------------------

_FENCE = re.compile(r"^\s*(```|~~~)")
_MATH_FENCE = re.compile(r"^\s*\$\$\s*$")
_PREFIX = re.compile(
    r"^(\s*(?:>\s*)*(?:#{1,6}\s+|[-*+]\s+(?:\[[ xX]\]\s+)?|\d{1,3}[.)]\s+)?)(.*?)(\s*)$"
)
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_HR = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
# Inline pieces kept out of the translation, and the emphasis translated with them.
_INLINE = re.compile(
    r"(?P<code>`+)(?P<code_body>.+?)(?P=code)"
    r"|\$(?P<math>[^$\n]+?)\$"
    r"|!?\[(?P<link_text>[^\]]*)\]\((?P<link_url>[^)\s]+(?:\s+\"[^\"]*\")?)\)"
    r"|<(?P<autolink>https?://[^>\s]+)>"
    r"|(?P<url>https?://[^\s)<>]+)"
)
_EMPHASIS = [
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*"), "b"),
    (re.compile(r"__(?=\S)(.+?)(?<=\S)__"), "b"),
    (re.compile(r"(?<![*\w])\*(?=\S)(.+?)(?<=\S)\*(?![*\w])"), "i"),
    (re.compile(r"(?<![_\w])_(?=\S)(.+?)(?<=\S)_(?![_\w])"), "i"),
    (re.compile(r"~~(?=\S)(.+?)(?<=\S)~~"), "s"),
]
_MARK_BACK = {"b": "**", "i": "*", "s": "~~"}
_BARE_URL = re.compile(r"^https?://")
# Private-use characters that hold the place of kept pieces while the rest is unescaped.
_K_OPEN, _K_CLOSE, _L_OPEN, _L_CLOSE = "\ue000", "\ue001", "\ue002", "\ue003"
_FULL_WIDTH_PUNCT = "\uff0c\u3002\u3001\uff01\uff1f\uff1a\uff1b\uff09\u300d\u300f"


class _Segment:
    """One run of prose sent to Google, with the pieces it must not translate."""

    def __init__(self, text: str) -> None:
        self.source = text
        self.kept: list[str] = []
        self.links: list[str] = []
        self.html = self._to_html(text)

    def _keep(self, original: str) -> str:
        self.kept.append(original)
        return f"<code>{len(self.kept) - 1}</code>"

    def _to_html(self, text: str) -> str:
        out: list[str] = []
        pos = 0
        for m in _INLINE.finditer(text):
            out.append(self._emphasis(html.escape(text[pos : m.start()], quote=False)))
            if m.group("link_text") is not None and not m.group(0).startswith("!"):
                self.links.append(m.group("link_url"))
                inner = self._emphasis(html.escape(m.group("link_text"), quote=False))
                out.append(f"<a i={len(self.links) - 1}>{inner}</a>")
            else:
                out.append(self._keep(m.group(0)))
            pos = m.end()
        out.append(self._emphasis(html.escape(text[pos:], quote=False)))
        return "".join(out)

    @staticmethod
    def _emphasis(escaped: str) -> str:
        for pattern, tag in _EMPHASIS:
            escaped = pattern.sub(rf"<{tag}>\1</{tag}>", escaped)
        return escaped

    def restore(self, translated: str) -> str:
        """Turns Google's HTML back into Markdown with the kept pieces as they were."""
        # Kept pieces and link targets go back in last, so unescaping cannot touch them.
        text = re.sub(
            r"<code>\s*(\d+)\s*</code>",
            lambda m: f"{_K_OPEN}{m.group(1)}{_K_CLOSE}",
            translated,
        )
        text = re.sub(
            r"<a i=\s*(\d+)\s*>(.*?)</a\s*>",
            lambda m: f"[{m.group(2).strip()}]{_L_OPEN}{m.group(1)}{_L_CLOSE}",
            text,
            flags=re.S,
        )
        for tag, mark in _MARK_BACK.items():
            text = re.sub(
                rf"<{tag}>\s*(.*?)\s*</{tag}\s*>",
                lambda m, mark=mark: f"{mark}{m.group(1)}{mark}",
                text,
                flags=re.S,
            )
        text = html.unescape(_TAG.sub("", text))

        # Google puts a space between inline code and full-width punctuation.
        # A bare web address keeps it, or the punctuation would join the link.
        def tidy(m: re.Match) -> str:
            i = m.group(1)
            if (
                i is not None
                and int(i) < len(self.kept)
                and _BARE_URL.match(self.kept[int(i)])
            ):
                return m.group(0)
            return m.group(0).rstrip()

        text = re.sub(
            rf"(?:{_K_OPEN}(\d+){_K_CLOSE}|\*|~)\s+(?=[{_FULL_WIDTH_PUNCT}])",
            tidy,
            text,
        )

        def kept(m: re.Match) -> str:
            i = int(m.group(1))
            return self.kept[i] if i < len(self.kept) else ""

        def link(m: re.Match) -> str:
            i = int(m.group(1))
            return f"({self.links[i]})" if i < len(self.links) else ""

        text = re.sub(rf"{_K_OPEN}(\d+){_K_CLOSE}", kept, text)
        return re.sub(rf"{_L_OPEN}(\d+){_L_CLOSE}", link, text)


def split_markdown(text: str) -> tuple[list[Any], list[_Segment]]:
    """Splits a reply into lines kept as they are and prose segments to translate.

    Returns the parts in order (a string is kept, an int indexes the segments)
    and the segments themselves.
    """
    parts: list[Any] = []
    segments: list[_Segment] = []
    in_fence = False
    in_math = False

    def add(prose: str) -> None:
        if not _LETTER.search(prose):
            parts.append(prose)
            return
        segments.append(_Segment(prose))
        parts.append(len(segments) - 1)

    for line in text.split("\n"):
        if _FENCE.match(line):
            in_fence = not in_fence
            parts.append(line + "\n")
            continue
        if _MATH_FENCE.match(line):
            in_math = not in_math
            parts.append(line + "\n")
            continue
        if (
            in_fence
            or in_math
            or not line.strip()
            or _HR.match(line)
            or _TABLE_RULE.match(line)
        ):
            parts.append(line + "\n")
            continue
        if line.lstrip().startswith("|"):
            # Table row: each cell on its own.
            cells = line.split("|")
            for i, cell in enumerate(cells):
                if i:
                    parts.append("|")
                lead = cell[: len(cell) - len(cell.lstrip())]
                trail = cell[len(cell.rstrip()) :]
                parts.append(lead)
                if cell.strip():
                    add(cell.strip())
                parts.append(trail)
            parts.append("\n")
            continue
        m = _PREFIX.match(line)
        prefix, body, trail = (
            (m.group(1), m.group(2), m.group(3)) if m else ("", line, "")
        )
        parts.append(prefix)
        add(body)
        parts.append(trail + "\n")
    if (
        parts
        and isinstance(parts[-1], str)
        and parts[-1].endswith("\n")
        and not text.endswith("\n")
    ):
        parts[-1] = parts[-1][:-1]
    return parts, segments


def _batches(segments: list[_Segment]) -> list[list[int]]:
    out: list[list[int]] = []
    cur: list[int] = []
    size = 0
    for i, seg in enumerate(segments):
        if cur and size + len(seg.html) > BATCH_CHARS:
            out.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(seg.html)
    if cur:
        out.append(cur)
    return out


async def _google_batch(
    client: httpx.AsyncClient, texts: list[str], target: str
) -> list[tuple[str, str]]:
    """Translates HTML snippets in one request; returns (text, language) pairs."""
    res = await client.post(
        BATCH_URL,
        params={"client": "gtx", "sl": "auto", "tl": target, "format": "html"},
        data={"q": texts},
    )
    res.raise_for_status()
    data = res.json()
    if not isinstance(data, list):
        data = [data]
    # A single segment can come back as ["text", "lang"] instead of [["text", "lang"]].
    if len(texts) == 1 and len(data) == 2 and all(isinstance(x, str) for x in data):
        data = [data]
    out = []
    for i in range(len(texts)):
        item = data[i] if i < len(data) else ""
        if isinstance(item, list):
            out.append(
                (
                    item[0] if item and isinstance(item[0], str) else "",
                    item[1] if len(item) > 1 else "",
                )
            )
        else:
            out.append((item if isinstance(item, str) else "", ""))
    return out


async def _translate_segments(
    segments: list[_Segment], target: str
) -> tuple[list[str], str]:
    results: list[str] = [""] * len(segments)
    langs: dict[str, int] = {}
    asked = target
    target = google_target(target)
    async with _client() as client:
        try:
            for batch in _batches(segments):
                pairs = await _google_batch(
                    client, [segments[i].html for i in batch], target
                )
                for i, (text, lang) in zip(batch, pairs):
                    results[i] = text
                    if lang:
                        langs[lang] = langs.get(lang, 0) + len(segments[i].html)
            # Google now and then returns nothing for a segment in a batch;
            # ask for those one by one.
            for i in [i for i, t in enumerate(results) if not t.strip()][:MAX_RETRIES]:
                results[i] = (await _google_batch(client, [segments[i].html], target))[
                    0
                ][0]
        except (httpx.HTTPError, ValueError) as exc:
            raise TranslateUnavailable(str(exc)) from exc
    if not langs and not any(t.strip() for t in results):
        raise TranslateUnavailable("Google sent no translation.")
    source = max(langs, key=langs.get) if langs else ""
    # A segment that still came back empty stays in its own words.
    return [
        seg.restore(finish(t, asked)) if t.strip() else seg.source
        for seg, t in zip(segments, results)
    ], source


async def translate_markdown(text: str, target: str, fallback: str = "en") -> dict:
    """Translates a Markdown reply; one already in ``target`` goes to ``fallback``."""
    key = ("text", text, target, fallback)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    parts, segments = split_markdown(text)
    if not segments:
        result = {"text": text, "source": "", "target": target, "switched": False}
        _cache_put(key, result)
        return result
    translated, source = await _translate_segments(list(segments), target)
    switched = False
    if (
        fallback
        and family(source) == family(target)
        and family(fallback) != family(target)
    ):
        translated, source = await _translate_segments(list(segments), fallback)
        target, switched = fallback, True
    out = "".join(translated[p] if isinstance(p, int) else p for p in parts)
    result = {"text": out, "source": source, "target": target, "switched": switched}
    _cache_put(key, result)
    return result


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

_UNREACHABLE = (
    "Google Translate did not answer. Check the internet connection and try again."
)


@router.post("/lookup")
async def lookup_route(body: LookupRequest, request: Request) -> dict:
    _require_json(request)
    try:
        return await lookup(body.text, body.target, body.source, body.fallback)
    except TranslateUnavailable as exc:
        logger.warning("Translation lookup failed: %s", exc)
        raise HTTPException(status_code=502, detail=_UNREACHABLE) from exc


@router.post("/text")
async def text_route(body: TextRequest, request: Request) -> dict:
    _require_json(request)
    try:
        return await translate_markdown(body.text, body.target, body.fallback)
    except TranslateUnavailable as exc:
        logger.warning("Text translation failed: %s", exc)
        raise HTTPException(status_code=502, detail=_UNREACHABLE) from exc
