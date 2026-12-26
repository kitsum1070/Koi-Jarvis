"""The words of a web page, without its menus, and the part of them that fits.

``web_search`` uses this for an address. A local model has room for a few pages
of text, so what it is given should be the article and not the site around it.
"""

from __future__ import annotations

import codecs
import math
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Optional

from openjarvis.core.chinese import CHARS, has_chinese, search_terms, spellings

# Nothing inside these is part of the text.
_SKIPPED = frozenset(
    "script style noscript template svg math canvas iframe object audio video "
    "nav aside footer button select textarea dialog".split()
)
_SKIPPED_ROLES = frozenset(
    "navigation banner contentinfo search complementary dialog alertdialog menu "
    "menubar toolbar".split()
)
_VOID = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()
)
_BLOCKS = frozenset(
    "address article aside blockquote body br caption dd details div dl dt "
    "fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 header hr li main "
    "nav ol p pre section summary table tr ul".split()
)
_HEADINGS = frozenset("h1 h2 h3 h4 h5 h6".split())
# These end when the next one starts, and pages often leave out their end tags.
_SELF_ENDING = frozenset("p li dt dd tr td th option".split())
# Takes no room on the screen, and pages use a lot of it.
_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u2060-\u2064\ufeff]")
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)

# Less than this in <main> or <article> means that the page uses them for
# something else.
_ENOUGH_TEXT = 250
# So many short links in a row are a menu.
_MENU_LINKS = 4
_MENU_LINK_CHARS = 45
# Menus stay on a page that is little else, such as a list of links.
_ENOUGH_WITHOUT_MENUS = 600

#: Added when only part of a page fits.
TRUNCATED = (
    "[Content truncated] For another part, use the address again, followed "
    "by the words to look for."
)


@dataclass
class _Block:
    text: str
    all_links: bool
    in_main: bool
    in_article: bool


@dataclass
class _Element:
    tag: str
    skipped: bool


