"""Dashboard views of existing reminders and quick lists."""

import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from openjarvis.quick_lists.entries import State, soonest_first
from openjarvis.quick_lists.service import QuickListSettings, get_quick_lists
from openjarvis.quick_lists.store import EntryNotFound, Repository
from openjarvis.reminders.repeats import Repeat
from openjarvis.reminders.service import service_running, snoozed, wake_service
from openjarvis.reminders.store import default_path, get_store


class LaterTime(BaseModel):
    due_at: float
    # What the reminder says where it was chosen. Restoring a backup can leave the
    # number with another reminder.
    text: str | None = None


class EntryState(BaseModel):
    done: bool


class EntryDue(BaseModel):
    due_on: date | None


def read_connection(path: Path) -> sqlite3.Connection:
    # Visiting the dashboard must not create or migrate a feature database.
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _reminder_view(row: Any) -> dict[str, Any]:
    view = {key: row[key] for key in ("id", "text", "due_at", "status", "fired_at")}
    # A database from before repeats has no such column until it is next written.
    rule = row["repeat_rule"] if "repeat_rule" in row.keys() else None
    view["repeats"] = _describe_rule(rule)
    return view


def _describe_rule(rule: str | None) -> str | None:
    """'every weekday' for a stored rule, or None if it does not repeat."""
    if not rule:
        return None
    try:
        return Repeat.from_rule(rule).describe_days()
    except ValueError:
        return "repeats"


# How long the dashboard goes on saying that reminders were missed.
_MISSED_SHOWN_SECONDS = 24 * 3600


def _missed_lately(conn: sqlite3.Connection) -> int:
    """How many reminders were missed, found out in the last day, and not made up for.

    One set again no longer counts, nor one whose series has gone off since.
    """
    rows = conn.execute(
        "SELECT * FROM reminders WHERE status = 'missed' AND fired_at >= ?",
        (time.time() - _MISSED_SHOWN_SECONDS,),
    ).fetchall()
    missed = set()
    for row in rows:
        series = row["series_id"] if "series_id" in row.keys() else None
        made_up_for = conn.execute(
            "SELECT 1 FROM reminders WHERE source = ?", (f"later:{row['id']}",)
        ).fetchone() or (
            series is not None
            and conn.execute(
                "SELECT 1 FROM reminders WHERE series_id = ? AND id > ?"
                " AND status = 'done'",
                (series, row["id"]),
            ).fetchone()
        )
        if not made_up_for:
            missed.add(series or row["id"])
    return len(missed)


def create_daily_router(
    config: Any = None,
    *,
    reminder_path: Path | None = None,
    list_settings: QuickListSettings | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/v1/daily", tags=["daily"])
    reminders = reminder_path or default_path()

    def list_config() -> QuickListSettings:
        return list_settings or QuickListSettings.from_config(config)

    @router.get("/reminders")
    def list_reminders() -> dict[str, Any]:
        pending: list[dict[str, Any]] = []
        recent: list[dict[str, Any]] = []
        missed = 0
        try:
            if reminders.exists():
                with closing(read_connection(reminders)) as conn:
                    pending = [
                        _reminder_view(row)
                        for row in conn.execute(
                            "SELECT * FROM reminders"
                            " WHERE status IN ('pending', 'sending')"
                            " ORDER BY due_at, id"
                        )
                    ]
                    missed = _missed_lately(conn)
                    recent = [
                        _reminder_view(row)
                        for row in conn.execute(
                            "SELECT * FROM reminders"
                            " WHERE status IN ('done', 'missed', 'cancelled')"
                            " ORDER BY COALESCE(fired_at, due_at) DESC LIMIT ?",
                            (10 + missed,),
                        )
                    ]
        except sqlite3.Error as exc:
            raise HTTPException(503, "Could not read reminders.") from exc
        return {
            "pending": pending,
            "recent": recent,
            "missed": missed,
            "delivery_running": service_running(),
        }

    @router.post("/reminders/{reminder_id}/cancel")
    def cancel_reminder(reminder_id: int) -> dict[str, bool]:
        """Cancel one reminder. A repeating one goes on after skipping this time."""
        if not reminders.exists():
            raise HTTPException(404, "Reminder not found.")
        store = get_store(reminders)
        if store.get(reminder_id) is None:
            raise HTTPException(404, "Reminder not found.")
        if not store.cancel_pending(reminder_id):
            raise HTTPException(
                409, "Delivery has started or the reminder has already ended."
            )
        wake_service()
        return {"cancelled": True}

    @router.post("/reminders/{reminder_id}/stop-repeating")
    def stop_repeating(reminder_id: int) -> dict[str, bool]:
        """End a repeating reminder, including any snoozed time of it."""
        store = get_store(reminders) if reminders.exists() else None
        reminder = store.get(reminder_id) if store else None
        if store is None or reminder is None:
            raise HTTPException(404, "Reminder not found.")
        if reminder.series_id is None:
            raise HTTPException(409, "This reminder does not repeat.")
        if not store.stop_series(reminder_id):
            raise HTTPException(409, "This reminder has already stopped repeating.")
        wake_service()
        return {"stopped": True}

    @router.post("/reminders/{reminder_id}/later")
    def remind_later(reminder_id: int, body: LaterTime) -> dict[str, Any]:
        if not reminders.exists():
            raise HTTPException(404, "Reminder not found.")
        store = get_store(reminders)
        original = store.get(reminder_id)
        if original is None or body.text not in (None, original.text):
            raise HTTPException(404, "Reminder not found.")
        try:
            result = store.create_later(reminder_id, body.due_at)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        snoozed(store, original)
        return _reminder_view(asdict(result))

    @router.get("/lists")
    def list_entries() -> dict[str, Any]:
        lists = list_config()
        if not lists.db_path.exists():
            return {"entries": []}
        try:
            with closing(read_connection(lists.db_path)) as conn:
                entries = soonest_first(
                    Repository(conn).list_entries(state=State.ACTIVE)
                )
                return {
                    "entries": [
                        {
                            "id": e.id,
                            "title": e.title,
                            "list": e.list_name,
                            "kind": e.kind.value,
                            "due_on": e.due_on.isoformat() if e.due_on else None,
                        }
                        for e in entries
                    ]
                }
        except sqlite3.Error as exc:
            raise HTTPException(503, "Could not read lists.") from exc

    @router.post("/lists/{entry_id}/state")
    def update_entry(entry_id: int, body: EntryState) -> dict[str, bool]:
        lists = list_config()
        if not lists.db_path.exists():
            raise HTTPException(404, "Entry not found.")
        service = get_quick_lists(settings=lists)
        try:
            if body.done:
                service.complete(entry_id)
            else:
                service.reopen(entry_id)
        except EntryNotFound as exc:
            raise HTTPException(404, "Entry not found.") from exc
        return {"done": body.done}

    @router.post("/lists/{entry_id}/due")
    def set_entry_due(entry_id: int, body: EntryDue) -> dict[str, date | None]:
        """Set the due date of an entry, or remove it with null."""
        lists = list_config()
        if not lists.db_path.exists():
            raise HTTPException(404, "Entry not found.")
        try:
            get_quick_lists(settings=lists).set_due(entry_id, body.due_on)
        except EntryNotFound as exc:
            raise HTTPException(404, "Entry not found.") from exc
        return {"due_on": body.due_on}

    return router
