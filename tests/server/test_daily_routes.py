"""Dashboard views use disposable databases and preserve reminder delivery state."""

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.core.events import EventBus, EventType
from openjarvis.quick_lists.service import (
    QuickListSettings,
    close_shared,
    get_quick_lists,
)
from openjarvis.reminders import notify, service
from openjarvis.reminders.repeats import Repeat
from openjarvis.reminders.store import (
    CANCELLED,
    DONE,
    MISSED,
    PENDING,
    SENDING,
    ReminderStore,
    get_store,
)
from openjarvis.server.daily_routes import create_daily_router


def test_reading_empty_dashboard_does_not_create_databases(tmp_path):
    reminders = tmp_path / "reminders.db"
    lists = QuickListSettings.from_values(db_path=str(tmp_path / "lists.db"))
    app = FastAPI()
    app.include_router(
        create_daily_router(reminder_path=reminders, list_settings=lists)
    )
    with TestClient(app) as client:
        assert client.get("/v1/daily/reminders").json()["pending"] == []
        assert client.get("/v1/daily/lists").json()["entries"] == []
    assert not reminders.exists()
    assert not lists.db_path.exists()


def test_reminders_keep_delivery_separate_and_later_can_be_moved(tmp_path):
    path = tmp_path / "reminders.db"
    store = ReminderStore(path)
    pending = store.add("Water the plant", time.time() + 600)
    delivered = store.add("Take a break", time.time() - 1)
    assert store.start_delivery(delivered.id)
    assert store.finish_delivery(delivered.id, DONE)
    app = FastAPI()
    app.include_router(
        create_daily_router(
            reminder_path=path,
            list_settings=QuickListSettings.from_values(
                db_path=str(tmp_path / "lists.db")
            ),
        )
    )
    with TestClient(app) as client:
        view = client.get("/v1/daily/reminders").json()
        assert view["pending"][0]["id"] == pending.id
        assert view["recent"][0]["status"] == "done"
        due = time.time() + 3600
        assert (
            client.post(
                f"/v1/daily/reminders/{pending.id}/later", json={"due_at": due}
            ).status_code
            == 409
        )
        first = client.post(
            f"/v1/daily/reminders/{delivered.id}/later", json={"due_at": due}
        ).json()
        second = client.post(
            f"/v1/daily/reminders/{delivered.id}/later", json={"due_at": due + 60}
        ).json()
        assert first["id"] == second["id"]
        assert (first["due_at"], second["due_at"]) == (due, due + 60)
        assert store.get(first["id"]).due_at == due + 60
        assert store.get(delivered.id).status == DONE
        assert (
            client.post(f"/v1/daily/reminders/{pending.id}/cancel", json={}).status_code
            == 200
        )
        assert (
            client.post(f"/v1/daily/reminders/{pending.id}/cancel", json={}).status_code
            == 409
        )
    store.close()
    get_store(path).close()


def test_list_done_and_undo(tmp_path):
    lists = QuickListSettings.from_values(db_path=str(tmp_path / "lists.db"))
    service = get_quick_lists(settings=lists)
    entry = service.add("Read a chapter")
    app = FastAPI()
    app.include_router(
        create_daily_router(
            reminder_path=tmp_path / "reminders.db", list_settings=lists
        )
    )
    with TestClient(app) as client:
        assert client.get("/v1/daily/lists").json()["entries"][0]["id"] == entry.id
        assert (
            client.post(
                f"/v1/daily/lists/{entry.id}/state", json={"done": True}
            ).status_code
            == 200
        )
        assert client.get("/v1/daily/lists").json()["entries"] == []
        assert (
            client.post(
                f"/v1/daily/lists/{entry.id}/state", json={"done": False}
            ).status_code
            == 200
        )
        assert client.get("/v1/daily/lists").json()["entries"][0]["id"] == entry.id
    close_shared()


