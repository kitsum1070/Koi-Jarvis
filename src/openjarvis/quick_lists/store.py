"""SQLite repository for quick-list entries.

Times are stored as UTC ISO 8601 text and due dates as plain days.  The
connection is shared between threads (channel listeners and agent tool calls),
so every operation runs under a re-entrant lock.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import List, Optional, Union

from openjarvis.quick_lists.entries import (
    Clock,
    Entry,
    Kind,
    State,
    SystemClock,
    normalise_list_name,
    normalise_title,
)
from openjarvis.quick_lists.schema import apply_migrations

#: Longest wait, in seconds, for others that open the database too.
_OPEN_WAIT = 5.0


class EntryNotFound(LookupError):
    def __init__(self, entry_id: int) -> None:
        super().__init__(f"No entry with number {entry_id}.")
        self.entry_id = entry_id


class Repository:
    def __init__(self, conn: sqlite3.Connection, clock: Optional[Clock] = None) -> None:
        self._conn = conn
        self._clock: Clock = clock or SystemClock()
        self._lock = threading.RLock()

    @classmethod
    def open(
        cls, path: Union[Path, str], clock: Optional[Clock] = None
    ) -> "Repository":
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            from openjarvis.security.file_utils import secure_create

            secure_create(path)
        conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        _use_wal(conn)
        conn.execute("PRAGMA foreign_keys = ON")
        apply_migrations(conn)
        return cls(conn, clock)

    @property
    def clock(self) -> Clock:
        return self._clock

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "Repository":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def add(
        self,
        kind: Kind,
        title: str,
        list_name: Optional[str] = None,
        due_on: Optional[date] = None,
    ) -> Entry:
        title = normalise_title(title)
        list_name = normalise_list_name(list_name, kind)
        created_at = self._clock.now()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO entries"
                " (kind, title, list_name, state, created_at, due_on)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    kind.value,
                    title,
                    list_name,
                    State.ACTIVE.value,
                    _dump(created_at),
                    _dump_day(due_on),
                ),
            )
            entry_id = int(cur.lastrowid)
        return Entry(
            id=entry_id,
            kind=kind,
            title=title,
            list_name=list_name,
            state=State.ACTIVE,
            created_at=created_at,
            due_on=due_on,
        )

    def get(self, entry_id: int) -> Entry:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM entries WHERE id = ?", (entry_id,)
            ).fetchone()
        if row is None:
            raise EntryNotFound(entry_id)
        return _load(row)

    def list_entries(
        self,
        state: Optional[State] = State.ACTIVE,
        kind: Optional[Kind] = None,
        list_name: Optional[str] = None,
    ) -> List[Entry]:
        sql = "SELECT * FROM entries WHERE 1 = 1"
        params: List[str] = []
        if state is not None:
            sql += " AND state = ?"
            params.append(state.value)
        if kind is not None:
            sql += " AND kind = ?"
            params.append(kind.value)
        if list_name is not None:
            sql += " AND list_name = ?"
            params.append(" ".join(list_name.split()).lower())
        sql += " ORDER BY id"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [_load(row) for row in rows]

    def list_names(self, state: Optional[State] = State.ACTIVE) -> List[str]:
        """Names of lists that hold at least one entry in *state*."""
        sql = "SELECT DISTINCT list_name FROM entries WHERE list_name IS NOT NULL"
        params: List[str] = []
        if state is not None:
            sql += " AND state = ?"
            params.append(state.value)
        sql += " ORDER BY list_name"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [row["list_name"] for row in rows]

    def complete(self, entry_id: int) -> Entry:
        with self._lock:
            return self._save(self.get(entry_id).complete(self._clock.now()))

    def reopen(self, entry_id: int) -> Entry:
        with self._lock:
            return self._save(self.get(entry_id).reopen())

    def rename(self, entry_id: int, title: str) -> Entry:
        with self._lock:
            return self._save(self.get(entry_id).rename(title))

    def set_due(
        self, entry_id: int, due_on: Optional[date], title: Optional[str] = None
    ) -> Entry:
        """Set or, with None, remove the due date, and change the title if given."""
        with self._lock:
            entry = self.get(entry_id).with_due(due_on)
            return self._save(entry if title is None else entry.rename(title))

    def move(self, entry_id: int, kind: Kind, list_name: Optional[str] = None) -> Entry:
        with self._lock:
            return self._save(self.get(entry_id).move(kind, list_name))

    def _save(self, entry: Entry) -> Entry:
        with self._lock:
            self._conn.execute(
                "UPDATE entries SET kind = ?, title = ?, list_name = ?, state = ?,"
                " completed_at = ?, due_on = ? WHERE id = ?",
                (
                    entry.kind.value,
                    entry.title,
                    entry.list_name,
                    entry.state.value,
                    None if entry.completed_at is None else _dump(entry.completed_at),
                    _dump_day(entry.due_on),
                    entry.id,
                ),
            )
        return entry


def _use_wal(conn: sqlite3.Connection) -> None:
    """Switch to a write-ahead log, waiting for others that open the file too.

    SQLite does not apply its own waiting time to this switch.
    """
    give_up = time.monotonic() + _OPEN_WAIT
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or time.monotonic() > give_up:
                raise
        time.sleep(0.02)


def _dump(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("Quick-list times must be timezone-aware.")
    return moment.astimezone(timezone.utc).isoformat()


def _dump_day(day: Optional[date]) -> Optional[str]:
    return None if day is None else day.isoformat()


def _load(row: sqlite3.Row) -> Entry:
    completed_at = row["completed_at"]
    # The dashboard reads a database from before due dates without upgrading it.
    due_on = row["due_on"] if "due_on" in row.keys() else None
    return Entry(
        id=row["id"],
        kind=Kind(row["kind"]),
        title=row["title"],
        list_name=row["list_name"],
        state=State(row["state"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        completed_at=(
            None if completed_at is None else datetime.fromisoformat(completed_at)
        ),
        due_on=None if due_on is None else date.fromisoformat(due_on),
    )


__all__ = ["EntryNotFound", "Repository"]
