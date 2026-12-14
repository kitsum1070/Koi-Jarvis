"""Tests for the reminder store and delivery service (no real notifications)."""

from __future__ import annotations

import sqlite3
import time

from openjarvis.core.events import EventBus, EventType
from openjarvis.reminders.notify import build_toast_xml
from openjarvis.reminders.service import (
    MISSED_AFTER_HOURS,
    RETRY_FIRST,
    RETRY_MAX,
    ReminderService,
    retry_delay,
)
from openjarvis.reminders.store import (
    CANCELLED,
    DONE,
    MISSED,
    PENDING,
    SENDING,
    SENDING_LEASE,
    ReminderStore,
)


def _store(tmp_path):
    return ReminderStore(tmp_path / "reminders.db")


def test_add_pending_and_cancel(tmp_path):
    store = _store(tmp_path)
    r = store.add("  cook   dinner ", 2000.0)
    assert r.text == "cook dinner"
    assert [p.id for p in store.pending()] == [r.id]
    assert store.cancel(r.id)
    assert not store.cancel(r.id)
    assert store.get(r.id).status == CANCELLED
    assert store.pending() == []


def test_delivery_is_taken_by_one_process_only(tmp_path):
    store = _store(tmp_path)
    other = ReminderStore(tmp_path / "reminders.db")  # another process
    r = store.add("x", 1.0)
    taken = store.start_delivery(r.id, now=10.0)
    assert taken is not None and taken.status == SENDING and taken.attempts == 1
    assert other.start_delivery(r.id, now=10.0) is None
    assert other.due(10.0) == []


def test_service_delivers_due_reminders_once(tmp_path):
    store = _store(tmp_path)
    now = [10_000.0]
    shown = []
    bus = EventBus(record_history=True)
    service = ReminderService(
        store,
        notifier=lambda r, footer: shown.append((r.text, footer)),
        bus=bus,
        clock=lambda: now[0],
    )
    store.add("early", 9_990.0)
    store.add("later", 10_500.0)
    assert service.deliver_due() == 1
    assert service.deliver_due() == 0
    assert [t for t, _ in shown] == ["early"]
    assert shown[0][1].startswith("Due ")
    events = [e for e in bus.history if e.event_type == EventType.REMINDER_DUE]
    assert events and events[0].data["text"] == "early"
    now[0] = 10_600.0
    assert service.deliver_due() == 1
    assert store.pending() == []


def test_late_reminder_says_when_it_was_due_and_old_ones_are_missed(tmp_path):
    store = _store(tmp_path)
    now = 100_000.0
    shown = []
    service = ReminderService(
        store, notifier=lambda r, f: shown.append(f), clock=lambda: now
    )
    late = store.add("late", now - 600)
    old = store.add("old", now - (MISSED_AFTER_HOURS + 1) * 3600)
    service.deliver_due()
    assert len(shown) == 1 and "Was due at" in shown[0]
    assert store.get(late.id).status == DONE
    assert store.get(old.id).status == MISSED


def test_notifier_failure_does_not_stop_delivery(tmp_path):
    store = _store(tmp_path)
    tried = []

    def boom(r, _f):
        tried.append(r.text)
        raise RuntimeError("no toast")

    service = ReminderService(store, notifier=boom, clock=lambda: 50.0)
    store.add("a", 1.0)
    store.add("b", 2.0)
    assert service.deliver_due() == 0
    assert tried == ["a", "b"]
    assert [r.status for r in store.pending()] == [PENDING, PENDING]


def test_toast_xml_escapes_text():
    xml = build_toast_xml("Reminder", "<b>fish & chips</b>", "Due 16:30", silent=True)
    assert "&lt;b&gt;fish &amp; chips&lt;/b&gt;" in xml
    assert '<audio silent="true"/>' in xml
    assert 'scenario="reminder"' in xml


def test_failed_toast_keeps_the_reminder_and_tries_again(tmp_path):
    store = _store(tmp_path)
    now = [10_000.0]
    calls = []

    def flaky(r, footer):
        calls.append(footer)
        if len(calls) == 1:
            raise RuntimeError("no toast")

    service = ReminderService(store, notifier=flaky, clock=lambda: now[0])
    r = store.add("cook dinner", 9_990.0)
    assert service.deliver_due() == 0
    assert store.get(r.id).status == PENDING
    assert service.deliver_due() == 0  # not retried straight away
    assert len(calls) == 1
    now[0] += 60
    assert service.deliver_due() == 1
    assert len(calls) == 2 and calls[1].startswith("Due ")
    assert store.get(r.id).status == DONE
    assert service.deliver_due() == 0
    assert len(calls) == 2


def test_retry_waits_and_the_loop_does_not_spin(tmp_path):
    store = _store(tmp_path)

    def boom(_r, _f):
        raise RuntimeError("no toast")

    service = ReminderService(store, notifier=boom, clock=lambda: 1_000.0)
    r = store.add("x", 900.0)
    service.deliver_due()
    # The service sleeps until next_due_at, so it must be the retry time,
    # not the due time that has already passed.
    assert store.next_due_at() == 1_000.0 + RETRY_FIRST
    assert store.get(r.id).retry_at == 1_000.0 + RETRY_FIRST


def test_retry_delay_backs_off_to_a_cap():
    assert retry_delay(1) == RETRY_FIRST
    assert retry_delay(2) == RETRY_FIRST * 2
    assert retry_delay(50) == RETRY_MAX


