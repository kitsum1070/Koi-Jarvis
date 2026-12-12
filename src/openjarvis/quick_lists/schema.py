"""SQLite migrations for the quick-lists store, versioned with user_version."""

from __future__ import annotations

import sqlite3
from typing import Tuple

MIGRATIONS: Tuple[str, ...] = (
    """
    CREATE TABLE entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL CHECK (kind IN ('task', 'item')),
        title TEXT NOT NULL,
        list_name TEXT,
        state TEXT NOT NULL CHECK (state IN ('active', 'completed')),
        created_at TEXT NOT NULL,
        completed_at TEXT
    );
    CREATE INDEX entries_state_kind_list ON entries (state, kind, list_name);
    """,
)


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply every migration newer than the database's ``user_version``."""
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version, statements in enumerate(MIGRATIONS[current:], start=current + 1):
        conn.executescript(
            f"BEGIN;\n{statements}\nPRAGMA user_version = {version};\nCOMMIT;"
        )


__all__ = ["MIGRATIONS", "apply_migrations"]
