"""One agent run can be stopped and followed without affecting another."""

from __future__ import annotations

import contextvars
import threading

import pytest

from openjarvis.core.run_control import (
    RunControl,
    RunStopped,
    check_stopped,
    current_run,
    use_run,
)


def test_nothing_happens_outside_a_run():
    assert current_run() is None
    check_stopped()


def test_only_the_stopped_run_stops():
    first, second = RunControl(), RunControl()
    first.stop()
    with use_run(second):
        check_stopped()
    with use_run(first), pytest.raises(RunStopped):
        check_stopped()
    assert current_run() is None


def test_a_copied_context_carries_the_run_to_a_worker():
    run = RunControl()
    seen = []
    with use_run(run):
        context = contextvars.copy_context()
    thread = threading.Thread(
        target=context.run, args=(lambda: seen.append(current_run()),)
    )
    thread.start()
    thread.join()
    assert seen == [run]


def test_stop_callbacks_run_once_and_only_inside_their_block():
    run = RunControl()
    calls = []
    with run.on_stop(lambda: calls.append("finished step")):
        pass
    with run.on_stop(lambda: calls.append("running step")):
        run.stop()
        run.stop()
    assert calls == ["running step"]

    with run.on_stop(lambda: calls.append("late step")):
        pass
    assert calls == ["running step", "late step"]


def test_a_failing_callback_does_not_keep_the_others_from_running():
    run = RunControl()
    calls = []

    def fail():
        raise OSError("already closed")

    with run.on_stop(fail), run.on_stop(lambda: calls.append("second")):
        run.stop()
    assert calls == ["second"]


def test_events_reach_only_their_own_run():
    first, second = [], []
    one = RunControl(on_event=lambda *event: first.append(event))
    two = RunControl(on_event=lambda *event: second.append(event))
    one.emit("tool_call_start", {"tool": "a"})
    two.emit("tool_call_start", {"tool": "b"})
    assert first == [("tool_call_start", {"tool": "a"})]
    assert second == [("tool_call_start", {"tool": "b"})]


def test_a_failing_listener_does_not_break_the_run():
    def fail(event, data):
        raise RuntimeError("event loop is closed")

    RunControl(on_event=fail).emit("tool_call_start", {})


def test_a_run_keeps_what_its_reply_has_changed():
    run, other = RunControl(), RunControl()
    assert run.changes == ()
    run.note_change("Reminder #1 set for 09:00: call mum.")
    run.note_change("Added milk to Shopping.")
    assert run.changes == (
        "Reminder #1 set for 09:00: call mum.",
        "Added milk to Shopping.",
    )
    assert other.changes == ()
