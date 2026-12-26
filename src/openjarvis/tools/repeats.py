"""Add a thing once when one reply asks for it twice.

A local model now and then writes the same tool call twice in one reply, and the
user then has two reminders for one oven. Within one request, a second call that
adds the very same thing is not carried out: it gets the result of the first.

Only tools that add something are covered. The same call twice can be meant for
others: "skip two songs" is "next" twice, and "tick off the first two" can be
"number 1" twice. Calls outside a request (the terminal) are not covered.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Optional
from weakref import WeakKeyDictionary

from openjarvis.core.run_control import RunControl
from openjarvis.core.types import ToolResult
from openjarvis.reminders.chinese_times import in_english
from openjarvis.reminders.repeats import first_time
from openjarvis.reminders.timeparse import parse_relative

# Tools where the same settings a second time make a double.
_ADDING_TOOLS = {
    "reminder_set",
    "quick_list_add",
    "memory_store",
    "channel_send",
    "add_url_to_startpage",
    "kg_add_entity",
    "kg_add_relation",
    "file_write",
    "queue_action",
    "record_decision",
}


class _First:
    """The first call with some settings, and its result once it has one."""

    __slots__ = ("finished", "result")

    def __init__(self) -> None:
        self.finished = threading.Event()
        self.result: Optional[ToolResult] = None


_lock = threading.Lock()
_calls: "WeakKeyDictionary[RunControl, dict[str, _First]]" = WeakKeyDictionary()


def _same(value: Any) -> Any:
    """*value* without what does not change its meaning."""
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    if isinstance(value, dict):
        kept = {key: _same(item) for key, item in value.items()}
        return {key: item for key, item in kept.items() if item not in (None, "")}
    if isinstance(value, list):
        return [_same(item) for item in value]
    return value


def _key(name: str, arguments: str) -> Optional[str]:
    if name not in _ADDING_TOOLS:
        return None
    try:
        settings = json.loads(arguments) if arguments else {}
    except json.JSONDecodeError:
        return None
    if not isinstance(settings, dict):
        return None
    return name + json.dumps(_same(settings), sort_keys=True, ensure_ascii=False)


def is_repeated(name: str, arguments: str, first: str, now: datetime) -> bool:
    """Whether a call adds the very thing that the call with *first* adds.

    A time is compared as it is worked out: "7pm" is "today at 19:00".
    """
    key = _key(name, arguments)
    if key is None or key == _key(name, first):
        return key is not None
    time = {"reminder_set": "when", "quick_list_add": "due"}.get(name)
    one, other = _same(json.loads(arguments or "{}")), _same(json.loads(first or "{}"))
    # "2026-12-25 09:00" is read without a time zone, "friday 9am" with that of now.
    now = now.replace(tzinfo=None)
    try:
        when, first_when = one.pop(time), other.pop(time)
        due, before = first_time(when, now), first_time(first_when, now)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False
    # "In 20 minutes" and 18:30 may be a minute apart. 19:59 and 20:00 are two times.
    counted = [
        parse_relative(in_english(w) or w) is not None for w in (when, first_when)
    ]
    apart = timedelta(minutes=1) if counted[0] != counted[1] else timedelta(0)
    return one == other and due[0] == before[0] and abs(due[1] - before[1]) <= apart


def once(
    run: Optional[RunControl],
    name: str,
    arguments: str,
    call: Callable[[], ToolResult],
) -> ToolResult:
    """The result of *call*, or of the same call made earlier in *run*.

    A call that failed is not kept, so it can be made again.
    """
    key = _key(name, arguments) if run is not None else None
    if run is None or key is None:
        return call()
    while True:
        with _lock:
            calls = _calls.setdefault(run, {})
            first = calls.get(key)
            if first is None:
                mine = calls[key] = _First()
                break
        first.finished.wait()
        if first.result is not None and first.result.success:
            again = {**first.result.metadata, "repeated": True}
            return replace(first.result, metadata=again)
    try:
        mine.result = call()
        return mine.result
    finally:
        if mine.result is None or not mine.result.success:
            with _lock:
                calls.pop(key, None)
        mine.finished.set()


__all__ = ["is_repeated", "once"]