def test_bubble_is_published_once_even_when_the_toast_is_retried(tmp_path):
    store = _store(tmp_path)
    now = [10_000.0]
    calls = []

    def flaky(_r, _f):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("no toast")

    bus = EventBus(record_history=True)
    service = ReminderService(store, notifier=flaky, bus=bus, clock=lambda: now[0])
    store.add("cook dinner", 9_990.0)
    for _ in range(3):
        service.deliver_due()
        now[0] += RETRY_MAX
    assert len(calls) == 3
    events = [e for e in bus.history if e.event_type == EventType.REMINDER_DUE]
    assert len(events) == 1 and events[0].data["text"] == "cook dinner"


def test_late_retry_does_not_blame_jarvis_being_closed(tmp_path):
    store = _store(tmp_path)
    now = [10_000.0]
    footers = []

    def flaky(_r, footer):
        footers.append(footer)
        if len(footers) == 1:
            raise RuntimeError("no toast")

    service = ReminderService(store, notifier=flaky, clock=lambda: now[0])
    store.add("x", 9_990.0)
    service.deliver_due()
    now[0] += 600
    assert service.deliver_due() == 1
    assert footers[1].startswith("Was due at") and "not running" not in footers[1]


def test_toast_failing_for_12_hours_is_missed(tmp_path):
    store = _store(tmp_path)
    now = [10_000.0]
    tried = []

    def boom(_r, _f):
        tried.append(1)
        raise RuntimeError("no toast")

    service = ReminderService(store, notifier=boom, clock=lambda: now[0])
    r = store.add("x", 9_990.0)
    service.deliver_due()
    now[0] = 9_990.0 + MISSED_AFTER_HOURS * 3600 + 1
    service.deliver_due()
    assert store.get(r.id).status == MISSED
    assert len(tried) == 1
    now[0] += RETRY_MAX
    service.deliver_due()
    assert len(tried) == 1


def test_abandoned_delivery_is_taken_again_after_the_lease(tmp_path):
    store = _store(tmp_path)
    r = store.add("x", 1_000.0)
    # A process took it and stopped before the notification was shown.
    assert store.start_delivery(r.id, now=1_000.0) is not None
    shown = []
    now = [1_000.0 + SENDING_LEASE - 1]
    service = ReminderService(
        store, notifier=lambda rem, f: shown.append(rem.id), clock=lambda: now[0]
    )
    assert service.deliver_due() == 0
    now[0] = 1_000.0 + SENDING_LEASE
    assert service.deliver_due() == 1
    assert shown == [r.id] and store.get(r.id).status == DONE


def test_cancel_works_while_waiting_to_retry_but_not_mid_delivery(tmp_path):
    store = _store(tmp_path)
    waiting = store.add("waiting", 1.0)
    store.start_delivery(waiting.id, now=2.0)
    store.retry_later(waiting.id, 2.0 + RETRY_FIRST)
    assert store.cancel(waiting.id)
    assert store.get(waiting.id).status == CANCELLED

    busy = store.add("busy", 1.0)
    # Being shown right now: its lease runs from the current time.
    store.start_delivery(busy.id, now=time.time())
    assert [r.id for r in store.pending()] == [busy.id]
    assert not store.cancel(busy.id)
    assert store.finish_delivery(busy.id)
    assert store.get(busy.id).status == DONE
    assert store.pending() == []


def test_database_from_before_retries_is_upgraded(tmp_path):
    path = tmp_path / "reminders.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE reminders (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            text       TEXT NOT NULL,
            due_at     REAL NOT NULL,
            created_at REAL NOT NULL,
            status     TEXT NOT NULL DEFAULT 'pending',
            fired_at   REAL,
            source     TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO reminders (text, due_at, created_at) VALUES ('old one', 5, 1);
        """
    )
    conn.commit()
    conn.close()
    store = ReminderStore(path)
    (r,) = store.due(10.0)
    assert r.text == "old one" and r.attempts == 0 and r.retry_at is None
    again = ReminderStore(path)  # a second open does not try to add them again
    assert again.start_delivery(r.id, now=10.0) is not None


def test_off_windows_the_buddy_event_is_the_delivery(tmp_path, monkeypatch):
    from openjarvis.reminders import service as service_module

    def toast(*_a, **_k):
        raise AssertionError("no toast off Windows")

    monkeypatch.setattr(service_module, "IS_WINDOWS", False)
    monkeypatch.setattr(service_module, "_default_notifier", toast)
    store = _store(tmp_path)
    bus = EventBus(record_history=True)
    service = ReminderService(store, bus=bus, clock=lambda: 10_000.0)
    r = store.add("stretch", 9_990.0)
    assert service.deliver_due() == 1
    assert store.get(r.id).status == DONE
    assert store.due(10_000.0 + RETRY_MAX) == []
    events = [e for e in bus.history if e.event_type == EventType.REMINDER_DUE]
    assert [e.data["text"] for e in events] == ["stretch"]


def test_on_windows_the_toast_is_the_default(tmp_path, monkeypatch):
    from openjarvis.reminders import service as service_module

    shown = []
    monkeypatch.setattr(service_module, "IS_WINDOWS", True)
    monkeypatch.setattr(
        service_module, "_default_notifier", lambda r, footer: shown.append(r.text)
    )
    store = _store(tmp_path)
    service = ReminderService(store, clock=lambda: 10_000.0)
    store.add("water", 9_990.0)
    assert service.deliver_due() == 1
    assert shown == ["water"]
