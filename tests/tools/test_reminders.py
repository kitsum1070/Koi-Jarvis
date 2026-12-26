"""Tests for the reminder tools, on a temporary store."""

from __future__ import annotations

import time
from datetime import datetime, timedelta

import pytest

from openjarvis.reminders.repeats import Repeat
from openjarvis.reminders.store import DONE, MISSED, ReminderStore
from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
from openjarvis.tools.reminders import (
    ReminderCancelTool,
    ReminderListTool,
    ReminderSetTool,
)


@pytest.fixture
def store(tmp_path):
    return ReminderStore(tmp_path / "reminders.db")


def test_set_parses_the_users_words(store):
    result = ReminderSetTool(store).execute(text="check the oven", when="in 10 minutes")
    assert result.success
    (r,) = store.pending()
    assert r.text == "check the oven"
    assert abs(r.due_at - (time.time() + 600)) < 5
    assert "Reminder #" in result.content and "notification" in result.content


def test_set_twice_does_not_duplicate(store):
    tool = ReminderSetTool(store)
    tool.execute(text="cook dinner", when="in 2 hours")
    again = tool.execute(text="Cook dinner", when="in 2 hours")
    assert again.success and "already set" in again.content
    assert len(store.pending()) == 1


@pytest.mark.parametrize("when", ["whenever", "", "every day"])
def test_set_rejects_unclear_times(store, when):
    result = ReminderSetTool(store).execute(text="x", when=when)
    assert not result.success
    assert store.pending() == []


def test_set_rejects_a_time_that_passed(store):
    past = datetime.now() - timedelta(minutes=5)
    if past.date() != datetime.now().date():
        pytest.skip("just after midnight")
    result = ReminderSetTool(store).execute(
        text="x", when=past.strftime("today at %I:%M%p")
    )
    assert not result.success


@pytest.mark.parametrize(
    "text, when, said",
    [
        ("join the call 5 minutes before", "3pm", "5 minutes before"),
        ("ring dad between 3 and", "4pm", "between 3 and"),
        ("send the form", "before 5pm", "Ask the user"),
        ("ring dad", "between 3 and 4pm", "Ask the user"),
        ("take my pills before", "every day at 9pm", "before"),
    ],
)
def test_set_refuses_part_of_a_time(store, text, when, said):
    result = ReminderSetTool(store).execute(text=text, when=when)
    assert not result.success and said in result.content
    assert "nothing was set" in result.content.lower()
    assert store.pending() == []


def test_set_says_when_the_time_is_the_deadline(store):
    tool = ReminderSetTool(store)
    by = tool.execute(text="send the form", when="by tomorrow at 5pm")
    assert by.success and "deadline itself" in by.content
    assert "deadline" not in tool.execute(text="eat", when="tomorrow at 5pm").content
    assert "deadline" not in tool.execute(text="post it", when="by friday").content


def test_set_on_a_date(store):
    now = datetime.now()
    result = ReminderSetTool(store).execute(
        text="pay rent", when=f"1 March {now.year + 1} at 9am"
    )
    assert result.success
    (r,) = store.pending()
    assert datetime.fromtimestamp(r.due_at) == datetime(now.year + 1, 3, 1, 9, 0)
    assert f"1 March {now.year + 1}" in result.content


def test_set_a_repeat_says_the_rule_and_the_next_time(store):
    result = ReminderSetTool(store).execute(text="take my pills", when="every day at 9")
    assert result.success
    (r,) = store.pending()
    due = datetime.fromtimestamp(r.due_at)
    assert (due.hour, due.minute) == (9, 0) and r.due_at > time.time()
    assert r.repeat_rule == "FREQ=DAILY;BYHOUR=9;BYMINUTE=0"
    assert f"#{r.id} set for every day at 09:00: take my pills. Next: 09:00 to" in (
        result.content
    )
    listing = ReminderListTool(store).execute().content
    assert f"#{r.id} every day at 09:00 (next 09:00 to" in listing


def test_the_same_repeat_is_not_set_twice(store):
    tool = ReminderSetTool(store)
    tool.execute(text="take my pills", when="every weekday at 9am")
    again = tool.execute(text="Take my pills every weekday", when="9am every weekday")
    assert again.success and "already set" in again.content
    assert len(store.pending()) == 1
    # Another rule is another reminder, even if the next time is the same.
    assert tool.execute(text="take my pills", when="every day at 9am").success
    assert len(store.pending()) == 2