def test_due_date_can_be_set_and_removed(tmp_path):
    lists = QuickListSettings.from_values(db_path=str(tmp_path / "lists.db"))
    service = get_quick_lists(settings=lists)
    plain = service.add("No date")
    later = service.add("Later", due_on=date(2027, 3, 1))
    app = FastAPI()
    app.include_router(
        create_daily_router(
            reminder_path=tmp_path / "reminders.db", list_settings=lists
        )
    )
    with TestClient(app) as client:

        def shown():
            rows = client.get("/v1/daily/lists").json()["entries"]
            return [(r["id"], r["due_on"]) for r in rows]

        def post(entry_id, body):
            url = f"/v1/daily/lists/{entry_id}/due"
            return client.post(url, json=body).status_code

        assert shown() == [(later.id, "2027-03-01"), (plain.id, None)]
        assert post(plain.id, {"due_on": "2027-01-14"}) == 200
        assert shown() == [(plain.id, "2027-01-14"), (later.id, "2027-03-01")]
        assert post(plain.id, {"due_on": None}) == 200
        assert shown()[-1] == (plain.id, None)
        assert post(plain.id, {"due_on": "2027-02-31"}) == 422
        assert post(plain.id, {}) == 422
        assert post(999, {"due_on": None}) == 404
    close_shared()


def test_missed_reminders_are_counted_until_made_up_for(tmp_path):
    path = tmp_path / "reminders.db"
    store = ReminderStore(path)
    now = time.time()

    def miss(reminder, found=now):
        assert store.start_delivery(reminder.id, now)
        assert store.finish_delivery(reminder.id, MISSED, found)
        return reminder

    rent = miss(store.add("rent", now - 90_000))
    for number in range(12):
        miss(store.add(f"old {number}", now - 90_000))
    miss(store.add("told of last week", now - 700_000), found=now - 600_000)
    pills = store.add("pills", now - 90_000, repeat=Repeat(tuple(range(7)), 9, 0))
    miss(pills)
    app = FastAPI()
    app.include_router(create_daily_router(reminder_path=path))
    with TestClient(app) as client:
        view = client.get("/v1/daily/reminders").json()
        assert view["missed"] == 14
        assert len(view["recent"]) == 15  # all of those and an older one
        url = f"/v1/daily/reminders/{rent.id}/later"
        other = {"due_at": now + 60, "text": "ring the landlord"}
        assert client.post(url, json=other).status_code == 404
        assert client.post(url, json={**other, "text": "rent"}).status_code == 200
        assert client.get("/v1/daily/reminders").json()["missed"] == 13
        (later,) = [r for r in store.pending() if r.series_id == pills.id]
        assert store.start_delivery(later.id, later.due_at)
        assert store.finish_delivery(later.id, DONE, later.due_at)
        assert client.get("/v1/daily/reminders").json()["missed"] == 12
    store.close()


def test_every_open_entry_is_listed_soonest_due_first(tmp_path):
    lists = QuickListSettings.from_values(db_path=str(tmp_path / "lists.db"))
    service = get_quick_lists(settings=lists)
    for number in range(120):
        service.add(f"Entry {number}")
    due = service.add("Essay", due_on=date(2027, 1, 14))
    app = FastAPI()
    app.include_router(create_daily_router(list_settings=lists))
    with TestClient(app) as client:
        entries = client.get("/v1/daily/lists").json()["entries"]
    assert (len(entries), entries[0]["id"]) == (121, due.id)
    close_shared()


def test_reading_an_old_list_database_does_not_change_it(tmp_path):
    path = tmp_path / "lists.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            "CREATE TABLE entries (id INTEGER PRIMARY KEY, kind TEXT, title TEXT,"
            " list_name TEXT, state TEXT, created_at TEXT, completed_at TEXT);"
            "INSERT INTO entries VALUES (3, 'task', 'Old', NULL, 'active',"
            " '2026-01-05T09:00:00+00:00', NULL);"
            "PRAGMA user_version = 1;"
        )
    conn.close()
    before = path.read_bytes()
    lists = QuickListSettings.from_values(db_path=str(path))
    app = FastAPI()
    app.include_router(create_daily_router(list_settings=lists))
    with TestClient(app) as client:
        (old,) = client.get("/v1/daily/lists").json()["entries"]
        assert (old["title"], old["due_on"]) == ("Old", None)
        assert path.read_bytes() == before
        url = "/v1/daily/lists/3/due"
        assert client.post(url, json={"due_on": "2027-01-14"}).status_code == 200
        assert client.get("/v1/daily/lists").json()["entries"][0]["due_on"]
    close_shared()


