"""Repeating reminders: the words, the dates, and what the store keeps."""

from __future__ import annotations

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

import pytest

from openjarvis.core.events import EventBus, EventType
from openjarvis.reminders.repeats import (
    Repeat,
    RepeatError,
    RepeatTimeError,
    parse_repeat,
    split_repeat_request,
)
from openjarvis.reminders.service import ReminderService
from openjarvis.reminders.store import (
    CANCELLED,
    DONE,
    MISSED,
    PENDING,
    SENDING,
    ReminderStore,
)

DAILY = Repeat(tuple(range(7)), 9, 0)
WEEKDAYS = Repeat((0, 1, 2, 3, 4), 9, 0)


def not_soon() -> Repeat:
    """Every day, half a day from now, so no test runs into the next time."""
    return Repeat(tuple(range(7)), (datetime.now().hour + 12) % 24, 0)


def at(*when) -> float:
    return datetime(*when).timestamp()


@pytest.fixture
def store(tmp_path):
    store = ReminderStore(tmp_path / "reminders.db")
    yield store
    store.close()


@pytest.fixture
def london(monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("this system cannot change its time zone for a test")
    monkeypatch.setenv("TZ", "Europe/London")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


# ---- The words ----


@pytest.mark.parametrize(
    "text, meaning",
    [
        ("every day at 9am", "every day at 09:00"),
        ("every day at 10 to 6", "every day at 17:50"),
        ("every day at ten to seven", "every day at 18:50"),
        ("9am daily", "every day at 09:00"),
        ("everyday at 0800", "every day at 08:00"),
        ("every morning", "every day at 09:00"),
        ("every night at 11", "every day at 23:00"),
        ("every night at 12", "every day at 00:00"),
        ("every day at 9 in the evening", "every day at 21:00"),
        ("every day at 5", "every day at 17:00"),
        ("every weekday at 8", "every weekday at 08:00"),
        ("on weekdays at 8.30", "every weekday at 08:30"),
        ("Every Monday to Friday at 9", "every weekday at 09:00"),
        ("every friday at 3pm", "every Friday at 15:00"),
        ("every week on tuesday at noon", "every Tuesday at 12:00"),
        ("on mondays and thursdays at 6pm", "every Monday and Thursday at 18:00"),
        ("every mon, wed & fri at 7", "every Monday, Wednesday and Friday at 07:00"),
        ("every monday and every friday at 7", "every Monday and Friday at 07:00"),
        ("every weekend at 10", "every Saturday and Sunday at 10:00"),
        (
            "every saturday to monday at 10",
            "every Monday, Saturday and Sunday at 10:00",
        ),
    ],
)
def test_parse_repeat(text, meaning):
    repeat = parse_repeat(text)
    assert repeat.describe() == meaning
    assert Repeat.from_rule(repeat.rule) == repeat


@pytest.mark.parametrize(
    "text",
    [
        "every 30 minutes",
        "every hour",
        "twice a day",
        "every other day at 9",
        "every second monday at 9",
        "fortnightly",
        "every month on the 1st at 9",
        "every year on 1 january at 9",
        "every day at 9am and 9pm",
        "9am every day at 9pm",
        "every day at 9 until friday",
        "every day from tomorrow at 9",
        "every day except sunday at 9",
        "every morning at 9pm",
        "every friday night at 1",
        "every evening at 12",
        "every night at 9am",
        "every night at 5",
        "every morning at 12",
        "every day at 25:00",
        "every week at 9",
        "monday at 9",
        "every member",
    ],
)
def test_parse_repeat_refuses_the_rest(text):
    with pytest.raises(RepeatError, match="Nothing was set"):
        parse_repeat(text)


@pytest.mark.parametrize("text", ["every day", "every monday", "weekdays"])
def test_parse_repeat_asks_for_the_time(text):
    with pytest.raises(RepeatTimeError, match="at what time"):
        parse_repeat(text)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("to take my pills every day at 9am", ("take my pills", "every day at 9am")),
        ("to take my pills at 9am daily", ("take my pills", "at 9am daily")),
        ("every day at 9 to take my pills", ("take my pills", "every day at 9")),
        (
            "every weekday to check the post at 8",
            ("check the post", "every weekday at 8"),
        ),
        ("every morning about 8 to leave", ("leave", "every morning about 8")),
        (
            "to call mum on friday at 5 every week",
            ("call mum", "on friday at 5 every week"),
        ),
        ("every morning to stretch at 8", ("stretch", "every morning at 8")),
        ("to call mum on mondays at 5", ("call mum", "on mondays at 5")),
        # The tool says what is missing or cannot be done.
        ("to stretch every 30 minutes", ("stretch", "every 30 minutes")),
        ("daily to stretch", ("stretch", "daily")),
        ("to take vitamin 3 daily", ("take vitamin 3", "daily")),
        # Something else in the request could change the meaning.
        ("to email every member at 5", None),
        ("to email every member every day at 5", None),
        ("to send the weekly report at 5", None),
        ("to write my daily at 9", None),
        ("to take pills at 9am and 9pm every day", None),
        ("to take pills every day at 9am and 9pm", None),
        ("to take pills every day at 9 for a week", None),
        ("every day to take pills at 9 until friday", None),
        ("from tomorrow to take pills every day at 9", None),
        ("to leave at 6 every day at 5", None),
        ("to book a table for every friday at 7", None),
        # The repeat belongs to the task, or may do.
        ("at 9am to take my pills every day", None),
        ("at 5pm to tell bob the shop is closed on sundays", None),
        ("to watch the show that airs on fridays at 9pm", None),
        # The task still holds a time, an end or a number that is not a time.
        ("every morning to take pills at 7 with food", None),
        ("every morning to leave by 7:30", None),
        ("every evening to call mum 8pm", None),
        ("every evening to take pills around 9", None),
        ("every day at noon for pills", None),
        ("every day at 9 to take pills for 10 days", None),
        ("to take pills for 10 days every day at 9", None),
        ("every day at 9 to take pills until christmas", None),
        ("every day at 9 to take pills 5 times", None),
        ("every day at 9 to take pills except on holidays", None),
        ("every day at 9 to take pills and 9pm", None),
        ("to take pills 9am 9pm every day", None),
        ("to read Romans 8:28 daily", None),
        ("to check the job that runs every night at 9am tomorrow", None),
        ("every day at 9", None),
        ("again every day at 9", None),
        ("to call mum at 5", None),
    ],
)
def test_split_repeat_request(text, expected):
    assert split_repeat_request(f"remind me {text}") == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        (
            "Remind me to take Dad\u2019s Pills! every day at 9am",
            ("take Dad\u2019s Pills!", "every day at 9am"),
        ),
        (
            "remind me every day at 9am to say thank you",
            ("say thank you", "every day at 9am"),
        ),
        (
            "remind me every day at 9am to call the Bank now!",
            ("call the Bank now!", "every day at 9am"),
        ),
        (
            "remind me to ring Mum, Dad and Gran every sunday at 11am, thanks",
            ("ring Mum, Dad and Gran", "every sunday at 11am"),
        ),
        (
            "remind me every morning to check .env at 8",
            ("check .env", "every morning at 8"),
        ),
        ("remind me daily to write Thank You", ("write Thank You", "daily")),
        # A comma inside a word cannot be told from one between words.
        ("remind me to ring A,B every day at 9am", None),
    ],
)
def test_a_repeat_request_keeps_the_task_as_written(text, expected):
    assert split_repeat_request(text) == expected


