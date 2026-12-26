"""Keep what has happened to reminders since a backup when that is put back.

A backup holds as waiting what has been shown, snoozed or skipped since. Without
this, every reminder whose time has passed would go off a second time. Those
still to come are left as the backup has them.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from openjarvis.reminders.repeats import Repeat
from openjarvis.reminders.store import PENDING, SENDING

_WAITING = (PENDING, SENDING)
_Row = dict[str, Any]


def _read(conn: sqlite3.Connection) -> tuple[list[str], dict[int, _Row]]:
    """The columns of the reminders and the rows by id. Neither without a table."""
    if not conn.execute("PRAGMA table_info(reminders)").fetchone():
        return [], {}
    cursor = conn.execute("SELECT * FROM reminders")
    columns = [column[0] for column in cursor.description]
    rows = [dict(zip(columns, row)) for row in cursor]
    return columns, {row["id"]: row for row in rows}


def _came_from(row: _Row, present: dict[int, _Row]) -> list[_Row]:
    """The later times of a repeating reminder, or the snoozed copies of any."""
    if row.get("repeat_rule"):
        series = row["series_id"]
        return [r for r in present.values() if r.get("series_id") == series]
    copies: list[_Row] = []
    sources = {f"later:{row['id']}"}
    for other in sorted(present.values(), key=lambda r: r["id"]):
        if other["source"] in sources:
            copies.append(other)
            sources.add(f"later:{other['id']}")
    return copies


def carry_over(
    restored: sqlite3.Connection, current: sqlite3.Connection, now: float
) -> None:
    """Bring reminders of *restored* whose time has passed up to date.

    *current* is the database that *restored* replaces. Commits to *restored*.
    Its next free number must already be past those that *current* has given.
    """
    columns, old = _read(restored)
    known, present = _read(current)
    shared = [name for name in columns if name in known]

    def write(row: _Row, names: list[str]) -> None:
        marks = ", ".join("?" * len(names))
        restored.execute(
            f"INSERT OR REPLACE INTO reminders ({', '.join(names)}) VALUES ({marks})",
            [row[name] for name in names],
        )

    for row in old.values():
        if row["status"] not in _WAITING or row["due_at"] > now:
            continue
        same = present.get(row["id"])
        if same is None or any(same[k] != row[k] for k in ("text", "created_at")):
            continue
        since = [r for r in _came_from(row, present) if r["id"] not in old]
        for changed in (same, *since):
            write(changed, shared)
        rule = row.get("repeat_rule")
        if rule and not any(
            r["repeat_rule"] and r["status"] in _WAITING for r in (same, *since)
        ):
            # Stopped since the backup, which has it running.
            try:
                due_at = Repeat.from_rule(rule).next_after(now)
            except ValueError:
                continue
            fresh = {**row, "due_at": due_at, "status": PENDING, "retry_at": None}
            write(
                {**fresh, "attempts": 0, "fired_at": None},
                [name for name in columns if name != "id"],
            )
    restored.commit()


__all__ = ["carry_over"]
