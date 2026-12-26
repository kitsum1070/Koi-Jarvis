"""What a restored reminders database keeps from the one it replaces."""

from __future__ import annotations

import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime

import pytest

from openjarvis.reminders.carry_over import carry_over
from openjarvis.reminders.repeats import Repeat
from openjarvis.reminders.store import CANCELLED, DONE, PENDING, ReminderStore

DAILY = Repeat(tuple(range(7)), 9, 0)
MONDAY = datetime(2026, 12, 21, 9, 0).timestamp()
HOUR = 3600.0
DAY = 24 * HOUR


class Data:
    """A store, and the copy of it that a backup made."""

    def __init__(self, folder) -> None:
        self.folder = folder
        self.store = ReminderStore(folder / "now.db")

    def back_up(self) -> None:
        self.store.close()
        shutil.copyfile(self.folder / "now.db", self.folder / "backup.db")
        self.store = ReminderStore(self.folder / "now.db")

    def show(self, reminder, when: float) -> None:
        assert self.store.start_delivery(reminder.id, when)
        assert self.store.finish_delivery(reminder.id, DONE, when)

    def restore(self, now: float) -> ReminderStore:
        self.store.close()
        backup, current = self.folder / "backup.db", self.folder / "now.db"
        with (
            closing(sqlite3.connect(backup)) as restored,
            closing(sqlite3.connect(current)) as replaced,
        ):
            highest = replaced.execute("SELECT MAX(seq) FROM sqlite_sequence")
            restored.execute("UPDATE sqlite_sequence SET seq = ?", highest.fetchone())
            carry_over(restored, replaced, now)
        self.store = ReminderStore(backup)
        return self.store


@pytest.fixture
def data(tmp_path, monkeypatch):
    # Snoozing and cancelling go by the clock.
    monkeypatch.setattr(time, "time", lambda: MONDAY + HOUR)
    made = Data(tmp_path)
    yield made
    made.store.close()


def _waiting(store):
    return [(r.text, r.due_at) for r in store.pending()]


def test_a_series_goes_on_after_the_last_time_shown(data):
    pills = data.store.add("pills", MONDAY, repeat=DAILY)
    data.back_up()
    data.show(pills, MONDAY)
    (tuesday,) = data.store.pending()
    data.show(tuesday, MONDAY + DAY)

    store = data.restore(MONDAY + DAY + HOUR)

    assert _waiting(store) == [("pills", MONDAY + 2 * DAY)]
    assert store.pending()[0].number == pills.id
    assert store.get(pills.id).status == store.get(tuesday.id).status == DONE


def test_a_time_that_nobody_was_told_of_is_still_due(data):
    pills = data.store.add("pills", MONDAY, repeat=DAILY)
    once = data.store.add("rent", MONDAY + DAY)
    data.back_up()
    data.show(pills, MONDAY)
    store = data.restore(MONDAY + DAY + HOUR)
    due = store.due(MONDAY + DAY + HOUR)
    assert [(r.text, r.due_at) for r in due] == [
        ("rent", once.due_at),
        ("pills", MONDAY + DAY),
    ]


def test_a_snoozed_reminder_keeps_its_new_time(data):
    once = data.store.add("water plants", MONDAY)
    pills = data.store.add("pills", MONDAY, repeat=DAILY)
    data.back_up()
    for reminder in (once, pills):
        data.show(reminder, MONDAY)
    first = data.store.create_later(once.id, MONDAY + 2 * HOUR)
    data.show(first, MONDAY + 2 * HOUR)
    data.store.create_later(first.id, MONDAY + 5 * HOUR)
    data.store.create_later(pills.id, MONDAY + 6 * HOUR)

    store = data.restore(MONDAY + 3 * HOUR)

    assert _waiting(store) == [
        ("water plants", MONDAY + 5 * HOUR),
        ("pills", MONDAY + 6 * HOUR),
        ("pills", MONDAY + DAY),
    ]


def test_what_is_still_to_come_is_as_in_the_backup(data):
    later = data.store.add("ring the bank", MONDAY + DAY)
    pills = data.store.add("pills", MONDAY + DAY, repeat=DAILY)
    data.back_up()
    data.store.cancel(later.id)
    data.store.stop_series(pills.id)
    data.store.add("added since", MONDAY + DAY)
    store = data.restore(MONDAY + HOUR)
    assert _waiting(store) == [
        ("ring the bank", MONDAY + DAY),
        ("pills", MONDAY + DAY),
    ]


def test_a_series_stopped_since_goes_on_at_its_next_time(data):
    pills = data.store.add("pills", MONDAY, repeat=DAILY)
    data.back_up()
    data.show(pills, MONDAY)
    data.store.stop_series(pills.id)
    store = data.restore(MONDAY + HOUR)
    (following,) = store.pending()
    assert (following.due_at, following.number) == (MONDAY + DAY, pills.id)
    assert following.id > pills.id and following.status == PENDING


def test_a_reminder_cancelled_before_its_time_does_not_go_off(data):
    once = data.store.add("rent", MONDAY + 2 * HOUR)
    data.back_up()
    data.store.cancel(once.id)
    store = data.restore(MONDAY + 3 * HOUR)
    assert store.get(once.id).status == CANCELLED


def test_another_reminder_with_the_same_number_is_left_out_of_it(data):
    data.store.add("rent", MONDAY)
    data.back_up()
    data.store.close()
    (data.folder / "now.db").unlink()
    data.store = ReminderStore(data.folder / "now.db")
    other = data.store.add("bins", MONDAY)
    data.show(other, MONDAY)
    store = data.restore(MONDAY + HOUR)
    assert _waiting(store) == [("rent", MONDAY)]


def test_a_backup_from_before_repeats(data):
    once = data.store.add("rent", MONDAY)
    data.back_up()
    old = data.folder / "backup.db"
    with closing(sqlite3.connect(old)) as conn:
        conn.executescript(
            "DROP INDEX reminders_series;"
            "ALTER TABLE reminders DROP COLUMN repeat_rule;"
            "ALTER TABLE reminders DROP COLUMN series_id;"
        )
    data.show(once, MONDAY)
    data.store.create_later(once.id, MONDAY + 3 * HOUR)
    store = data.restore(MONDAY + 2 * HOUR)
    assert _waiting(store) == [("rent", MONDAY + 3 * HOUR)]


def test_a_database_without_reminders(tmp_path):
    with (
        closing(sqlite3.connect(tmp_path / "a.db")) as empty,
        closing(sqlite3.connect(tmp_path / "b.db")) as other,
    ):
        carry_over(empty, other, MONDAY)