def test_a_repeat_outside_a_request_is_left_alone():
    assert split_repeat_request("take my pills every day at 9am") is None


def test_long_requests_are_read_quickly():
    start = time.perf_counter()
    split_repeat_request("remind me every " + "mon and " * 24 + "x at 9")
    split_repeat_request("remind me to " + "at 9 every mon " * 12 + "x")
    assert time.perf_counter() - start < 1


# ---- The dates ----


def test_weekdays_skip_the_weekend():
    friday = at(2026, 12, 18, 9, 0)
    assert WEEKDAYS.next_after(friday - 1) == friday
    assert WEEKDAYS.next_after(friday) == at(2026, 12, 21, 9, 0)
    assert WEEKDAYS.latest_by(at(2026, 12, 20, 12, 0)) == friday


def test_one_day_a_week_is_a_week_apart():
    monday = Repeat((0,), 9, 0)
    assert monday.next_after(at(2026, 12, 21, 9, 0)) == at(2026, 12, 28, 9, 0)
    assert monday.latest_by(at(2026, 12, 28, 8, 59)) == at(2026, 12, 21, 9, 0)


@pytest.mark.parametrize("change", [(2027, 3, 27), (2027, 10, 30)])
def test_the_time_stays_when_the_clocks_change(london, change):
    first = at(*change, 9, 0)
    second = DAILY.next_after(first)
    assert datetime.fromtimestamp(second) == datetime(*change, 9) + timedelta(days=1)
    assert second - first in (23 * 3600, 25 * 3600)


