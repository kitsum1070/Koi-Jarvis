"""Tests for the reminder store and delivery service (no real notifications)."""

from __future__ import annotations

import sqlite3
import time
from xml.etree import ElementTree

from openjarvis.core.events import EventBus, EventType
from openjarvis.reminders.notify import build_toast_xml
from openjarvis.reminders.repeats import Repeat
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
    assert service.deliver_due() == 1
    assert len(shown) == 2 and "Was due at" in shown[0]
    assert shown[1].startswith("Missed: was due at ")
    assert store.get(late.id).status == DONE
    assert store.get(old.id).status == MISSED
    assert service.deliver_due() == 0 and len(shown) == 2


def _missed_service(tmp_path, texts, notice):
    """A service that starts two days after *texts* were due."""
    store = _store(tmp_path)
    now = [time.time()]
    for text in texts:
        store.add(text, now[0] - 48 * 3600)
    bus = EventBus(record_history=True)
    service = ReminderService(
        store,
        notifier=lambda r, footer: notice(r.text, footer),
        missed_notifier=notice,
        bus=bus,
        clock=lambda: now[0],
    )
    return store, service, bus, now


def test_missed_reminders_are_told_of_together(tmp_path):
    told = []
    store, service, bus, _ = _missed_service(
        tmp_path, ["rent", "mum", "plants", "bins", "bank"], lambda *a: told.append(a)
    )
    assert service.deliver_due() == 0
    service.deliver_due()
    title = "5 reminders were missed while Jarvis or the PC was off"
    names = "rent, mum, plants and 2 more"
    assert told == [(title, names)]
    (event,) = [e for e in bus.history if e.event_type == EventType.REMINDER_DUE]
    assert event.data == {"text": f"{title}.", "note": names, "missed": 5}
    assert store.pending() == []


def test_a_single_missed_reminder_can_be_snoozed(tmp_path):
    told = []
    store, service, bus, now = _missed_service(
        tmp_path, ["rent"], lambda *a: told.append(a)
    )
    service.deliver_due()
    ((text, footer),) = told
    assert text == "rent" and footer.startswith("Missed: was due at ")
    (event,) = [e for e in bus.history if e.event_type == EventType.REMINDER_DUE]
    assert event.data["text"] == "rent" and event.data["note"] == footer
    assert store.create_later(event.data["id"], now[0] + 600).text == "rent"


def test_a_notice_of_missed_reminders_that_fails_is_tried_again(tmp_path):
    tries = []

    def notice(*args):
        tries.append(args)
        if len(tries) < 3:
            raise RuntimeError("no notification yet")

    _, service, bus, now = _missed_service(tmp_path, ["rent", "mum"], notice)
    service.deliver_due()
    service.deliver_due()
    assert len(tries) == 1  # not at once
    for _ in range(3):
        now[0] += RETRY_MAX
        service.deliver_due()
    assert len(tries) == 3
    events = [e for e in bus.history if e.event_type == EventType.REMINDER_DUE]
    assert len(events) == 1


def test_a_reminder_that_kept_failing_is_not_told_of_as_missed(tmp_path):
    shown = []
    store = _store(tmp_path)
    now = [time.time()]

    def fail(*_a):
        shown.append(1)
        raise RuntimeError("no notification")

    service = ReminderService(store, notifier=fail, clock=lambda: now[0])
    store.add("rent", now[0])
    service.deliver_due()
    now[0] += (MISSED_AFTER_HOURS + 1) * 3600
    service.deliver_due()
    assert len(shown) == 1 and store.pending() == []


def test_toast_of_missed_reminders_opens_the_page():
    url = "http://127.0.0.1:8000/reminders?a=1&b=2"
    toast = ElementTree.fromstring(
        build_toast_xml("2 missed", "rent, mum", open_url=url)
    )
    assert (toast.get("activationType"), toast.get("launch")) == ("protocol", url)
    show, dismiss = toast.find("actions").findall("action")
    assert (show.get("activationType"), show.get("arguments")) == ("protocol", url)
    assert dismiss.get("arguments") == "dismiss"
    assert toast.find("actions").find("input") is None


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


def test_toast_offers_to_snooze():
    toast = ElementTree.fromstring(build_toast_xml("Reminder", "stretch"))
    actions = toast.find("actions")
    choice = actions.find("input")
    times = [s.get("id") for s in choice.findall("selection")]
    # Windows reads the ids as minutes, and the button names the choice it uses.
    assert times == ["10", "60", "180"] and choice.get("defaultInput") == "10"
    snooze, dismiss = actions.findall("action")
    assert snooze.get("hint-inputId") == choice.get("id")
    assert (snooze.get("arguments"), dismiss.get("arguments")) == ("snooze", "dismiss")
    assert {snooze.get("activationType"), dismiss.get("activationType")} == {"system"}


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


def test_the_buddy_can_tell_repeats_and_snoozed_copies_from_other_reminders(tmp_path):
    store = _store(tmp_path)
    bus = EventBus(record_history=True)
    now = [time.time()]
    service = ReminderService(
        store, notifier=lambda *_: None, bus=bus, clock=lambda: now[0]
    )
    once = store.add("call mum", now[0] - 5)
    daily = store.add("pills", now[0] - 5, repeat=Repeat(tuple(range(7)), 9, 0))
    assert service.deliver_due() == 2
    copy = store.create_later(once.id, now[0] + 600)
    store.create_later(daily.id, now[0] + 600)
    now[0] += 660
    service.deliver_due()
    store.create_later(copy.id, now[0] + 600)
    now[0] += 660
    service.deliver_due()
    seen = [
        (e.data["text"], e.data["origin"])
        for e in bus.history
        if e.event_type == EventType.REMINDER_DUE
    ]
    assert seen.count(("call mum", once.id)) == 3
    assert set(seen) == {("call mum", once.id), ("pills", daily.id)}
    store.close()


def test_a_reminder_and_its_snoozed_copy_share_one_later_time(tmp_path):
    store = _store(tmp_path)
    now = time.time()
    first = store.add("water plants", now - 60)
    store.start_delivery(first.id)
    store.finish_delivery(first.id)
    copy = store.create_later(first.id, now + 600)
    store.start_delivery(copy.id, now + 600)
    store.finish_delivery(copy.id, DONE, now + 600)
    from_copy = store.create_later(copy.id, now + 1200)
    from_first = store.create_later(first.id, now + 3600)
    assert from_first.id == from_copy.id
    assert [(r.id, r.due_at) for r in store.pending()] == [(from_copy.id, now + 3600)]
    other = store.add("bins", now - 60)
    store.start_delivery(other.id)
    store.finish_delivery(other.id)
    store.create_later(other.id, now + 600)
    assert len(store.pending()) == 2
