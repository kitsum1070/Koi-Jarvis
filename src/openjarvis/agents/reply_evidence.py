"""Remember which tool calls produced each reply, for the next turn.

Clients send the conversation back as plain user and assistant text, so on
the next turn the model sees "Reminder #1 set for 16:30" with no tool call
behind it. A small model then decides the earlier reply was a false claim
("I didn't actually set it, let me do that now") or repeats the action.

The agent records the tool calls and results behind every reply it returns.
When a later request's history contains that exact reply, the calls and
results are put back in front of it, so the model sees what really happened.
Only replies produced by this process are known; nothing is written to disk.

After a restart the earlier replies of a chat are therefore strangers. A page or
a mail that one of them was about may still speak through it, and nothing here
can tell. The same goes for a reply that was written with a stored passage, a file
or a picture in front, once that is no longer sent: it can quote an order from it.
``may_quote_others`` says when a chat holds a reply of either kind, and the agent
then takes the careful way (see ``outside_text``).
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import List, Sequence

from openjarvis.core.types import Message, Role, ToolCall

_MAX_REPLIES = 256
_MAX_RESULT_CHARS = 2000
_MAX_GIVEN = 4096


@dataclass(frozen=True, slots=True)
class Step:
    name: str
    arguments: str
    result: str


_lock = threading.Lock()
_replies: "OrderedDict[str, tuple[Step, ...]]" = OrderedDict()
# Replies that no tool was behind, as digests: there are many, and only whether
# this process gave them matters.
_given: "OrderedDict[bytes, None]" = OrderedDict()
# Replies that were written with text from outside in front of the model.
_outside: "OrderedDict[bytes, None]" = OrderedDict()


def _key(text: str | None) -> str:
    return " ".join((text or "").split())


def _digest(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8", "replace")).digest()


def _remember(digests: "OrderedDict[bytes, None]", digest: bytes) -> None:
    digests[digest] = None
    digests.move_to_end(digest)
    while len(digests) > _MAX_GIVEN:
        digests.popitem(last=False)


def record(reply: str, steps: Sequence[Step] = (), *, outside: bool = False) -> None:
    """Remember that this process gave *reply*, and the *steps* behind it.

    With *outside*, text that is not the user's was in front of the model.
    """
    key = _key(reply)
    steps = tuple(s for s in steps if s.name != "think")
    if not key:
        return
    with _lock:
        if outside:
            _remember(_outside, _digest(key))
        if not steps:
            _remember(_given, _digest(key))
            return
        _replies[key] = steps
        _replies.move_to_end(key)
        while len(_replies) > _MAX_REPLIES:
            _replies.popitem(last=False)


def steps_from_messages(messages: Sequence[Message], start: int = 0) -> List[Step]:
    """Tool calls and their results in messages[start:], in order."""
    results = {
        m.tool_call_id: m.text
        for m in messages[start:]
        if m.role == Role.TOOL and m.tool_call_id
    }
    steps: List[Step] = []
    for m in messages[start:]:
        if m.role != Role.ASSISTANT or not m.tool_calls:
            continue
        for call in m.tool_calls:
            if call.id in results:
                steps.append(Step(call.name, call.arguments or "{}", results[call.id]))
    return steps


def may_quote_others(messages: Sequence[Message]) -> bool:
    """Whether *messages* hold a reply that may repeat words from outside.

    Either such words were in front of the model when it was written, or this
    process did not give it: it is from before a restart, was stopped halfway, or
    is so long ago that it is no longer known.
    """
    keys = [
        _key(m.content) for m in messages if m.role == Role.ASSISTANT and m.text.strip()
    ]
    with _lock:
        return any(
            _digest(key) in _outside
            or (key not in _replies and _digest(key) not in _given)
            for key in keys
            if key
        )


def expand_history(messages: List[Message]) -> List[Message]:
    """Put the remembered tool calls back in front of earlier replies."""
    with _lock:
        if not _replies:
            return messages
        known = dict(_replies)
    out: List[Message] = []
    for index, message in enumerate(messages):
        steps = (
            known.get(_key(message.content))
            if message.role == Role.ASSISTANT and not message.tool_calls
            else None
        )
        if not steps:
            out.append(message)
            continue
        calls = [
            ToolCall(id=f"history_{index}_{n}", name=s.name, arguments=s.arguments)
            for n, s in enumerate(steps)
        ]
        out.append(Message(role=Role.ASSISTANT, content="", tool_calls=calls))
        for call, step in zip(calls, steps):
            out.append(
                Message(
                    role=Role.TOOL,
                    content=step.result[:_MAX_RESULT_CHARS],
                    tool_call_id=call.id,
                    name=step.name,
                )
            )
        out.append(message)
    return out


def clear() -> None:
    with _lock:
        _replies.clear()
        _given.clear()
        _outside.clear()


__all__ = [
    "Step",
    "clear",
    "expand_history",
    "may_quote_others",
    "record",
    "steps_from_messages",
]
