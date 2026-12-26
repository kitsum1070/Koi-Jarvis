"""What a restored database keeps from the one it replaces.

A restore goes back to earlier data, but not to an earlier time. What Jarvis has
done since the backup stays done: reminders are not shown twice, scheduled tasks
do not run twice, and money that was spent stays spent. A number that was given
to something since is not given to something else.
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from pathlib import Path

from openjarvis.backup.contents import AGENTS, REMINDERS, SCHEDULER
from openjarvis.reminders.carry_over import carry_over


def keep_progress(key: str, new: Path, current: Path) -> None:
    """Bring *new*, a database from a backup, up to date with *current*."""
    if not current.is_file():
        return
    with closing(sqlite3.connect(new)) as conn:
        conn.execute("ATTACH DATABASE ? AS now", (str(current),))
        try:
            _keep_numbers(conn)
            if key == AGENTS:
                _keep_connections(conn)
                _keep_spending(conn)
            elif key == SCHEDULER:
                _keep_task_runs(conn)
            conn.commit()
        finally:
            conn.rollback()
            conn.execute("DETACH DATABASE now")
        if key == REMINDERS:
            with closing(sqlite3.connect(current)) as replaced:
                carry_over(conn, replaced, time.time())


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """The columns that *table* has in both databases; none if one lacks it."""
    here, there = (
        {row[1] for row in conn.execute(f"PRAGMA {name}.table_info({table})")}
        for name in ("main", "now")
    )
    return here & there


def _keep_numbers(conn: sqlite3.Connection) -> None:
    """Go on counting where the present database is.

    Koi and older chats still name reminders and list entries by numbers given
    since the backup.
    """
    given = "SELECT 1 FROM {}.sqlite_master WHERE name = 'sqlite_sequence'"
    if not all(conn.execute(given.format(db)).fetchone() for db in ("main", "now")):
        return
    conn.execute(
        "INSERT INTO main.sqlite_sequence (name, seq)"
        " SELECT name, 0 FROM now.sqlite_sequence"
        " WHERE name NOT IN (SELECT name FROM main.sqlite_sequence)"
        " AND name IN (SELECT name FROM main.sqlite_master WHERE type = 'table')"
    )
    conn.execute(
        "UPDATE main.sqlite_sequence AS old SET seq = new.seq"
        " FROM now.sqlite_sequence AS new"
        " WHERE new.name = old.name AND new.seq > old.seq"
    )


def _keep_connections(conn: sqlite3.Connection) -> None:
    """Carry the messaging connections over, which backups leave out."""
    columns = ", ".join(sorted(_columns(conn, "channel_bindings")))
    if columns:
        # Also those of agents the backup does not have. They stay unused
        # and are there again if this restore is undone.
        conn.execute(
            f"INSERT OR REPLACE INTO main.channel_bindings ({columns})"
            f" SELECT {columns} FROM now.channel_bindings"
        )


# What an agent has used, which only goes up, and when it last ran.
_AGENT_TOTALS = (
    "total_cost",
    "total_tokens",
    "input_tokens",
    "output_tokens",
    "total_runs",
    "last_run_at",
    "scheduled_from",
)


def _keep_spending(conn: sqlite3.Connection) -> None:
    """Count what agents have used since against their budgets."""
    shared = _columns(conn, "managed_agents")
    for name in _AGENT_TOTALS:
        if name in shared:
            conn.execute(
                f"UPDATE main.managed_agents AS old SET {name} = new.{name}"
                " FROM now.managed_agents AS new"
                f" WHERE new.id = old.id AND new.{name} > COALESCE(old.{name}, 0)"
            )


def _keep_task_runs(conn: sqlite3.Connection) -> None:
    """Do not run a scheduled task again that has run since the backup."""
    if not _columns(conn, "scheduled_tasks"):
        return
    conn.execute(
        "UPDATE main.scheduled_tasks AS old SET last_run = new.last_run,"
        " next_run = new.next_run, status ="
        " CASE new.status WHEN 'completed' THEN new.status"
        " ELSE old.status END"
        " FROM now.scheduled_tasks AS new WHERE new.id = old.id"
        " AND new.schedule_type = old.schedule_type"
        " AND new.schedule_value = old.schedule_value"
        " AND new.last_run > COALESCE(old.last_run, '')"
    )


__all__ = ["keep_progress"]