def test_a_time_the_clocks_skip_goes_off_late_and_only_that_day(london):
    repeat = Repeat(tuple(range(7)), 1, 30)
    skipped = repeat.next_after(at(2027, 3, 27, 1, 30))
    assert datetime.fromtimestamp(skipped) == datetime(2027, 3, 28, 2, 30)
    after = repeat.next_after(skipped)
    assert datetime.fromtimestamp(after) == datetime(2027, 3, 29, 1, 30)


def test_a_time_that_happens_twice_goes_off_once(london):
    repeat = Repeat(tuple(range(7)), 1, 30)
    first = repeat.next_after(at(2027, 10, 30, 1, 30))
    assert datetime.fromtimestamp(first) == datetime(2027, 10, 31, 1, 30)
    after = repeat.next_after(first)
    assert datetime.fromtimestamp(after) == datetime(2027, 11, 1, 1, 30)


@pytest.mark.parametrize(
    "rule",
    [
        "FREQ=MONTHLY;BYMONTHDAY=1;BYHOUR=9;BYMINUTE=0",
        "FREQ=DAILY;INTERVAL=2;BYHOUR=9;BYMINUTE=0",
        "FREQ=DAILY",
        "FREQ=WEEKLY;BYDAY=XX;BYHOUR=9;BYMINUTE=0",
        "FREQ=DAILY;BYHOUR=99;BYMINUTE=0",
        "nonsense",
    ],
)
def test_an_unknown_rule_is_refused(rule):
    with pytest.raises(ValueError):
        Repeat.from_rule(rule)


# ---- The store and the service ----


def _series(store):
    with sqlite3.connect(store.path) as conn:
        rows = conn.execute("SELECT due_at, status FROM reminders ORDER BY id")
        found = [(datetime.fromtimestamp(due), status) for due, status in rows]
    conn.close()
    return found


def _service(store, clock, shown, **kwargs):
    return ReminderService(
        store,
        notifier=lambda r, footer: shown.append((r.text, footer)),
        clock=lambda: clock[0],
        **kwargs,
    )


def test_each_one_shown_adds_the_next(store):
    store.add("pills", at(2026, 12, 18, 9, 0), repeat=WEEKDAYS)
    clock, shown = [at(2026, 12, 18, 9, 0)], []
    service = _service(store, clock, shown)
    assert service.deliver_due() == 1
    assert service.deliver_due() == 0
    assert _series(store) == [
        (datetime(2026, 12, 18, 9), DONE),
        (datetime(2026, 12, 21, 9), PENDING),
    ]
    clock[0] = at(2026, 12, 21, 9, 0)
    assert service.deliver_due() == 1
    (third,) = store.pending()
    assert (third.id, third.number, third.series_id) == (3, 1, 1)


def test_a_week_with_the_pc_off_ends_in_one_notification(store):
    store.add("pills", at(2026, 12, 14, 9, 0), repeat=DAILY)
    shown, bus = [], EventBus(record_history=True)
    clock = [at(2026, 12, 21, 10, 0)]
    assert _service(store, clock, shown, bus=bus).deliver_due() == 1
    assert len(shown) == 1 and "Was due at 09:00 (Jarvis was not running)" in shown[0]
    events = [e for e in bus.history if e.event_type == EventType.REMINDER_DUE]
    assert len(events) == 1
    assert _series(store) == [
        (datetime(2026, 12, 14, 9), MISSED),
        (datetime(2026, 12, 21, 9), DONE),
        (datetime(2026, 12, 22, 9), PENDING),
    ]


def test_after_a_long_break_an_old_one_is_only_told_of(store):
    store.add("pills", at(2026, 12, 14, 9, 0), repeat=DAILY)
    shown = []
    clock = [at(2026, 12, 21, 22, 0)]
    assert _service(store, clock, shown).deliver_due() == 0
    # Its latest time, not the first of the week.
    missed = "Missed: was due at 09:00 on Mon 21 Dec (Jarvis was not running)"
    assert shown == [("pills", missed)]
    assert _series(store) == [
        (datetime(2026, 12, 14, 9), MISSED),
        (datetime(2026, 12, 22, 9), PENDING),
    ]


def test_a_failed_notification_keeps_its_place_in_the_series(store):
    first = store.add("pills", at(2026, 12, 21, 9, 0), repeat=DAILY)
    now = first.due_at
    assert store.start_delivery(first.id, now)
    assert store.retry_later(first.id, now + 30)
    assert [r.id for r in store.pending()] == [first.id]
    assert store.start_delivery(first.id, now + 30)
    assert store.finish_delivery(first.id, DONE, now + 30)
    assert [r.due_at for r in store.pending()] == [at(2026, 12, 22, 9, 0)]


