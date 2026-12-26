"""Tests for reminder time parsing (pure, fixed clock)."""

from __future__ import annotations

import time
from datetime import datetime

import pytest

from openjarvis.reminders.timeparse import (
    DateError,
    TimeParseError,
    TimePassedError,
    VagueTimeError,
    describe_due,
    find_last_day,
    find_loose_end,
    find_repeat,
    parse_snooze,
    parse_when,
    split_reminder_request,
    time_parts,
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
        ("quarter to 5pm", datetime(2026, 11, 23, 16, 45)),
        ("quarter to 12am", datetime(2026, 11, 23, 23, 45)),
        ("quarter to 1", datetime(2026, 11, 24, 12, 45)),
        ("at 10 to 6", datetime(2026, 11, 23, 17, 50)),
        ("by 20 to 6pm", datetime(2026, 11, 23, 17, 40)),
        ("tonight at 5 to 9", datetime(2026, 11, 23, 20, 55)),
        ("tomorrow at 10 to 6", datetime(2026, 11, 24, 17, 50)),
        ("10 past 5", datetime(2026, 11, 23, 17, 10)),
        ("7 minutes to 6", datetime(2026, 11, 23, 17, 53)),
        ("at ten to 7", datetime(2026, 11, 23, 18, 50)),
        ("at ten to seven", datetime(2026, 11, 23, 18, 50)),
        ("ten to 7", datetime(2026, 11, 23, 18, 50)),
        ("tomorrow at twenty-five to 7pm", datetime(2026, 11, 24, 18, 35)),
        ("half past eight", datetime(2026, 11, 23, 20, 30)),
        ("five past twelve", datetime(2026, 11, 24, 12, 5)),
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
    "phrase, expected",
    [
        ("at 12 tonight", datetime(2026, 11, 24, 0, 0)),
        ("midnight tonight", datetime(2026, 11, 24, 0, 0)),
        ("today at midnight", datetime(2026, 11, 24, 0, 0)),
        ("this evening at 12", datetime(2026, 11, 24, 0, 0)),
        ("quarter to 12 tonight", datetime(2026, 11, 23, 23, 45)),
        ("half past 12 tonight", datetime(2026, 11, 24, 0, 30)),
        ("1 tonight", datetime(2026, 11, 24, 1, 0)),
        ("1am tonight", datetime(2026, 11, 24, 1, 0)),
        ("tonight at 1pm", datetime(2026, 11, 24, 1, 0)),
        ("12pm tonight", datetime(2026, 11, 24, 0, 0)),
        ("tomorrow night at 2pm", datetime(2026, 11, 25, 2, 0)),
        ("tonight at 5pm", datetime(2026, 11, 23, 17, 0)),
        ("tonight at 11pm", datetime(2026, 11, 23, 23, 0)),
        ("tonight at 0030", datetime(2026, 11, 24, 0, 30)),
        ("tonight at 5", datetime(2026, 11, 23, 17, 0)),
        ("tomorrow night at 12", datetime(2026, 11, 25, 0, 0)),
        ("friday night at 12", datetime(2026, 11, 28, 0, 0)),
        ("friday night at 1am", datetime(2026, 11, 28, 1, 0)),
        ("friday night at 11", datetime(2026, 11, 27, 23, 0)),
        ("24 december in the night at 2", datetime(2026, 12, 25, 2, 0)),
    ],
)
def test_after_midnight_belongs_to_the_night_before(phrase, expected):
    assert parse_when(phrase, NOW) == expected


def test_the_night_that_has_begun():
    half_past_midnight = datetime(2026, 11, 24, 0, 30)
    assert parse_when("tonight at 2", half_past_midnight) == datetime(2026, 11, 24, 2)
    assert parse_when("12 tonight", half_past_midnight) == datetime(2026, 11, 25)
    assert parse_when("tonight at 9", half_past_midnight) == datetime(2026, 11, 24, 21)