def test_later_is_unique_across_connections_and_survives_reopen(tmp_path):
    path = tmp_path / "reminders.db"
    first, second = ReminderStore(path), ReminderStore(path)
    original = first.add("Take a break", time.time() - 1)
    assert first.start_delivery(original.id)
    assert first.finish_delivery(original.id)
    due = time.time() + 3600
    start = Barrier(2)

    def schedule(store):
        start.wait()
        return store.create_later(original.id, due).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(schedule, (first, second)))
    assert ids[0] == ids[1]
    first.close()
    second.close()
    reopened = ReminderStore(path)
    assert reopened.get(original.id).status == DONE
    assert reopened.get(ids[0]).due_at == due
    reopened.close()


def test_missed_reminder_can_be_rescheduled(tmp_path):
    path = tmp_path / "reminders.db"
    store = ReminderStore(path)
    missed = store.add("Call the dentist", time.time() - 86400)
    assert store.start_delivery(missed.id)
    assert store.finish_delivery(missed.id, MISSED)
    app = FastAPI()
    app.include_router(create_daily_router(reminder_path=path))
    due = time.time() + 3600
    with TestClient(app) as client:
        url = f"/v1/daily/reminders/{missed.id}/later"
        assert client.post(url, json={"due_at": time.time() - 60}).status_code == 409
        response = client.post(url, json={"due_at": due})
        assert response.status_code == 200
        created = response.json()
        assert (created["text"], created["due_at"], created["status"]) == (
            "Call the dentist",
            due,
            PENDING,
        )
        view = client.get("/v1/daily/reminders").json()
        assert [r["id"] for r in view["pending"]] == [created["id"]]
        assert [(r["id"], r["status"]) for r in view["recent"]] == [(missed.id, MISSED)]
    store.close()
    get_store(path).close()


def test_repeating_reminder_can_be_skipped_and_stopped(tmp_path):
    path = tmp_path / "reminders.db"
    store = ReminderStore(path)
    repeat = Repeat((0, 1, 2, 3, 4), 9, 0)
    first = store.add("Pills", repeat.next_after(time.time()), repeat=repeat)
    once = store.add("Call mum", time.time() + 600)
    app = FastAPI()
    app.include_router(create_daily_router(reminder_path=path))
    with TestClient(app) as client:

        def pending():
            rows = client.get("/v1/daily/reminders").json()["pending"]
            return {r["text"]: r for r in rows}

        def post(reminder_id, action):
            url = f"/v1/daily/reminders/{reminder_id}/{action}"
            return client.post(url, json={}).status_code

        assert pending()["Pills"]["repeats"] == "every weekday"
        assert pending()["Call mum"]["repeats"] is None
        assert post(first.id, "cancel") == 200
        second = pending()["Pills"]
        assert second["due_at"] == repeat.next_after(first.due_at)
        # A page that has not caught up can still stop it.
        assert post(first.id, "stop-repeating") == 200
        assert list(pending()) == ["Call mum"]
        assert post(second["id"], "stop-repeating") == 409
        assert post(once.id, "stop-repeating") == 409
        assert post(999, "stop-repeating") == 404
    store.close()
    get_store(path).close()


def test_reading_an_old_database_does_not_change_it(tmp_path):
    path = tmp_path / "reminders.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            "CREATE TABLE reminders (id INTEGER PRIMARY KEY, text TEXT, due_at REAL,"
            " created_at REAL, status TEXT, fired_at REAL, source TEXT);"
            "INSERT INTO reminders VALUES (1, 'Old', 5, 1, 'pending', NULL, '');"
        )
    conn.close()
    before = path.read_bytes()
    app = FastAPI()
    app.include_router(create_daily_router(reminder_path=path))
    with TestClient(app) as client:
        (old,) = client.get("/v1/daily/reminders").json()["pending"]
    assert (old["text"], old["repeats"]) == ("Old", None)
    assert path.read_bytes() == before


