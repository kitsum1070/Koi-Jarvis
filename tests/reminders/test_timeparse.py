"""Tests for reminder time parsing (pure, fixed clock)."""

from __future__ import annotations

from datetime import datetime

import pytest

from openjarvis.reminders.timeparse import (
    TimeParseError,
    describe_due,
    parse_when,
    split_reminder_request,
)

# Monday 23 November 2026, 14:00
NOW = datetime(2026, 11, 23, 14, 0)


@pytest.mark.parametrize(
    "phrase, expected",
    [
        ("1630", datetime(2026, 11, 23, 16, 30)),
        ("16:30", datetime(2026, 11, 23, 16, 30)),
        ("4:30pm", datetime(2026, 11, 23, 16, 30)),
        ("4.30 p.m.", datetime(2026, 11, 23, 16, 30)),
        ("at 4", datetime(2026, 11, 23, 16, 0)),
        ("at 9", datetime(2026, 11, 23, 21, 0)),
        ("at 1", datetime(2026, 11, 24, 13, 0)),
        ("half past 4", datetime(2026, 11, 23, 16, 30)),
        ("quarter to 5", datetime(2026, 11, 23, 16, 45)),
        ("in 20 minutes", datetime(2026, 11, 23, 14, 20)),
        ("in an hour and a half", datetime(2026, 11, 23, 15, 30)),
        ("in half an hour", datetime(2026, 11, 23, 14, 30)),
        ("in 1h 30m", datetime(2026, 11, 23, 15, 30)),
        ("5 mins", datetime(2026, 11, 23, 14, 5)),
        ("tomorrow", datetime(2026, 11, 24, 9, 0)),
        ("tomorrow at 9", datetime(2026, 11, 24, 9, 0)),
        ("tomorrow at 3", datetime(2026, 11, 24, 15, 0)),
        ("at 4pm tomorrow", datetime(2026, 11, 24, 16, 0)),
        ("tonight at 8", datetime(2026, 11, 23, 20, 0)),
        ("this evening", datetime(2026, 11, 23, 18, 0)),
        ("on friday at 3", datetime(2026, 11, 27, 15, 0)),
        ("monday at 10", datetime(2026, 11, 30, 10, 0)),
        ("next monday", datetime(2026, 11, 30, 9, 0)),
        ("at 13:00", datetime(2026, 11, 24, 13, 0)),
        ("noon", datetime(2026, 11, 24, 12, 0)),
        ("2026-11-25 10:00", datetime(2026, 11, 25, 10, 0)),
    ],
)
def test_parse_when(phrase, expected):
    assert parse_when(phrase, NOW) == expected


@pytest.mark.parametrize(
    "phrase", ["buy 2", "at 25", "16:70", "", "later", "today at 1pm", "every hour"]
)
def test_parse_when_rejects(phrase):
    with pytest.raises(TimeParseError):
        parse_when(phrase, NOW)


@pytest.mark.parametrize(
    "text, task, due",
    [
        (
            "Remind me to cook dinner at 1630",
            "cook dinner",
            datetime(2026, 11, 23, 16, 30),
        ),
        (
            "remind me at 1630 to cook dinner",
            "cook dinner",
            datetime(2026, 11, 23, 16, 30),
        ),
        (
            "remind me in 10 minutes to check the oven",
            "check the oven",
            datetime(2026, 11, 23, 14, 10),
        ),
        (
            "remind me to take 2 pills at 9",
            "take 2 pills",
            datetime(2026, 11, 23, 21, 0),
        ),
        (
            "set a reminder for 5pm to call mum",
            "call mum",
            datetime(2026, 11, 23, 17, 0),
        ),
        (
            "remind me tomorrow at 9 to submit the coursework",
            "submit the coursework",
            datetime(2026, 11, 24, 9, 0),
        ),
        (
            "Jarvis, remind me to drink water in 30 mins please",
            "drink water",
            datetime(2026, 11, 23, 14, 30),
        ),
    ],
)
def test_split_reminder_request(text, task, due):
    got = split_reminder_request(text, NOW)
    assert got is not None
    assert got[0] == task
    assert got[1] == due


@pytest.mark.parametrize(
    "text",
    [
        "remind me to stretch every hour",
        "remind me to buy 2",
        "remind me",
        "what time is it",
    ],
)
def test_split_reminder_request_leaves_unclear_ones(text):
    assert split_reminder_request(text, NOW) is None


def test_describe_due():
    assert describe_due(datetime(2026, 11, 23, 16, 30), NOW) == "16:30 today"
    assert describe_due(datetime(2026, 11, 24, 9, 0), NOW) == "09:00 tomorrow"
    assert describe_due(datetime(2026, 11, 27, 9, 0), NOW) == "09:00 on Friday"
    assert (
        describe_due(datetime(2026, 12, 7, 9, 0), NOW) == "09:00 on Monday 7 December"
    )
