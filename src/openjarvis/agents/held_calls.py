"""The tool calls that wait for the user's yes.

With text from outside in front of the model, a call that the user's own words
did not clearly ask for is not carried out. The reply ends with one question
about it, or about several reminders and list entries, written from the calls
themselves, and they are kept here, tool and arguments as they were. The user's
next message in that chat decides: a yes has the code run exactly those calls,
and anything else drops them, "forget it" too. The model is not asked again, so
it cannot change a call or add another one.

What one question shows is kept per chat, for ten minutes at most, and nothing is
written to disk. A client that names its chat gets the calls of that chat. One
that does not (Koi, the terminal) shares a place with the others like it, and
they are taken only when Jarvis's last message there ends with their question.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Sequence

from openjarvis.agents.chinese_phrases import fold
from openjarvis.core.types import ToolCall

_KEPT_FOR = 600.0


@dataclass(frozen=True)
class _Held:
    calls: tuple[ToolCall, ...]
    question: str
    since: float


_lock = threading.Lock()
_held: dict[str, _Held] = {}


def _line(text: str) -> str:
    """The last line of *text* that says something, with plain spaces."""
    lines = [" ".join(line.split()) for line in (text or "").splitlines()]
    return next((line for line in reversed(lines) if line), "")


def hold(chat: str, question: str, calls: Sequence[ToolCall]) -> None:
    """Keep *calls* for *chat* until the answer to *question* comes."""
    with _lock:
        _held[chat] = _Held(tuple(calls), _line(question), time.monotonic())


def take(chat: str, reply: str) -> tuple[ToolCall, ...]:
    """The calls that *reply*, Jarvis's last message in *chat*, ends by asking about.

    A message in a chat ends what was kept for it, so they are no longer kept
    after this. Without a chat ID, calls whose question is not in *reply* are
    another chat's, and stay.
    """
    with _lock:
        held = _held.get(chat)
        if held is None:
            return ()
        asked = held.question == _line(reply)
        fresh = time.monotonic() - held.since <= _KEPT_FOR
        if asked or chat or not fresh:
            del _held[chat]
        return held.calls if asked and fresh else ()


def clear() -> None:
    with _lock:
        _held.clear()


# A yes is one of these and nothing else, so that "yes, but at 10", "ok what
# else does it say" and "go on" are read as what they are: new messages.
_YES = (
    r"(?:yes|yeah|yep|yup|y|ok|okay|k|sure thing|sure|fine|that'?s fine|alright|"
    r"all right|definitely|of course)"
)
_DO = r"(?:please do|please|pls|do it|do that|go ahead|go for it)"
_YES_RE = re.compile(
    rf"(?:{_YES}(?: {_YES})?(?: {_DO})?|{_DO})(?: please)?(?: (?:thanks|thank you))?"
    r"(?= |$)",
    re.IGNORECASE,
)
_ZH_YES_RE = re.compile(
    r"(?:(?:好的|好吧|好|系|是的|是|[对對]的?|可以|得|行|要|嗯|[当當]然|[没冇无]问题|ok|yes)"
    r"[呀啊啦喇吖嘅的]?|唔该晒?|麻烦你啦?){1,2}(?:唔该晒?|谢谢|多谢|thanks)?",
    re.IGNORECASE,
)
_EDGES_RE = re.compile(r"^[\s\W_]+|[\s\W_]+$")
_GAPS_RE = re.compile(r"[\s,，、.。!！]+")


def split_yes(text: str) -> tuple[bool, str]:
    """Whether *text* begins with a yes, and what it says after that.

    ``(True, "")`` is a plain yes. A question is never one.
    """
    if not text or "?" in text or "？" in text:
        return False, text or ""
    said = _GAPS_RE.sub(" ", _EDGES_RE.sub("", fold(text))).lower()
    found = _YES_RE.match(said)
    if found is None:
        found = _ZH_YES_RE.match(said.replace(" ", ""))
        if found is None:
            return False, said
        said = said.replace(" ", "")
    return True, said[found.end() :].strip()


# "Forget it", "cancel that" and "stop" mean never mind, also after a question
# about forgetting, cancelling or stopping, where they are the question's words.
_NEVER_MIND_RE = re.compile(
    r"(?:cancel|forget|stop|leave|skip|drop|scrap|remove|delete)(?: (?:it|that|this))?|"
    r"never ?mind|nvm|don'?t bother|let it be",
    re.IGNORECASE,
)
_ZH_NEVER_MIND_RE = re.compile(
    r"(?:算[啦了吧]?|取消|停|唔好理|唔使理|不用理|不用管|[别別]管|由得?佢)[呀啊啦喇吖吧]?"
)


def never_mind(text: str) -> bool:
    """Whether the whole of *text* says to leave it."""
    said = _GAPS_RE.sub(" ", _EDGES_RE.sub("", fold(text or ""))).lower()
    return bool(
        _NEVER_MIND_RE.fullmatch(said)
        or _ZH_NEVER_MIND_RE.fullmatch(said.replace(" ", ""))
    )


def says_yes(text: str) -> bool:
    """Whether the whole of *text* is a plain yes."""
    return split_yes(text) == (True, "")


__all__ = ["clear", "hold", "never_mind", "says_yes", "split_yes", "take"]