@dataclass
class _Page:
    title: str = ""
    summary: str = ""
    blocks: list[_Block] = field(default_factory=list)


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = _Page()
        self._open: list[_Element] = []
        self._text: list[str] = []
        self._linked = 0
        self._title: list[str] = []

    def _inside(self, *tags: str) -> bool:
        return any(element.tag in tags for element in self._open)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        named = {name: value or "" for name, value in attrs}
        if tag == "meta":
            self._read_meta(named)
            return
        if tag in _BLOCKS:
            self._end_block()
        if tag in _VOID:
            return
        if tag in _SELF_ENDING and self._open and self._open[-1].tag == tag:
            self._open.pop()
        skipped = (
            (bool(self._open) and self._open[-1].skipped)
            or tag in _SKIPPED
            or named.get("role", "").lower() in _SKIPPED_ROLES
            or named.get("aria-hidden", "").lower() == "true"
            or "hidden" in named
            or _HIDDEN_STYLE.search(named.get("style", "")) is not None
            # The top of the site. An article's own holds its title and date.
            or (tag == "header" and not self._inside("main", "article"))
        )
        # Whatever the page says about its frame, it holds the whole page.
        if tag in ("html", "body"):
            skipped = False
        self._open.append(_Element(tag, skipped))
        if not skipped:
            if tag in _HEADINGS:
                self._text.append("#" * int(tag[1]) + " ")
            elif tag == "li":
                self._text.append("- ")
            elif tag in ("td", "th"):
                self._text.append(" | ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCKS:
            self._end_block()
        for place in range(len(self._open) - 1, -1, -1):
            if self._open[place].tag == tag:
                del self._open[place:]
                return

    def handle_data(self, data: str) -> None:
        if self._inside("title") and not self._inside("svg"):
            self._title.append(data)
            return
        if self._inside("head") or (self._open and self._open[-1].skipped):
            return
        if self._inside("pre"):
            self._text.append(data)
            return
        words = re.sub(r"\s+", " ", _INVISIBLE.sub("", data))
        self._text.append(words)
        if self._inside("a"):
            self._linked += len(words.strip())

    def _read_meta(self, named: dict[str, str]) -> None:
        name = (named.get("name") or named.get("property") or "").lower()
        content = named.get("content", "").strip()
        if name in ("description", "og:description") and content:
            if len(content) > len(self.page.summary):
                self.page.summary = content
        elif name == "og:title" and content:
            self.page.title = content

    def _end_block(self) -> None:
        text = "".join(self._text)
        if not self._inside("pre"):
            text = re.sub(r"[ \t\n]+", " ", text)
        text = text.strip().removeprefix("| ")
        linked, self._linked = self._linked, 0
        self._text = []
        bare = text.strip("#-| ")
        if not bare:
            return
        self.page.blocks.append(
            _Block(
                text=text,
                all_links=linked >= 0.8 * len(bare),
                in_main=self._inside("main"),
                in_article=self._inside("article"),
            )
        )

    def finish(self) -> _Page:
        self.close()
        self._end_block()
        if not self.page.title:
            self.page.title = re.sub(r"\s+", " ", "".join(self._title)).strip()
        return self.page


def _length(blocks: list[_Block]) -> int:
    return sum(len(block.text) for block in blocks)


def _without_menus(blocks: list[_Block]) -> list[_Block]:
    kept: list[_Block] = []
    run: list[_Block] = []

    def end_run() -> None:
        if len(run) < _MENU_LINKS:
            kept.extend(run)
        run.clear()

    for block in blocks:
        if block.all_links and len(block.text) <= _MENU_LINK_CHARS:
            run.append(block)
        else:
            end_run()
            kept.append(block)
    end_run()
    return kept if _length(kept) >= _ENOUGH_WITHOUT_MENUS else blocks


def page_text(html: str) -> str:
    """The title and the text of a page, one paragraph to a block."""
    parser = _PageParser()
    parser.feed(html)
    page = parser.finish()
    blocks = page.blocks
    for part in (
        [block for block in blocks if block.in_main],
        [block for block in blocks if block.in_article],
    ):
        if _length(part) >= _ENOUGH_TEXT:
            blocks = part
            break
    lines: list[str] = []
    for block in _without_menus(blocks):
        if not lines or lines[-1] != block.text:
            lines.append(block.text)
    text = "\n".join(lines)
    if len(text) < _ENOUGH_TEXT and page.summary and page.summary not in text:
        text = f"{page.summary}\n{text}".strip()
    if page.title and page.title not in text[:400]:
        text = f"{page.title}\n\n{text}".strip()
    return text


def decode_page(data: bytes, charset: Optional[str]) -> str:
    """*data* as text, in the *charset* its server named or its own ``<meta>``."""
    if not charset:
        named = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?([\w-]+)", data[:4096], re.I)
        charset = named.group(1).decode("ascii") if named else "utf-8"
    # Pages that say gb2312 use characters from its successor.
    if charset.lower() in ("gb2312", "gbk", "x-gbk"):
        charset = "gb18030"
    elif charset.lower() in ("big5", "big5-hkscs", "x-x-big5"):
        charset = "big5hkscs"
    try:
        codecs.lookup(charset)
    except LookupError:
        charset = "utf-8"
    return data.decode(charset, errors="replace")


# ----------------------------------------------------------------------------
# The part that fits
# ----------------------------------------------------------------------------

_LONG_PARAGRAPH = 1200
# How the parts of a PDF or a slide deck start.
_PAGE_RE = re.compile(r"(?:Page|Slide) \d+")

_CHINESE_RE = re.compile(f"[{CHARS}]")
_WORD_RE = re.compile(r"[^\W_]{2,}")
# Words that ask for something without saying what to look for.
_ASKING = frozenset(
    "the and for are was what when where which who why how does did has have can "
    "could would will should this that these those with from about into page link "
    "file document pdf article site website please tell summarise summarize summary "
    "read open find "
    "say says look show give get its it is me my to of in on at do be by or an as "
    "if".split()
)


def _size(text: str) -> int:
    """The length of *text*. A Chinese character takes a model as much room as
    about three letters."""
    return len(text) + 2 * len(_CHINESE_RE.findall(text))


def _cut(text: str, room: int) -> str:
    """The start of *text* that fits in *room*, ended at a word if it can be."""
    if _size(text) <= room:
        return text
    used = 0
    for place, char in enumerate(text):
        used += _size(char)
        if used > room:
            text = text[:place]
            break
    end = max(text.rfind(" "), text.rfind("\n"), text.rfind("。") + 1)
    return text[:end] if end > len(text) // 2 else text


def _terms(wanted: str) -> set[str]:
    terms = {w for w in _WORD_RE.findall(wanted.lower()) if not has_chinese(w)}
    if has_chinese(wanted):
        terms.update(search_terms(wanted))
    return terms - _ASKING


def _paragraphs(text: str) -> list[str]:
    """The lines of *text*, with a very long one split between sentences."""
    parts: list[str] = []
    for line in text.split("\n"):
        if _size(line) <= _LONG_PARAGRAPH:
            if line.strip():
                parts.append(line)
            continue
        piece = ""
        for sentence in re.split(r"(?<=[.!?])\s+|(?<=[。！？])", line):
            if piece and _size(piece) + _size(sentence) > _LONG_PARAGRAPH // 2:
                parts.append(piece)
                piece = ""
            gap = "" if not piece or piece[-1] in "。！？" else " "
            piece += gap + sentence
        parts.append(piece)
    return parts


def fit(text: str, wanted: str = "", room: int = 6000) -> str:
    """*text* if it fits in *room*, or its start and the parts about *wanted*."""
    kept = parts_about(text, wanted, room)
    return text if kept == text else f"{kept}\n\n{TRUNCATED}"


def parts_about(text: str, wanted: str, room: int) -> str:
    """The start of *text* and its parts about *wanted*, with gaps as "[...]"."""
    if _size(text) <= room:
        return text
    paragraphs = _paragraphs(text)
    lowered = [part.lower() for part in paragraphs]
    found = {
        term: [
            place
            for place, part in enumerate(lowered)
            if any(written in part for written in spellings(term))
        ]
        for term in _terms(wanted)
    }
    scores: dict[int, float] = {}
    for places in found.values():
        for place in places:
            rarity = math.log(1 + len(paragraphs) / len(places))
            scores[place] = scores.get(place, 0.0) + rarity
    if not scores:
        return _cut(text, room)

    # The start says what the page is.
    left = room
    first = 0
    while first < len(paragraphs) and room - left < room // 4:
        left -= _size(paragraphs[first]) + 1
        first += 1
    if left < room // 2:
        first -= 1
        paragraphs[first] = _cut(paragraphs[first], room // 4)
        left = room - sum(_size(part) + 1 for part in paragraphs[: first + 1])
        first += 1
    chosen: set[int] = set()
    for place in sorted(scores, key=lambda place: (-scores[place], place)):
        # What a heading or a table row is about is often in the line after it.
        for near in (place, place + 1, place - 1):
            if near < first or near >= len(paragraphs) or near in chosen:
                continue
            size = _size(paragraphs[near]) + 1
            if size > left and near == place and left > room // 8:
                paragraphs[near] = _cut(paragraphs[near], left)
                size = left
            if size <= left:
                chosen.add(near)
                left -= size
    # Room that is left goes to what follows the start.
    for place in range(first, len(paragraphs)):
        if place not in chosen:
            left -= _size(paragraphs[place]) + 1
            if left < 0:
                break
            chosen.add(place)
    parts = paragraphs[:first]
    last = first - 1
    for place in sorted(chosen):
        if place != last + 1:
            parts.append("[...]")
            # Without its number, a part would seem to be from an earlier page.
            for skipped in range(place - 1, last, -1):
                if _PAGE_RE.fullmatch(paragraphs[skipped]):
                    parts.append(paragraphs[skipped])
                    break
        parts.append(paragraphs[place])
        last = place
    return "\n".join(parts)


__all__ = ["TRUNCATED", "decode_page", "fit", "page_text", "parts_about"]
