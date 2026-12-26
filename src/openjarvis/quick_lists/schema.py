"""SQLite migrations for the quick-lists store, versioned with user_version.

A migration may only add to the tables. A database upgraded here can then
still be opened by an older copy of the program, for example after a rollback.
"""

from __future__ import annotations

import sqlite3
from typing import Tuple

MIGRATIONS: Tuple[Tuple[str, ...], ...] = (
    (
        """
        CREATE TABLE entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL CHECK (kind IN ('task', 'item')),
            title TEXT NOT NULL,
            list_name TEXT,
            state TEXT NOT NULL CHECK (state IN ('active', 'completed')),
            created_at TEXT NOT NULL,
            completed_at TEXT
        )
        """,
        "CREATE INDEX entries_state_kind_list ON entries (state, kind, list_name)",
    ),
    # A calendar day such as 2027-01-14, or NULL for no due date.
    ("ALTER TABLE entries ADD COLUMN due_on TEXT",),
)


def _version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply every migration newer than the database's ``user_version``.

    All of them take effect together or not at all.
    """
    if _version(conn) >= len(MIGRATIONS):
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Read again: another process may have upgraded it during the wait.
        current = _version(conn)
        for version, statements in enumerate(MIGRATIONS[current:], start=current + 1):
            for statement in statements:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version}")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


__all__ = ["MIGRATIONS", "apply_migrations"]
