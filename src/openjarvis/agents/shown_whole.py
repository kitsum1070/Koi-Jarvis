"""Text that a reader sees whole when Jarvis asks about an action.

The dashboard shows a reply as Markdown with formulas, and drops ``<think>``
blocks. Words from a page can use that to hide part of the question about a
call: ``$\\phantom{...}$`` shows a gap, ``[milk](x 'more')`` only "milk", and a
formula block that is left open above a question swallows it. The user would
then agree to what they did not see. So the question shows such characters as
their full width twins, which mean nothing to Markdown. The call itself keeps
the plain ones.
"""

from __future__ import annotations

import re
import unicodedata

_MARKS = str.maketrans("$~[]`<>*", "＄～［］｀＜＞＊")
# Only where Markdown reads them: "D:\docs", "a_b" and "R&D" stay as they are.
_MARKS_IN_PLACE = (
    (re.compile(r"\\(?=[!-/:-@\[-`{-~]|$)"), "＼"),
    (re.compile(r"(?<![^\W_])_|_(?![^\W_])"), "＿"),
    (re.compile(r"&(?=#?\w{1,40};)"), "＆"),
)
# Letters that count as printable and show as nothing.
_BLANK_RE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0]")
# Accents piled up like this cover the text around them.
_PILED_UP = 4


def hides_something(text: str) -> bool:
    """Whether *text* holds characters that do not show, or that cover others."""
    if not text.isprintable() or _BLANK_RE.search(text):
        return True
    piled = 0
    for ch in text:
        piled = piled + 1 if unicodedata.combining(ch) else 0
        if piled >= _PILED_UP:
            return True
    return False


def as_it_is(text: str) -> str:
    """*text* for a question, with nothing in it that Markdown acts on.

    Text written from right to left is set apart, so that it does not change
    the order of what stands beside it.
    """
    for mark, twin in _MARKS_IN_PLACE:
        text = mark.sub(twin, text)
    text = text.translate(_MARKS)
    if any(unicodedata.bidirectional(ch) in ("R", "AL", "AN") for ch in text):
        return f"\u2068{text}\u2069"
    return text


# The dashboard also ends a line at these, and at nothing else.
_LINE_END_RE = re.compile(r"\r\n?")
_FENCE_RE = re.compile(r"`{3,}|~{3,}")
_OPENS_RE = re.compile(r"(`{3,}|~{3,})(?!math$)[\w+#.-]*", re.ASCII | re.IGNORECASE)
_TAG_RE = re.compile(r"^ {0,3}<", re.MULTILINE)
# A comment or a script goes on until its end, over empty lines too, and nothing
# of it is shown. What stands between two "think" tags is dropped.
_LONG_TAG_RE = re.compile(
    r"<(?=[!?]|/?think\b|(?:script|pre|style|textarea)\b)", re.IGNORECASE
)
# A footnote is shown below the question.
_FOOTNOTE_RE = re.compile(r"\[\^(?=[^\]\n]*\]:)")


def above_a_question(text: str) -> str:
    """*text*, a reply, so that it cannot hide a question written below it.

    A formula can be a white box that lies over the lines below, and a formula
    or a block of code that is left open takes them in. A simple formula and
    a closed block of code stay as they are.
    """
    text = _LINE_END_RE.sub("\n", text)
    if "$$" in text or "\\" in text:
        text = text.replace("$", "＄")
    text = _with_code_closed(_LONG_TAG_RE.sub("＜", text))
    return _FOOTNOTE_RE.sub("［^", text)


def _with_code_closed(text: str) -> str:
    """*text* with its last block of code closed.

    Which fence is open is only worked out for plain ones at the start of a line.
    With one in a list, in a quote, below a tag or inside another block, all of
    them are taken out, and the code is shown as text.
    """
    opened = ""
    for line in text.split("\n"):
        fence = _FENCE_RE.search(line)
        if fence is None:
            continue
        if _TAG_RE.search(text):
            return _FENCE_RE.sub(" ", text)
        if not opened and _OPENS_RE.fullmatch(line):
            opened = fence[0]
        elif opened and line.rstrip(" \t") == fence[0] and fence[0].startswith(opened):
            opened = ""
        else:
            return _FENCE_RE.sub(" ", text)
    return f"{text}\n{opened}" if opened else text


__all__ = ["above_a_question", "as_it_is", "hides_something"]