@pytest.mark.parametrize(
    "text, when, answer",
    [
        ("stretch", "every 30 minutes", "cannot repeat 'every 30 minutes'"),
        ("stretch every", "30 minutes", "cannot repeat 'every 30 minutes'"),
        ("pay rent", "every month on the 1st at 9am", "cannot repeat"),
        ("take my pills", "every other day at 9am", "cannot repeat"),
        ("take my pills", "every day at 9am and 9pm", "at one time of day"),
        ("take my pills", "every day at 9am until friday", "cannot repeat"),
        ("take my pills", "every day", "at what time every day"),
        ("call mum", "every week at 6pm", "which day of the week"),
        ("water plants every other day", "every day at 9am", "Ask the user which"),
        ("call mum on fridays", "every day at 9am", "Ask the user which"),
        ("take pills until friday", "every day at 9am", "'until friday' cannot be"),
        ("take pills for 10 days", "every day at 9am", "'for 10 days' cannot be"),
        ("take my pills every day", "at 9am", "use 'every day at 9am' as the time"),
    ],
)
def test_set_explains_a_repeat_it_cannot_set(store, text, when, answer):
    result = ReminderSetTool(store).execute(text=text, when=when)
    assert not result.success
    assert answer in result.content and "othing was set" in result.content.replace(
        "nothing", "Nothing"
    )
    assert store.pending() == []


def test_set_allows_words_that_only_look_like_a_repeat(store):
    result = ReminderSetTool(store).execute(
        text="email every member the weekly report", when="in 1 hour"
    )
    assert result.success


def test_set_refuses_a_day_left_in_the_text(store):
    tool = ReminderSetTool(store)
    result = tool.execute(text="pay rent on 1 January", when="at 9am")
    assert not result.success and "'on 1 january'" in result.content
    assert store.pending() == []
    # The time has its own day, or the day is plainly part of the task.
    assert tool.execute(text="pay rent on 1 January", when="in 2 hours").success
    assert tool.execute(text="book flights for 1 January", when="tomorrow at 9").success
    assert tool.execute(text="book a table for friday", when="at 9am").success


def test_set_explains_a_date_that_is_wrong(store):
    result = ReminderSetTool(store).execute(text="x", when="30 February at 9am")
    assert not result.success and "does not exist" in result.content
    assert store.pending() == []


def test_list_and_cancel_by_words_or_number(store):
    setter = ReminderSetTool(store)
    setter.execute(text="cook dinner", when="in 1 hour")
    setter.execute(text="call mum", when="in 2 hours")
    listing = ReminderListTool(store).execute().content
    assert "cook dinner" in listing and "call mum" in listing
    cancel = ReminderCancelTool(store)
    assert cancel.execute(reminder="the dinner reminder").success
    second = store.pending()[0]
    assert cancel.execute(reminder=f"#{second.id}").success
    assert store.pending() == []
    assert not cancel.execute(reminder="anything").success


def test_a_reminder_to_cancel_is_known_by_its_text(store):
    setter = ReminderSetTool(store)
    setter.execute(text="call mum", when="in 1 hour")
    setter.execute(text="call dad", when="in 2 hours")
    cancel = ReminderCancelTool(store)

    assert cancel.known_as(reminder="mum") == "call mum"
    assert cancel.known_as(reminder=f"#{store.pending()[1].number}") == "call dad"
    # More than one, or none: there is no one thing to name.
    assert cancel.known_as(reminder="call") == ""
    assert cancel.known_as(reminder="the dentist") == ""
    assert cancel.known_as() == ""


def test_cancel_asks_when_ambiguous(store):
    setter = ReminderSetTool(store)
    setter.execute(text="call mum", when="in 1 hour")
    setter.execute(text="call dad", when="in 2 hours")
    result = ReminderCancelTool(store).execute(reminder="call")
    assert not result.success and "Say the number" in result.content
    assert len(store.pending()) == 2


def _went_off(store, text, status=DONE):
    reminder = store.add(text, time.time() - 60)
    assert store.start_delivery(reminder.id)
    assert store.finish_delivery(reminder.id, status)
    return store.get(reminder.id)


