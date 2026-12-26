"""Leave out what a model has no room for, and say so.

A local model reads a limited number of tokens at once: the instructions, the
tools, the chat, the results of tools and its own reply all share them. Sent
more, Ollama drops the start of the chat without a word, or refuses a message
that is too long by itself. ``fit`` leaves things out on purpose instead, in the
order they are missed least: the parts of long attached files that the question is
not about, the middle of very long tool results and earlier messages, then the
oldest messages, then the middle of the message to answer.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from openjarvis.core.types import Document, Message, Role
from openjarvis.tools.web_page import parts_about

#: Marks the message to answer, in its ``metadata``: the user's words.
QUESTION = "question"

_EARLIER_LEFT_OUT = (
    "[Earlier messages of this chat are left out here, because it is long. If the "
    "user asks about them, say that you can no longer see that part.]"
)
_WORD_RE = re.compile(r"[A-Za-z]+")
_SIGNS_RE = re.compile(r"[^\w\s]+")
_SPACES_RE = re.compile(r"[ \t]+")
_PICTURE_TOKENS = 1200
_MESSAGE_TOKENS = 5
# The lines around a file.
_DOCUMENT_TOKENS = 40
# What attached files may always take of the room, however long the chat is.
_DOCUMENTS_SHARE = 0.5
# No single text is worth more than this share of the room.
_LONGEST_SHARE = 0.5
# Oldest messages go in steps of this share of the room. The engine keeps what
# it has read as long as the start stays the same, so leaving out one more
# message each time would make it read the whole chat again for every reply.
_STEP_SHARE = 0.25
_SHORTEST = 200
# The note in the place of what was left out.
_NOTE_TOKENS = 30


@dataclass(frozen=True, slots=True)
class Fitted:
    messages: list[Message]
    #: The share of the message to answer that was left out, from 0 to 1.
    question_left_out: float = 0.0
    #: The attached files that did not fit whole, as far as they are in it.
    cut_documents: tuple[Document, ...] = ()


def text_tokens(text: str) -> int:
    """About how many tokens *text* takes, rather too many than too few.

    A token is about four letters of English or two signs together, but a digit
    or a Chinese character is mostly one by itself.
    """
    if not text:
        return 0
    words = sum(math.ceil(len(word) / 5) for word in _WORD_RE.findall(text))
    text = _WORD_RE.sub("", text)
    signs = sum(math.ceil(len(run) / 2) for run in _SIGNS_RE.findall(text))
    return words + signs + len(_SPACES_RE.sub("", _SIGNS_RE.sub("", text)))


def _document_tokens(documents: Sequence[Document] | None) -> int:
    return sum(_DOCUMENT_TOKENS + text_tokens(d.text) for d in documents or ())


def message_tokens(message: Message) -> int:
    tokens = _MESSAGE_TOKENS + text_tokens(message.text)
    tokens += _document_tokens(message.documents)
    for call in message.tool_calls or []:
        tokens += _MESSAGE_TOKENS + text_tokens(call.name) + text_tokens(call.arguments)
    return tokens + _PICTURE_TOKENS * len(message.images or [])


def total_tokens(messages: Sequence[Message], tools: Sequence[Any] = ()) -> int:
    """About how many tokens a request with *messages* and *tools* takes."""
    described = text_tokens(json.dumps(list(tools), ensure_ascii=False)) if tools else 0
    return described + sum(map(message_tokens, messages))


def _shorten(text: str, room: int) -> str:
    """The start and the end of *text*, about *room* tokens together."""
    size = text_tokens(text)
    if size <= room:
        return text
    room = max(1, room - _NOTE_TOKENS)
    keep = int(len(text) * room / size)
    # A text is not equally dense everywhere, so check the result.
    while True:
        start, end = text[: math.ceil(keep * 0.6)], text[len(text) - int(keep * 0.4) :]
        left_out = round(100 * (1 - (len(start) + len(end)) / len(text)))
        if text_tokens(start) + text_tokens(end) <= room or keep < 40:
            break
        keep = int(keep * 0.9)
    note = f"[... {max(1, left_out)}% of this text is left out here, as it is too long]"
    return f"{start.rstrip()}\n\n{note}\n\n{end.lstrip()}"


def _shorten_document(document: Document, room: int, wanted: str) -> Document:
    """The parts of *document* about *wanted*, in at most *room* tokens."""
    text = document.text
    size = text_tokens(text)
    if size <= room:
        return document
    # ``parts_about`` counts letters. How many fit differs from text to text.
    letters = int(len(text) * room / size)
    kept = parts_about(text, wanted, letters)
    while text_tokens(kept) > room and letters > _SHORTEST:
        letters = int(letters * 0.9)
        kept = parts_about(text, wanted, letters)
    return replace(document, text=kept, left_out=1 - len(kept) / len(text))


def _shorten_documents(
    messages: list[Message], room: int, wanted: str
) -> tuple[list[Message], tuple[Document, ...]]:
    """*messages* with their files in *room* tokens, and the files that were cut."""
    sizes = sorted(
        text_tokens(document.text)
        for message in messages
        for document in message.documents or []
    )
    # Short files stay whole, and long ones share what is left evenly.
    left = room - _DOCUMENT_TOKENS * len(sizes)
    share = _SHORTEST
    for place, size in enumerate(sizes):
        share = max(_SHORTEST, left // (len(sizes) - place))
        if size > share:
            break
        left -= size
    fitted = []
    cut: list[Document] = []
    for message in messages:
        if message.documents:
            documents = [_shorten_document(d, share, wanted) for d in message.documents]
            cut += [document for document in documents if document.left_out]
            message = replace(message, documents=documents)
        fitted.append(message)
    return fitted, tuple(cut)


def _capped(message: Message, room: int) -> Message:
    """*message* with its text shortened to *room*. Its files do not count."""
    size = message_tokens(message) - _document_tokens(message.documents)
    if size <= room:
        return message
    beside_text = size - text_tokens(message.text)
    text = _shorten(message.text, max(_SHORTEST, room - beside_text))
    return replace(message, content=text)


def _find_question(messages: Sequence[Message]) -> int:
    """The place of the message to answer."""
    last = len(messages)
    for place in range(len(messages) - 1, -1, -1):
        if QUESTION in messages[place].metadata:
            return place
        if last == len(messages) and messages[place].role == Role.USER:
            last = place
    return last


def _drop_oldest(
    earlier: list[Message], excess: int, step: int
) -> tuple[list[Message], list[Document]]:
    """*earlier* without its oldest exchanges, at least *excess* tokens of them.

    The files that came with those are returned too: a long chat about a file
    still needs it.
    """
    enough = math.ceil(excess / step) * step
    dropped = place = 0
    while place < len(earlier) and dropped < enough:
        # An exchange goes as a whole, so that no answer or tool result is left
        # without what it belongs to.
        start = place
        while place < len(earlier) and (
            place == start or earlier[place].role != Role.USER
        ):
            dropped += message_tokens(earlier[place]) - _document_tokens(
                earlier[place].documents
            )
            place += 1
    documents = [d for message in earlier[:place] for d in message.documents or []]
    return earlier[place:], documents


def fit(
    messages: Sequence[Message],
    window: int,
    *,
    tools: Sequence[Any] = (),
    reply_tokens: int = 1024,
) -> Fitted:
    """*messages* made to fit in *window* tokens along with *tools* and a reply."""
    messages = list(messages)
    budget = window - min(max(reply_tokens, 256), window // 8)
    if total_tokens(messages, tools) <= budget:
        return Fitted(messages)

    first = 0
    while first < len(messages) and messages[first].role == Role.SYSTEM:
        first += 1
    question = _find_question(messages)
    if question < first or question >= len(messages):
        return Fitted(messages)
    fixed = messages[:first]
    room = max(budget - total_tokens(fixed, tools), 4 * _SHORTEST)

    cut: tuple[Document, ...] = ()
    in_documents = sum(_document_tokens(message.documents) for message in messages)
    if in_documents:
        beside = total_tokens(messages[first:]) - in_documents
        wanted = messages[question].metadata.get(QUESTION)
        if not isinstance(wanted, str):
            wanted = messages[question].text
        messages, cut = _shorten_documents(
            messages, max(int(room * _DOCUMENTS_SHARE), room - beside), wanted
        )

    longest = int(room * _LONGEST_SHARE)
    earlier = [_capped(message, longest) for message in messages[first:question]]
    asked = messages[question]
    after = [
        _capped(message, longest) if message.role == Role.TOOL else message
        for message in messages[question + 1 :]
    ]

    excess = total_tokens([*earlier, asked, *after]) - room
    left_out = ""
    carried: list[Document] = []
    if excess > 0 and earlier:
        left_out = _EARLIER_LEFT_OUT
        excess += text_tokens(left_out)
        step = max(1, int(room * _STEP_SHARE))
        earlier, carried = _drop_oldest(earlier, excess, step)

    # What is left is the message to answer and what its tools found.
    results = [message for message in after if message.role == Role.TOOL]
    others = [message for message in after if message.role != Role.TOOL]
    space = room - total_tokens([*earlier, *others]) - text_tokens(left_out)
    space -= _document_tokens(carried) + _document_tokens(asked.documents)
    size = message_tokens(asked) - _document_tokens(asked.documents)
    if results and size + total_tokens(results) > space:
        for_results = max(space - size, space // 2)
        share = max(_SHORTEST, for_results // len(results))
        after = [
            _capped(message, share) if message.role == Role.TOOL else message
            for message in after
        ]
        results = [message for message in after if message.role == Role.TOOL]
    whole = asked
    asked = _capped(asked, max(_SHORTEST, space - total_tokens(results)))
    question_left_out = max(0.0, 1 - len(asked.text) / max(1, len(whole.text)))

    kept = [*earlier, asked]
    if left_out:
        kept[0] = replace(
            kept[0],
            content=f"{left_out}\n\n{kept[0].text}",
            documents=[*carried, *(kept[0].documents or [])] or None,
        )
    return Fitted([*fixed, *kept, *after], question_left_out, cut)


__all__ = ["QUESTION", "Fitted", "fit", "message_tokens", "text_tokens", "total_tokens"]
