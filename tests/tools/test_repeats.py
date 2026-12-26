"""One reply does not add the same thing twice."""

from __future__ import annotations

import contextvars
import json
import threading
import time
from datetime import datetime
from typing import Any

from openjarvis.core.run_control import RunControl, use_run
from openjarvis.core.types import ToolCall, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec
from openjarvis.tools.repeats import is_repeated


class _Tool(BaseTool):
    """Counts its calls and answers with what it was given."""

    def __init__(self, name: str, *needs: str, fails: int = 0, wait: float = 0.0):
        self._name, self._needs, self._fails, self._wait = (
            name,
            list(needs),
            fails,
            wait,
        )
        self.calls: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._name,
            description="",
            parameters={"type": "object", "properties": {}},
            required_capabilities=self._needs,
        )

    def execute(self, **params: Any) -> ToolResult:
        with self._lock:
            self.calls.append(params)
            number = len(self.calls)
        time.sleep(self._wait)
        ok = number > self._fails
        text = f"Reminder #{number} set: {params.get('text')}" if ok else "Try again."
        return ToolResult(tool_name=self._name, content=text, success=ok)


def _call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(id="1", name=name, arguments=json.dumps(arguments))


def _reminder(**options: Any) -> _Tool:
    return _Tool("reminder_set", "memory:write", **options)


OVEN = {"text": "熄爐", "when": "in 20 minutes"}


def test_the_same_reminder_twice_in_one_reply_is_set_once() -> None:
    tool, run = _reminder(), RunControl()
    executor = ToolExecutor([tool])
    with use_run(run):
        first = executor.execute(_call("reminder_set", **OVEN))
        second = executor.execute(_call("reminder_set", **OVEN))

    assert tool.calls == [OVEN]
    assert second.success and second.content == first.content == "Reminder #1 set: 熄爐"
    assert second.metadata.get("repeated") is True
    assert "repeated" not in first.metadata
    assert run.changes == ("Reminder #1 set: 熄爐",)


def test_two_calls_at_the_same_moment_are_one_too() -> None:
    tool, run = _reminder(wait=0.2), RunControl()
    executor = ToolExecutor([tool])
    results: list[ToolResult] = []

    def ask() -> None:
        results.append(executor.execute(_call("reminder_set", **OVEN)))

    with use_run(run):
        threads = [
            threading.Thread(target=contextvars.copy_context().run, args=(ask,))
            for _ in range(2)
        ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)

    assert len(tool.calls) == 1
    assert [r.content for r in results] == ["Reminder #1 set: 熄爐"] * 2
    assert sorted(bool(r.metadata.get("repeated")) for r in results) == [False, True]


def test_spaces_capitals_and_order_do_not_make_it_another_call() -> None:
    tool = _reminder()
    executor = ToolExecutor([tool])
    with use_run(RunControl()):
        executor.execute(_call("reminder_set", text="Call mum", when="at 5pm"))
        executor.execute(_call("reminder_set", when="At 5PM ", text=" call  Mum"))
        executor.execute(
            _call("reminder_set", text="Call mum", when="at 5pm", repeat=None)
        )
    assert len(tool.calls) == 1


def test_two_reminders_that_differ_are_both_set() -> None:
    tool = _reminder()
    executor = ToolExecutor([tool])
    with use_run(RunControl()):
        executor.execute(_call("reminder_set", text="熄爐", when="in 20 minutes"))
        executor.execute(_call("reminder_set", text="熄爐", when="in 40 minutes"))
        executor.execute(_call("reminder_set", text="洗衫", when="in 20 minutes"))
        executor.execute(
            _call("reminder_set", text="熄爐", when="in 20 minutes", repeat="daily")
        )
    assert len(tool.calls) == 4


def test_two_times_a_minute_apart_are_two_reminders() -> None:
    now = datetime(2026, 12, 23, 18, 10, 30)

    def same(when: str, first: str) -> bool:
        one, other = (json.dumps({"text": "Call", "when": w}) for w in (when, first))
        return is_repeated("reminder_set", one, other, now)

    assert not same("8pm", "7:59pm")
    assert not same("in 21 minutes", "in 20 minutes")
    assert same("20:00", "8pm")
    # Counted from now, it may be the minute before or after.
    assert same("18:30", "in 20 minutes")
    assert same("二十分鐘後", "6:31pm")


def test_a_date_in_figures_is_compared_with_a_day_in_words() -> None:
    """Jarvis has the time with its time zone, and "2026-12-25 09:00" has none."""
    now = datetime(2026, 12, 23, 14, 5).astimezone()

    def same(one: str, other: str) -> bool:
        calls = (json.dumps({"text": "Call mum", "when": w}) for w in (one, other))
        return is_repeated("reminder_set", *calls, now)

    for other in ("friday 9am", "in 2 days at 9am", "後日朝早九點"):
        assert same("2026-12-25 09:00", other) and same(other, "2026-12-25 09:00")
    assert not same("2026-12-25 09:00", "friday 10am")
    assert not same("2026-12-25 09:00", "every friday at 9am")


def test_a_call_that_failed_can_be_made_again() -> None:
    tool = _reminder(fails=1)
    executor = ToolExecutor([tool])
    with use_run(RunControl()):
        first = executor.execute(_call("reminder_set", **OVEN))
        second = executor.execute(_call("reminder_set", **OVEN))
        third = executor.execute(_call("reminder_set", **OVEN))
    assert (first.success, second.success, third.success) == (False, True, True)
    assert len(tool.calls) == 2 and third.metadata.get("repeated") is True


def test_what_can_be_meant_twice_runs_twice() -> None:
    # "Skip two songs" and "tick off the first two" are the same call twice.
    skip = _Tool("media_control", "code:execute")
    tick = _Tool("quick_list_complete", "memory:write")
    look = _Tool("web_search")
    executor = ToolExecutor([skip, tick, look])
    with use_run(RunControl()):
        for _ in range(2):
            executor.execute(_call("media_control", action="next"))
            executor.execute(_call("quick_list_complete", number=1))
            executor.execute(_call("web_search", query="weather"))
    assert [len(t.calls) for t in (skip, tick, look)] == [2, 2, 2]


def test_other_things_that_are_added_count_as_well() -> None:
    lists, notes = _Tool("quick_list_add", "memory:write"), _Tool("memory_store")
    executor = ToolExecutor([lists, notes])
    with use_run(RunControl()):
        for _ in range(2):
            executor.execute(_call("quick_list_add", title="milk", list="Shopping"))
            executor.execute(_call("memory_store", content="The door code is 4411"))
    assert [len(t.calls) for t in (lists, notes)] == [1, 1]


def test_the_next_message_can_ask_for_the_same_again() -> None:
    tool = _reminder()
    executor = ToolExecutor([tool])
    for _ in range(2):
        with use_run(RunControl()):
            executor.execute(_call("reminder_set", **OVEN))
    assert len(tool.calls) == 2
