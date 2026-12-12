"""Tests for the reminder tools, on a temporary store."""

from __future__ import annotations

import time
from datetime import datetime, timedelta

import pytest

from openjarvis.reminders.store import ReminderStore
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
        text="x", when=past.strftime("today at %H:%M")
    )
    assert not result.success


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


def test_cancel_asks_when_ambiguous(store):
    setter = ReminderSetTool(store)
    setter.execute(text="call mum", when="in 1 hour")
    setter.execute(text="call dad", when="in 2 hours")
    result = ReminderCancelTool(store).execute(reminder="call")
    assert not result.success and "Say the number" in result.content
    assert len(store.pending()) == 2


def test_capabilities_are_inventoried():
    assert DEFAULT_TOOL_CAPABILITIES["reminder_set"] == ["memory:write"]
    assert DEFAULT_TOOL_CAPABILITIES["reminder_list"] == ["memory:read"]
    assert DEFAULT_TOOL_CAPABILITIES["reminder_cancel"] == ["memory:write"]