@pytest.mark.parametrize(
    "phrase, expected",
    [
        ("5 minutes before 3pm", datetime(2026, 11, 23, 14, 55)),
        ("half an hour before 5", datetime(2026, 11, 23, 16, 30)),
        ("an hour and a half before 6pm", datetime(2026, 11, 23, 16, 30)),
        ("an hour before friday at 3pm", datetime(2026, 11, 27, 14, 0)),
        ("10 minutes after noon tomorrow", datetime(2026, 11, 24, 12, 10)),
        ("2 days before 24 december", datetime(2026, 12, 22, 9, 0)),
        ("at about 5pm", datetime(2026, 11, 23, 17, 0)),
    ],
)
def test_time_before_or_after_another(phrase, expected):
    assert parse_when(phrase, NOW) == expected


def test_before_and_after_a_time_that_is_near():
    with pytest.raises(TimePassedError):
        parse_when("5 minutes before 3pm", datetime(2026, 11, 23, 14, 57))
    just_after = datetime(2026, 11, 23, 15, 5)
    assert parse_when("10 minutes after 3", just_after) == datetime(
        2026, 11, 23, 15, 10
    )


@pytest.mark.parametrize(
    "phrase", ["before 5pm", "after 5", "between 3 and 4pm", "5 or 6pm", "3-4pm"]
)
def test_more_than_one_time_is_refused(phrase):
    with pytest.raises(VagueTimeError):
        parse_when(phrase, NOW)


@pytest.mark.parametrize(
    "phrase",
    ["5 minutes before friday", "5 minutes before the meeting", "this evening at 2"],
)
def test_incomplete_or_contradicting_times_are_refused(phrase):
    with pytest.raises(TimeParseError):
        parse_when(phrase, NOW)