def test_cancelling_a_repeat_asks_which(store):
    ReminderSetTool(store).execute(text="take my pills", when="every day at 9am")
    (first,) = store.pending()
    cancel = ReminderCancelTool(store)
    asked = cancel.execute(reminder="pills")
    assert not asked.success and "just the next one" in asked.content
    assert store.pending() == [first]

    skipped = cancel.execute(reminder="pills", repeats="next")
    assert skipped.success and "It goes on 09:00 " in skipped.content
    (second,) = store.pending()
    assert second.due_at > first.due_at
    # The number the user was given still works.
    assert second.id != first.id and second.number == first.id
    stopped = cancel.execute(reminder=str(first.id), repeats="all")
    assert stopped.success and "no longer repeats" in stopped.content
    assert store.pending() == []


def test_skipping_one_day_of_a_repeat(store):
    every_day = Repeat(tuple(range(7)), 9, 0)
    due = every_day.next_after(time.time())
    first = store.add("take my pills", due, repeat=every_day)
    cancel = ReminderCancelTool(store)
    is_today = datetime.fromtimestamp(due).date() == datetime.now().date()
    named, other = ("today", "tomorrow") if is_today else ("tomorrow", "today")

    refused = cancel.execute(reminder=f"{other}'s pills", repeats="all")
    assert not refused.success and "Nothing was skipped" in refused.content
    assert store.pending() == [first]
    skipped = cancel.execute(reminder=f"{named}'s pills")
    assert skipped.success and "Skipped" in skipped.content
    assert store.pending()[0].number == first.id


def test_a_day_picks_between_reminders(store):
    store.add("call mum", (datetime.now() + timedelta(days=1)).timestamp())
    later = store.add("call mum", (datetime.now() + timedelta(days=3)).timestamp())
    result = ReminderCancelTool(store).execute(reminder="tomorrow's call to mum")
    assert result.success
    assert store.pending() == [later]


def test_snooze_the_latest_or_by_words(store):
    _went_off(store, "cook dinner")
    _went_off(store, "call mum")
    tool = ReminderSetTool(store)
    result = tool.execute(text="last", when="10 minutes", snooze=True)
    assert result.success and "Snoozed until" in result.content
    (first,) = store.pending()
    assert first.text == "call mum" and abs(first.due_at - time.time() - 600) < 5
    # Again: it moves instead of going off twice.
    assert tool.execute(text="mum", when="for an hour", snooze=True).success
    (moved,) = store.pending()
    assert moved.id == first.id and abs(moved.due_at - time.time() - 3600) < 5
    assert tool.execute(text="the dinner reminder", when="", snooze=True).success
    assert {r.text for r in store.pending()} == {"call mum", "cook dinner"}


def test_snoozing_by_voice_lets_go_of_the_one_on_show(store, monkeypatch):
    from openjarvis.reminders import service

    let_go = []
    monkeypatch.setattr(service, "snoozed", lambda _store, r: let_go.append(r.text))
    _went_off(store, "call mum")
    tool = ReminderSetTool(store)
    assert tool.execute(text="last", when="10 minutes", snooze=True).success
    assert let_go == ["call mum"]


@pytest.mark.parametrize("text", ["last", "the last one", "the last reminder", "it"])
def test_snooze_takes_the_words_a_small_model_sends(store, text):
    _went_off(store, "call mum")
    result = ReminderSetTool(store).execute(
        text=text, when="for 10 minutes", snooze="true"
    )
    assert result.success
    assert [r.text for r in store.pending()] == ["call mum"]


def test_snooze_explains_when_there_is_nothing_to_snooze(store):
    tool = ReminderSetTool(store)
    nothing = tool.execute(text="last", when="10 minutes", snooze=True)
    assert not nothing.success and "nothing to snooze" in nothing.content
    _went_off(store, "cook dinner", MISSED)
    other = tool.execute(text="pills", when="10 minutes", snooze=True)
    assert not other.success and "cook dinner" in other.content
    unclear = tool.execute(text="last", when="a bit", snooze=True)
    assert not unclear.success and "Say how long" in unclear.content
    assert store.pending() == []


def test_capabilities_are_inventoried():
    assert DEFAULT_TOOL_CAPABILITIES["reminder_set"] == ["memory:write"]
    assert DEFAULT_TOOL_CAPABILITIES["reminder_list"] == ["memory:read"]
    assert DEFAULT_TOOL_CAPABILITIES["reminder_cancel"] == ["memory:write"]
