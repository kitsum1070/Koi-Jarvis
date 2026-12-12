"""Remember which tool calls produced each reply, for the next turn.

Clients send the conversation back as plain user and assistant text, so on
the next turn the model sees "Reminder #1 set for 16:30" with no tool call
behind it. A small model then decides the earlier reply was a false claim
("I didn't actually set it, let me do that now") or repeats the action.

The agent records the tool calls and results behind every reply it returns.
When a later request's history contains that exact reply, the calls and
results are put back in front of it, so the model sees what really happened.
Only replies produced by this process are known; nothing is written to disk.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import List, Sequence

from openjarvis.core.types import Message, Role, ToolCall

_MAX_REPLIES = 256
_MAX_RESULT_CHARS = 2000


@dataclass(frozen=True, slots=True)
class Step:
    name: str
    arguments: str
    result: str


_lock = threading.Lock()
_replies: "OrderedDict[str, tuple[Step, ...]]" = OrderedDict()


def _key(text: str | None) -> str:
    return " ".join((text or "").split())


def record(reply: str, steps: Sequence[Step]) -> None:
    """Remember that *reply* came after *steps* (ignored when empty)."""
    key = _key(reply)
    steps = tuple(s for s in steps if s.name != "think")
    if not key or not steps:
        return
    with _lock:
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


__all__ = ["Step", "clear", "expand_history", "record", "steps_from_messages"]