def test_cancelled_reminder_cannot_be_set_again(tmp_path):
    store = ReminderStore(tmp_path / "reminders.db")
    item = store.add("Take a break", time.time() + 600)
    assert store.cancel_pending(item.id)
    with pytest.raises(ValueError, match="sent or missed"):
        store.create_later(item.id, time.time() + 3600)
    assert store.pending() == []
    store.close()


def test_later_is_refused_while_the_last_one_is_being_shown(tmp_path):
    path = tmp_path / "reminders.db"
    store = ReminderStore(path)
    original = store.add("Take a break", time.time() - 60)
    assert store.start_delivery(original.id)
    assert store.finish_delivery(original.id)
    later = store.create_later(original.id, time.time() + 600)
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE reminders SET due_at = 1 WHERE id = ?", (later.id,))
    conn.close()
    assert store.start_delivery(later.id)
    app = FastAPI()
    app.include_router(create_daily_router(reminder_path=path))
    with TestClient(app) as client:
        response = client.post(
            f"/v1/daily/reminders/{original.id}/later",
            json={"due_at": time.time() + 3600},
        )
    assert response.status_code == 409
    assert "being shown right now" in response.json()["detail"]
    assert store.get(later.id).status == SENDING
    store.close()
    get_store(path).close()


def test_moving_a_later_reminder_starts_its_delivery_afresh(tmp_path):
    store = ReminderStore(tmp_path / "reminders.db")
    original = store.add("Take a break", time.time() - 60)
    assert store.start_delivery(original.id)
    assert store.finish_delivery(original.id)
    later = store.create_later(original.id, time.time() + 600)
    # Its notification failed once and is waiting to be tried again.
    assert store.start_delivery(later.id, now=later.due_at)
    assert store.retry_later(later.id, later.due_at + 30)
    due = time.time() + 7200
    moved = store.create_later(original.id, due)
    assert (moved.id, moved.due_at, moved.status) == (later.id, due, PENDING)
    assert (moved.attempts, moved.retry_at) == (0, None)
    assert store.next_due_at() == due
    store.close()


@pytest.mark.parametrize("ended", [CANCELLED, DONE, MISSED])
def test_later_can_be_set_again_once_the_last_one_ended(tmp_path, ended):
    store = ReminderStore(tmp_path / "reminders.db")
    original = store.add("Take a break", time.time() - 86400)
    assert store.start_delivery(original.id)
    assert store.finish_delivery(original.id, MISSED)
    first = store.create_later(original.id, time.time() + 600)
    if ended == CANCELLED:
        assert store.cancel_pending(first.id)
    else:
        assert store.start_delivery(first.id, now=first.due_at)
        assert store.finish_delivery(first.id, ended)
    due = time.time() + 7200
    second = store.create_later(original.id, due)
    assert second.id != first.id
    assert (second.due_at, second.status) == (due, PENDING)
    assert store.get(first.id).status == ended
    store.close()


def test_cancellation_and_delivery_cannot_both_start(tmp_path):
    path = tmp_path / "reminders.db"
    first, second = ReminderStore(path), ReminderStore(path)
    item = first.add("Take a break", time.time() - 1)
    start = Barrier(2)

    def cancel():
        start.wait()
        return first.cancel_pending(item.id)

    def deliver():
        start.wait()
        return second.start_delivery(item.id) is not None

    with ThreadPoolExecutor(max_workers=2) as pool:
        cancelled, delivered = pool.submit(cancel), pool.submit(deliver)
        assert cancelled.result() != delivered.result()
    first.close()
    second.close()