def test_skipping_one_goes_on_with_the_next(store):
    first = store.add("pills", DAILY.next_after(time.time()), repeat=DAILY)
    assert store.cancel_pending(first.id)
    (second,) = store.pending()
    assert second.due_at == DAILY.next_after(first.due_at)
    assert store.get(first.id).status == CANCELLED
    assert not store.cancel_pending(first.id)
    assert store.cancel(second.id)
    assert len(store.pending()) == 1


def test_skipping_an_overdue_one_does_not_bring_up_another_old_one(store):
    due = DAILY.latest_by(time.time() - 3 * 86400)
    old = store.add("pills", due, repeat=DAILY)
    assert store.cancel(old.id)
    (following,) = store.pending()
    assert following.due_at > time.time()


def test_stopping_a_series_ends_it_with_its_snoozed_ones(store):
    first = store.add("pills", time.time() - 60, repeat=not_soon())
    other = store.add("dinner", time.time() + 600)
    assert store.start_delivery(first.id)
    assert store.finish_delivery(first.id)
    store.create_later(first.id, time.time() + 600)
    assert len(store.pending()) == 3
    assert store.stop_series(first.id)  # also with one that has been shown
    assert [r.id for r in store.pending()] == [other.id]
    assert not store.stop_series(first.id)
    assert not store.stop_series(other.id)


def test_stopping_while_one_is_being_shown_adds_no_next(store):
    first = store.add("pills", time.time() - 60, repeat=not_soon())
    assert store.start_delivery(first.id)
    assert store.stop_series(first.id)
    assert store.get(first.id).status == SENDING
    assert store.finish_delivery(first.id)
    assert store.get(first.id).status == DONE
    assert store.pending() == []


def test_a_stopped_one_is_not_tried_again(store):
    first = store.add("pills", at(2026, 12, 21, 9, 0), repeat=DAILY)

    def stopped_while_failing(_reminder, _footer):
        assert store.stop_series(first.id)
        raise RuntimeError("no toast")

    service = ReminderService(
        store, notifier=stopped_while_failing, clock=lambda: first.due_at
    )
    assert service.deliver_due() == 0
    assert store.get(first.id).status == CANCELLED
    assert store.pending() == []


def test_a_snoozed_one_and_the_next_are_one_notification(store):
    """Snoozed to late evening, and Jarvis closed until after the next time."""
    first = store.add("pills", at(2026, 12, 20, 9, 0), repeat=DAILY)
    assert store.start_delivery(first.id, first.due_at)
    assert store.finish_delivery(first.id, DONE, first.due_at)
    later = store.create_later(first.id, time.time() + 600)
    with sqlite3.connect(store.path) as conn:
        conn.execute(
            "UPDATE reminders SET due_at = ? WHERE id = ?",
            (at(2026, 12, 20, 23, 0), later.id),
        )
    conn.close()
    shown = []
    clock = [at(2026, 12, 21, 9, 30)]
    assert _service(store, clock, shown).deliver_due() == 1
    assert "09:00" in shown[0][1]
    assert store.get(later.id).status == MISSED
    assert [r.due_at for r in store.pending()] == [at(2026, 12, 22, 9, 0)]


def test_a_snooze_leaves_the_series_alone(store):
    first = store.add("pills", time.time() - 60, repeat=not_soon())
    assert store.start_delivery(first.id)
    assert store.finish_delivery(first.id)
    (regular,) = store.pending()
    later = store.create_later(first.id, time.time() + 600)
    assert later.repeat_rule is None and later.number == later.id
    assert store.get(regular.id) == regular
    assert store.start_delivery(later.id, later.due_at)
    assert store.finish_delivery(later.id, DONE, later.due_at)
    assert store.pending() == [regular]


def test_a_snooze_until_the_next_time_does_not_go_off_twice(store):
    first = store.add("pills", time.time() - 60, repeat=not_soon())
    assert store.start_delivery(first.id)
    assert store.finish_delivery(first.id)
    (regular,) = store.pending()
    assert store.create_later(first.id, regular.due_at) == regular
    assert store.pending() == [regular]
    moved = store.create_later(first.id, time.time() + 300)
    assert store.create_later(first.id, regular.due_at) == regular
    assert store.pending() == [regular]
    assert store.get(moved.id).status == CANCELLED


