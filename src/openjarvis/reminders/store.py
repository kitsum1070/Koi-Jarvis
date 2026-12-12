"""SQLite store for reminders (``<OPENJARVIS_HOME>/reminders.db``).

Times are Unix timestamps. Every process (server, CLI chat, Telegram) can add
reminders here; only the server's ReminderService delivers them.

Delivery has two steps. ``start_delivery`` moves a due reminder to
``sending`` with a conditional UPDATE, so only one process shows it, and
``finish_delivery`` marks it done once the notification was shown. If showing
it fails, ``retry_later`` puts it back to pending with a retry time. A
reminder left in ``sending`` by a process that stopped mid-delivery can be
taken again after ``SENDING_LEASE`` seconds.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Union

PENDING = "pending"
SENDING = "sending"
DONE = "done"
CANCELLED = "cancelled"
MISSED = "missed"

SENDING_LEASE = 300.0

# retry_at: while pending, when to try again after a failed delivery (NULL
# means at due_at); while sending, when the delivery counts as abandoned.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    due_at     REAL NOT NULL,
    created_at REAL NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending',
    fired_at   REAL,
    source     TEXT NOT NULL DEFAULT '',
    attempts   INTEGER NOT NULL DEFAULT 0,
    retry_at   REAL
);
CREATE INDEX IF NOT EXISTS reminders_due ON reminders (status, due_at);
"""

# Columns added after the first release, for databases created before them.
_ADDED_COLUMNS = {
    "attempts": "INTEGER NOT NULL DEFAULT 0",
    "retry_at": "REAL",
}

MAX_TEXT = 300


@dataclass(frozen=True, slots=True)
class Reminder:
    id: int
    text: str
    due_at: float
    created_at: float
    status: str
    fired_at: Optional[float]
    source: str
    attempts: int = 0
    retry_at: Optional[float] = None


def default_path() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir() / "reminders.db"


class ReminderStore:
    def __init__(self, path: Union[Path, str, None] = None) -> None:
        self.path = Path(path).expanduser() if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            self.path, isolation_level=None, check_same_thread=False, timeout=10
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(_SCHEMA)
        self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        have = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(reminders)")
        }
        for name, decl in _ADDED_COLUMNS.items():
            if name in have:
                continue
            try:
                self._conn.execute(f"ALTER TABLE reminders ADD COLUMN {name} {decl}")
            except sqlite3.OperationalError as exc:
                # Another process opening the same file added it first.
                if "duplicate column" not in str(exc).lower():
                    raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row(row: sqlite3.Row) -> Reminder:
        return Reminder(
            id=row["id"],
            text=row["text"],
            due_at=row["due_at"],
            created_at=row["created_at"],
            status=row["status"],
            fired_at=row["fired_at"],
            source=row["source"],
            attempts=row["attempts"],
            retry_at=row["retry_at"],
        )

    def add(self, text: str, due_at: float, source: str = "") -> Reminder:
        text = " ".join((text or "").split())
        if not text:
            raise ValueError("Say what the reminder is for.")
        if len(text) > MAX_TEXT:
            raise ValueError("That reminder is too long.")
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO reminders (text, due_at, created_at, status, source)"
                " VALUES (?, ?, ?, ?, ?)",
                (text, float(due_at), now, PENDING, source),
            )
            return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def get(self, reminder_id: int) -> Optional[Reminder]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
            ).fetchone()
        return self._row(row) if row else None

    def pending(self) -> List[Reminder]:
        """Reminders not shown yet, including any being shown right now."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reminders WHERE status IN (?, ?) ORDER BY due_at, id",
                (PENDING, SENDING),
            ).fetchall()
        return [self._row(r) for r in rows]

    def recent(self, since: float) -> List[Reminder]:
        """Reminders delivered, missed or cancelled since *since*."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reminders WHERE status NOT IN (?, ?) AND"
                " COALESCE(fired_at, due_at) >= ? ORDER BY due_at, id",
                (PENDING, SENDING, since),
            ).fetchall()
        return [self._row(r) for r in rows]

    def due(self, now: Optional[float] = None) -> List[Reminder]:
        """Reminders to deliver at *now*: due ones, failed ones whose retry
        time has come, and abandoned deliveries."""
        now = time.time() if now is None else now
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reminders WHERE status IN (?, ?)"
                " AND COALESCE(retry_at, due_at) <= ? ORDER BY due_at, id",
                (PENDING, SENDING, now),
            ).fetchall()
        return [self._row(r) for r in rows]

    def next_due_at(self) -> Optional[float]:
        """The earliest time ``due`` will return something."""
        with self._lock:
            row = self._conn.execute(
                "SELECT MIN(COALESCE(retry_at, due_at)) FROM reminders"
                " WHERE status IN (?, ?)",
                (PENDING, SENDING),
            ).fetchone()
        return row[0] if row and row[0] is not None else None

    def start_delivery(
        self, reminder_id: int, now: Optional[float] = None
    ) -> Optional[Reminder]:
        """Take a due reminder for delivery by this process.

        Returns it with ``attempts`` counting this attempt, or None if it is
        not due or another process is delivering it.
        """
        now = time.time() if now is None else now
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reminders SET status = ?, attempts = attempts + 1,"
                " retry_at = ? WHERE id = ? AND status IN (?, ?)"
                " AND COALESCE(retry_at, due_at) <= ?",
                (SENDING, now + SENDING_LEASE, reminder_id, PENDING, SENDING, now),
            )
            if cur.rowcount != 1:
                return None
            return self.get(reminder_id)

    def finish_delivery(self, reminder_id: int, status: str = DONE) -> bool:
        """Mark a reminder taken with ``start_delivery`` as *status*."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reminders SET status = ?, fired_at = ?, retry_at = NULL"
                " WHERE id = ? AND status = ?",
                (status, time.time(), reminder_id, SENDING),
            )
        return cur.rowcount == 1

    def retry_later(self, reminder_id: int, retry_at: float) -> bool:
        """Put a reminder whose delivery failed back to pending until *retry_at*."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reminders SET status = ?, retry_at = ?"
                " WHERE id = ? AND status = ?",
                (PENDING, retry_at, reminder_id, SENDING),
            )
        return cur.rowcount == 1

    def cancel(self, reminder_id: int) -> bool:
        """Cancel a reminder that is pending (or whose delivery was abandoned).

        False if it was already shown or is being shown right now.
        """
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reminders SET status = ?, fired_at = ?, retry_at = NULL"
                " WHERE id = ? AND (status = ? OR (status = ? AND retry_at <= ?))",
                (CANCELLED, now, reminder_id, PENDING, SENDING, now),
            )
        return cur.rowcount == 1


_STORES: dict[str, ReminderStore] = {}
_STORES_LOCK = threading.Lock()


def get_store(path: Union[Path, str, None] = None) -> ReminderStore:
    """One store per database file in this process."""
    key = str(Path(path).expanduser() if path else default_path())
    with _STORES_LOCK:
        store = _STORES.get(key)
        if store is None:
            store = ReminderStore(key)
            _STORES[key] = store
        return store


__all__ = [
    "CANCELLED",
    "DONE",
    "MISSED",
    "PENDING",
    "SENDING",
    "SENDING_LEASE",
    "Reminder",
    "ReminderStore",
    "get_store",
]