@pytest.fixture
def on_show(monkeypatch):
    """What a snooze takes away: tags of notifications, and origins in the buddy."""
    gone = {"notifications": [], "buddy": []}

    class Now:
        """Runs the background thread's work at once."""

        def __init__(self, target, args, **_):
            self.start = lambda: target(*args)

    bus = EventBus()
    bus.subscribe(
        EventType.REMINDER_SNOOZED, lambda e: gone["buddy"].append(e.data["origin"])
    )
    monkeypatch.setattr(service, "IS_WINDOWS", True)
    monkeypatch.setattr(service.threading, "Thread", Now)
    monkeypatch.setattr(notify, "withdraw_toast", gone["notifications"].append)
    monkeypatch.setattr(service, "_SERVICE", service.ReminderService(bus=bus))
    return gone


def _go_off(store, reminder, due_at):
    with sqlite3.connect(store.path) as conn:
        conn.execute(
            "UPDATE reminders SET due_at = ? WHERE id = ?", (due_at, reminder.id)
        )
    conn.close()
    assert store.start_delivery(reminder.id)
    assert store.finish_delivery(reminder.id)
    return store.get(reminder.id)


def test_snoozing_takes_it_off_windows_and_the_buddy(tmp_path, on_show):
    path = tmp_path / "reminders.db"
    store = get_store(path)
    service._SERVICE._store = store
    item = _go_off(store, store.add("Call mum", time.time() - 5), time.time() - 5)
    app = FastAPI()
    app.include_router(create_daily_router(reminder_path=path))
    with TestClient(app) as client:
        due = {"due_at": time.time() + 600}
        assert client.post("/v1/daily/reminders/999/later", json=due).status_code == 404
        url = f"/v1/daily/reminders/{item.id}/later"
        assert client.post(url, json={"due_at": 1}).status_code == 409
        assert on_show == {"notifications": [], "buddy": []}
        copy = client.post(url, json=due).json()
        assert on_show == {"notifications": [f"r{item.id}"], "buddy": [item.id]}
        # The copy has a notification of its own, but is the same one to the buddy.
        _go_off(store, store.get(copy["id"]), time.time() - 1)
        url = f"/v1/daily/reminders/{copy['id']}/later"
        assert client.post(url, json=due).status_code == 200
    assert on_show["notifications"][1:] == [f"r{copy['id']}"]
    assert on_show["buddy"][1:] == [item.id]
    store.close()


def test_snoozing_an_earlier_time_leaves_the_latest_on_show(tmp_path, on_show):
    path = tmp_path / "reminders.db"
    store = get_store(path)
    service._SERVICE._store = store
    repeat = Repeat((0, 1, 2, 3, 4, 5, 6), 9, 0)
    now = time.time()
    earlier = _go_off(
        store, store.add("Pills", now - 90000, repeat=repeat), now - 90000
    )
    latest = _go_off(store, store.pending()[0], now - 60)
    app = FastAPI()
    app.include_router(create_daily_router(reminder_path=path))
    with TestClient(app) as client:

        def snooze(reminder, minutes):
            url = f"/v1/daily/reminders/{reminder.id}/later"
            due = {"due_at": time.time() + minutes * 60}
            assert client.post(url, json=due).status_code == 200

        snooze(earlier, 10)
        assert on_show == {"notifications": [], "buddy": []}
        snooze(latest, 20)
        # Its notification was shown under the number of the series.
        assert on_show == {"notifications": [f"r{earlier.id}"], "buddy": [earlier.id]}
    store.close()


def test_one_whose_notification_failed_can_be_snoozed_from_the_buddy(tmp_path):
    store = ReminderStore(tmp_path / "reminders.db")
    repeat = Repeat((0, 1, 2, 3, 4, 5, 6), 9, 0)
    shown = store.add("Pills", time.time() - 60, repeat=repeat)
    assert store.start_delivery(shown.id)
    with pytest.raises(ValueError, match="being shown right now"):
        store.create_later(shown.id, time.time() + 600)
    assert store.retry_later(shown.id, time.time() + 30)
    due = time.time() + 600
    later = store.create_later(shown.id, due)
    # No retry on top of the snoozed one, and the series goes on.
    assert store.get(shown.id).status == DONE
    waiting = store.pending()
    assert [r.id for r in waiting if r.due_at == due] == [later.id]
    assert [r.series_id for r in waiting if r.repeat_rule] == [shown.id]
    store.close()