def test_hours_are_counted_across_a_clock_change(monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("the time zone can only be changed on POSIX")
    monkeypatch.setenv("TZ", "Europe/London")
    time.tzset()
    try:
        # The clocks go forward at 01:00 on 28 March 2027 and back on 31 October.
        spring = datetime(2027, 3, 27, 23, 30)
        assert parse_when("in 3 hours", spring) == datetime(2027, 3, 28, 3, 30)
        assert parse_when("in 1 day", spring) == datetime(2027, 3, 28, 23, 30)
        autumn = datetime(2027, 10, 31, 0, 30)
        due = parse_when("in 90 minutes", autumn)
        assert due.timestamp() - autumn.timestamp() == 90 * 60
    finally:
        monkeypatch.undo()
        time.tzset()


@pytest.mark.parametrize(
    "request_text, task, due, phrase",
    [
        (
            "remind me to go to bed at 12 tonight",
            "go to bed",
            datetime(2026, 11, 24, 0, 0),
            "at 12 tonight",
        ),
        (
            "remind me to join the call 5 minutes before 3pm",
            "join the call",
            datetime(2026, 11, 23, 14, 55),
            "5 minutes before 3pm",
        ),
        (
            "remind me to leave an hour before 5pm",
            "leave",
            datetime(2026, 11, 23, 16, 0),
            "an hour before 5pm",
        ),
        (
            "set a reminder to call mum for 7pm",
            "call mum",
            datetime(2026, 11, 23, 19, 0),
            "for 7pm",
        ),
    ],
)
def test_whole_requests_near_another_time(request_text, task, due, phrase):
    assert split_reminder_request(request_text, NOW) == (task, due, phrase)


@pytest.mark.parametrize(
    "request_text",
    [
        "remind me to send the form before 5pm",
        "remind me to eat after 6pm",
        "remind me to ring dad between 3 and 4pm",
        "remind me to ring dad 5 or 6pm",
        "remind me to work until 5pm",
        "remind me to book a table for 7pm",
        "remind me to bake the cake for 20 minutes",
        "remind me to leave 10 minutes before the train at 5pm",
        "remind me tomorrow to join the call 5 minutes before 3pm",
    ],
)
def test_a_time_that_is_not_when_to_remind_goes_to_the_model(request_text):
    assert split_reminder_request(request_text, NOW) is None


@pytest.mark.parametrize(
    "text, loose",
    [
        ("join the call 5 minutes before", "5 minutes before"),
        ("ring dad between 3 and", "between 3 and"),
        ("ring dad 5 or", "5 or"),
        ("eat after", "after"),
        ("ring the kids I look after", None),
        ("buy milk and eggs", None),
        ("read chapter 5", None),
    ],
)
def test_find_loose_end(text, loose):
    assert find_loose_end(text) == loose


# Monday 23 November 2026, 14:00
@pytest.mark.parametrize(
    "phrase, expected",
    [
        ("1 January at 9am", datetime(2027, 1, 1, 9, 0)),
        ("on 1st of January at 9am", datetime(2027, 1, 1, 9, 0)),
        ("the 1st of Jan at 9", datetime(2027, 1, 1, 9, 0)),
        ("Jan 1", datetime(2027, 1, 1, 9, 0)),
        ("January the 1st at 1630", datetime(2027, 1, 1, 16, 30)),
        ("Friday, 1 January 2027, at 9am", datetime(2027, 1, 1, 9, 0)),
        ("fri 1 jan 9am", datetime(2027, 1, 1, 9, 0)),
        ("at 6pm on the 24th", datetime(2026, 11, 24, 18, 0)),
        ("on the 24 at 6pm", datetime(2026, 11, 24, 18, 0)),
        ("the 24th in the evening", datetime(2026, 11, 24, 18, 0)),
        ("the 20th", datetime(2026, 12, 20, 9, 0)),
        ("the 31st at 3", datetime(2026, 12, 31, 15, 0)),
        ("24/12 at 6", datetime(2026, 12, 24, 18, 0)),
        ("24/12/2026 6pm", datetime(2026, 12, 24, 18, 0)),
        ("1/2/27 at noon", datetime(2027, 2, 1, 12, 0)),
        ("2026-12-24 at 6pm", datetime(2026, 12, 24, 18, 0)),
        ("22 november at 9am", datetime(2027, 11, 22, 9, 0)),
        ("23 november at 4", datetime(2026, 11, 23, 16, 0)),
        ("23 november 2027 at 9am", datetime(2027, 11, 23, 9, 0)),
        ("29 february at 9am", datetime(2028, 2, 29, 9, 0)),
        ("24 december 2027", datetime(2027, 12, 24, 9, 0)),
        ("24 december 2030", datetime(2026, 12, 24, 20, 30)),
        ("24 december 2030 at 9am", datetime(2030, 12, 24, 9, 0)),
        ("in 3 days at 9am", datetime(2026, 11, 26, 9, 0)),
        ("in 2 weeks at 5pm", datetime(2026, 12, 7, 17, 0)),
        ("the day after tomorrow at 5", datetime(2026, 11, 25, 17, 0)),
        ("tmr at 5pm", datetime(2026, 11, 24, 17, 0)),
        ("on fri at 3", datetime(2026, 11, 27, 15, 0)),
        ("by friday", datetime(2026, 11, 27, 9, 0)),
    ],
)
def test_parse_when_reads_dates(phrase, expected):
    assert parse_when(phrase, NOW) == expected


def test_a_date_near_the_end_of_the_year_is_in_the_next_one():
    new_years_eve = datetime(2026, 12, 31, 23, 30)
    assert parse_when("the 1st at 9am", new_years_eve) == datetime(2027, 1, 1, 9, 0)
    assert parse_when("31/12 at 11:45pm", new_years_eve) == datetime(
        2026, 12, 31, 23, 45
    )
    assert parse_when("30 december", new_years_eve) == datetime(2027, 12, 30, 9, 0)


@pytest.mark.parametrize(
    "phrase, message",
    [
        ("monday 1 january at 9am", "1 January 2027 is a Friday, not a Monday."),
        ("wed the 24th", "24 November 2026 is a Tuesday, not a Wednesday."),
        ("30 february", "does not exist"),
        ("29 february 2027", "does not exist"),
        ("12/24 at 6pm", "does not exist"),
        ("the 32nd", "does not exist"),
    ],
)
def test_wrong_dates_are_refused(phrase, message):
    with pytest.raises(DateError, match=message):
        parse_when(phrase, NOW)


@pytest.mark.parametrize(
    "phrase",
    [
        "22 november 2026 at 9am",
        "23 november at 9am",
        "the 23rd at 1pm",
        "today at 9am",
    ],
)
def test_dates_that_are_over_are_refused(phrase):
    with pytest.raises(TimePassedError):
        parse_when(phrase, NOW)


@pytest.mark.parametrize(
    "phrase",
    [
        "buy 2",
        "at 25",
        "16:70",
        "",
        "later",
        "today at 1pm",
        "every hour",
        "sun at 5",
        "may 5pm",
        "2026-13-01",
        "tomorrow at 5 friday",
        "in 20 minutes at 5",
        # From one until the other, or neither.
        "10 to 6",
        "ten to six",
        "from ten to six",
        "9 to 5",
        "at 9 to 5",
        "at 7 to 6",
        "at 10 to 25",
    ],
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
            "remind me at 10 to 6 to call mum",
            "call mum",
            datetime(2026, 11, 23, 17, 50),
        ),
        # A reminder has one time, so this is no span.
        (
            "remind me 10 to 6 to call mum",
            "call mum",
            datetime(2026, 11, 23, 17, 50),
        ),
        (
            "remind me to call mum at ten to seven",
            "call mum",
            datetime(2026, 11, 23, 18, 50),
        ),
        (
            "remind me at quarter to 6pm to call mum",
            "call mum",
            datetime(2026, 11, 23, 17, 45),
        ),
        (
            "remind me to call mum tomorrow at 10 past 5",
            "call mum",
            datetime(2026, 11, 24, 17, 10),
        ),
        (
            "remind me at 10 to call 6 people",
            "call 6 people",
            datetime(2026, 11, 23, 22, 0),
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
        (
            "remind me to pay rent on 1 January at 9am",
            "pay rent",
            datetime(2027, 1, 1, 9, 0),
        ),
        (
            "remind me to pay rent at 9am on Friday, 1 January",
            "pay rent",
            datetime(2027, 1, 1, 9, 0),
        ),
        (
            "remind me to call mum on the 24th at 6pm",
            "call mum",
            datetime(2026, 11, 24, 18, 0),
        ),
        (
            "set a reminder for the 24th at 6pm to call mum",
            "call mum",
            datetime(2026, 11, 24, 18, 0),
        ),
        # The day before the task and the time after it.
        (
            "remind me on 1 January to pay rent at 9am",
            "pay rent",
            datetime(2027, 1, 1, 9, 0),
        ),
        (
            "remind me tomorrow to call mum at 5pm",
            "call mum",
            datetime(2026, 11, 24, 17, 0),
        ),
        (
            "remind me to call mum the day after tomorrow at 5pm",
            "call mum",
            datetime(2026, 11, 25, 17, 0),
        ),
        # A day or time that belongs to the task stays in it.
        (
            "remind me on friday to email about the 24th",
            "email about the 24th",
            datetime(2026, 11, 27, 9, 0),
        ),
        (
            "remind me at 5 to leave at 6",
            "leave at 6",
            datetime(2026, 11, 23, 17, 0),
        ),
        (
            "remind me to book flights for 1 january in 20 minutes",
            "book flights for 1 january",
            datetime(2026, 11, 23, 14, 20),
        ),
        (
            "remind me to prepare for monday's lecture at 5pm",
            "prepare for monday's lecture",
            datetime(2026, 11, 23, 17, 0),
        ),
        (
            "remind me to sit in the sun at 5",
            "sit in the sun",
            datetime(2026, 11, 23, 17, 0),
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
        "remind me on friday",
        # A day the parser cannot place, or that disagrees.
        "remind me to pay rent on monday 1 january at 9am",
        "remind me to call mum on 30 february at 9am",
        "remind me to call mum next week at 5pm",
        "remind me to call mum a week on friday at 5",
        "remind me to call mum on christmas day at 9am",
        "remind me to call mum on the first of january at 9am",
        "remind me to pay rent before 1 january at 9am",
        "remind me at 9am to pay rent on 1 january",
        "remind me to call mum today at 1pm",
        "remind me to call mum on 24.12 at 6pm",
        "remind me to call mum on 24-12 at 6pm",
        "remind me to call mum on new year's day at 9am",
        "remind me to call mum the week after next at 5",
        "remind me the night before the exam at 8pm",
        "remind me to pack the evening before the trip at 6pm",
        "remind me to call mum 3 days from now at 5",
        "remind me to call mum within 3 days at 5",
        "remind me to call mum in a month at 5",
        "remind me to read chapter 3/4 at 5",
        # The day is part of the task, so there is no time.
        "remind me to book a table for the 24th",
        # Repeats, and words that could be one.
        "remind me to take my pills every day at 9am",
        "remind me to take my pills at 9am daily",
        "remind me to stretch every 30 minutes",
        "remind me to email every member at 5",
        "remind me to send the weekly report at 5",
        "remind me to finish 3rd",
        "remind me to be kind 24/7",
        # From one time until another.
        "remind me at 9 to 5 to work",
        "remind me 9 to 5 to work",
        "remind me to ring the shop, open 10 to 6",
        "remind me 5 to 7 times to drink",
        "remind me at 5:30 to 6 to rest",
        "remind me at 10 to 6 call mum",
        "remind me at 10 to 6: call mum",
        "what time is it",
    ],
)
def test_split_reminder_request_leaves_unclear_ones(text):
    assert split_reminder_request(text, NOW) is None


@pytest.mark.parametrize(
    "text, repeats",
    [
        ("take my pills every day", True),
        ("stretch every", True),
        ("stretch every other friday", True),
        ("take my pills twice a day", True),
        ("write in my diary daily", True),
        ("email every member", False),
        ("send the weekly report", False),
        ("give each child a snack", False),
        ("read every day's notes", False),
    ],
)
def test_find_repeat(text, repeats):
    assert bool(find_repeat(text)) is repeats


@pytest.mark.parametrize(
    "text, day",
    [
        ("pay rent on 1 January", "on 1 january"),
        ("call mum tomorrow", "tomorrow"),
        ("call mum next friday", "next friday"),
        ("book flights for 1 January", None),
        ("hand in the essay due friday", None),
        ("cook dinner", None),
    ],
)
def test_find_last_day(text, day):
    assert find_last_day(text) == day


def test_time_parts():
    assert time_parts("at 9am") == (False, True)
    assert time_parts("on 1 january") == (True, False)
    assert time_parts("tomorrow at 9") == (True, True)
    assert time_parts("in 20 minutes") == (True, True)


def test_describe_due():
    assert describe_due(datetime(2026, 11, 23, 16, 30), NOW) == "16:30 today"
    assert describe_due(datetime(2026, 11, 24, 9, 0), NOW) == "09:00 tomorrow"
    assert describe_due(datetime(2026, 11, 27, 9, 0), NOW) == "09:00 on Friday"
    assert (
        describe_due(datetime(2026, 12, 7, 9, 0), NOW) == "09:00 on Monday 7 December"
    )
    assert (
        describe_due(datetime(2027, 1, 1, 9, 0), NOW)
        == "09:00 on Friday 1 January 2027"
    )


@pytest.mark.parametrize(
    "text, due",
    [
        ("10", datetime(2026, 11, 23, 14, 10)),
        ("for an hour", datetime(2026, 11, 23, 15, 0)),
        ("until 5", datetime(2026, 11, 23, 17, 0)),
        ("till tomorrow at 9", datetime(2026, 11, 24, 9, 0)),
    ],
)
def test_parse_snooze(text, due):
    assert parse_snooze(text, NOW) == due


@pytest.mark.parametrize(
    "text, task, phrase",
    [
        # The task is the end of the message: every word and mark of it is kept.
        ("remind me at 5pm to write thank you", "write thank you", "at 5pm"),
        ("remind me at 5pm to say please", "say please", "at 5pm"),
        ("remind me at 5pm to call the bank now!", "call the bank now!", "at 5pm"),
        ("remind me in 10 minutes to try Hunter2?", "try Hunter2?", "in 10 minutes"),
        ("Remind me at 5pm to ask Dana: why?", "ask Dana: why?", "at 5pm"),
        # A time follows it, so what comes after the time is not the task.
        ("remind me to write thank you at 5pm", "write thank you", "at 5pm"),
        (
            "remind me to write thank you at 5pm, thank you!",
            "write thank you",
            "at 5pm",
        ),
        ("remind me to call Mum, at 5pm please", "call Mum", "at 5pm"),
        ("remind me to ask why? at 5pm.", "ask why?", "at 5pm"),
        ("remind me to open .env at 5pm", "open .env", "at 5pm"),
        (
            "remind me to use Sarah\u2019s Code at 5pm",
            "use Sarah\u2019s Code",
            "at 5pm",
        ),
        ("remind me tomorrow to say Thanks at 5pm", "say Thanks", "tomorrow at 5pm"),
    ],
)
def test_a_reminder_request_keeps_the_task_as_written(text, task, phrase):
    got = split_reminder_request(text, NOW)
    assert got is not None
    assert (got[0], got[2]) == (task, phrase)