def test_a_crash_while_ending_one_loses_nothing(store, monkeypatch):
    first = store.add("pills", at(2026, 12, 21, 9, 0), repeat=DAILY)
    assert store.start_delivery(first.id, first.due_at)

    def crash(*_args):
        raise RuntimeError("stopped")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_add_next", crash)
        with pytest.raises(RuntimeError):
            store.finish_delivery(first.id, DONE, first.due_at)
    assert store.get(first.id).status == SENDING
    assert store.finish_delivery(first.id, DONE, first.due_at)
    assert [r.due_at for r in store.pending()] == [at(2026, 12, 22, 9, 0)]


def test_two_programs_ending_one_add_one_next(tmp_path):
    path = tmp_path / "reminders.db"
    stores = ReminderStore(path), ReminderStore(path)
    first = stores[0].add("pills", time.time() + 600, repeat=not_soon())
    start = Barrier(2)

    def skip(store):
        start.wait()
        return store.cancel(first.id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(skip, stores)) == [False, True]
    assert len(stores[0].pending()) == 1
    for store in stores:
        store.close()


def test_a_rule_from_a_newer_version_still_goes_off(store, caplog):
    first = store.add("rent", at(2026, 12, 21, 9, 0), repeat=DAILY)
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE reminders SET repeat_rule = 'FREQ=MONTHLY;BYMONTHDAY=1'")
    conn.close()
    shown = []
    assert _service(store, [first.due_at], shown).deliver_due() == 1
    assert store.pending() == []
    assert "cannot read" in caplog.text


# ---- Databases from before ----

_OLD = """
CREATE TABLE reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    due_at     REAL NOT NULL,
    created_at REAL NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending',
    fired_at   REAL,
    source     TEXT NOT NULL DEFAULT ''{more}
);
CREATE INDEX reminders_due ON reminders (status, due_at);
INSERT INTO reminders (id, text, due_at, created_at, status, fired_at, source) VALUES
    (3, 'waiting', 5000000000.5, 1, 'pending', NULL, 'jarvis'),
    (4, 'shown', 20, 2, 'done', 21, 'jarvis'),
    (5, 'missed', 30, 3, 'missed', 31, ''),
    (7, 'shown again', 40, 4, 'cancelled', 41, 'later:4');
"""
_RETRIES = ",\n    attempts INTEGER NOT NULL DEFAULT 0,\n    retry_at REAL"
_OLD_COLUMNS = "id, text, due_at, created_at, status, fired_at, source"


def _old_database(path, more):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL")  # as every version has set it
    conn.executescript(_OLD.format(more=more))
    before = conn.execute(f"SELECT {_OLD_COLUMNS} FROM reminders").fetchall()
    conn.close()
    return before


@pytest.mark.parametrize("more", ["", _RETRIES])
def test_an_old_database_keeps_every_reminder(tmp_path, more):
    path = tmp_path / "reminders.db"
    before = _old_database(path, more)
    start = Barrier(4)

    def open_store(_):
        start.wait()
        return ReminderStore(path)

    # The server, a chat window and others can open it at the same moment.
    with ThreadPoolExecutor(max_workers=4) as pool:
        stores = list(pool.map(open_store, range(4)))
    store = stores[0]
    conn = sqlite3.connect(path)
    after = conn.execute(f"SELECT {_OLD_COLUMNS} FROM reminders").fetchall()
    conn.close()
    assert after == before
    (waiting,) = store.pending()
    assert (waiting.repeat_rule, waiting.series_id, waiting.number) == (None, None, 3)
    # Old ones work as before, and new ones can repeat.
    assert store.cancel(waiting.id) and store.pending() == []
    assert store.create_later(4, time.time() + 600).text == "shown"
    added = store.add("pills", time.time() + 60, repeat=DAILY)
    assert added.number == added.id == 9
    for each in stores:
        each.close()


def test_the_version_before_can_still_read_the_new_database(store):
    """Going back to an older Jarvis shows the next one, then stops repeating."""
    store.add("pills", time.time() - 60, repeat=not_soon())
    conn = sqlite3.connect(store.path)
    conn.execute(
        "INSERT INTO reminders (text, due_at, created_at, status, source)"
        " VALUES ('old', 1, 1, 'pending', '')"
    )
    conn.execute(
        "UPDATE reminders SET status = 'done', fired_at = 2, retry_at = NULL"
        " WHERE id = 1"
    )
    conn.commit()
    conn.close()
    assert [r.text for r in store.pending()] == ["old"]
