"""SQLite store for reminders (``<OPENJARVIS_HOME>/reminders.db``).

Times are Unix timestamps. Every process (server, CLI chat, Telegram) can add
reminders here; only the server's ReminderService delivers them.

Delivery has two steps. ``start_delivery`` moves a due reminder to
``sending`` with a conditional UPDATE, so only one process shows it, and
``finish_delivery`` marks it done once the notification was shown. If showing
it fails, ``retry_later`` puts it back to pending with a retry time. A
reminder left in ``sending`` by a process that stopped mid-delivery can be
taken again after ``SENDING_LEASE`` seconds.

A repeating reminder is a series of rows with the same ``series_id``, of which
one waits at a time and holds the ``repeat_rule``. Ending that one, whether it
was shown, missed or skipped, adds the next in the same transaction, so a
crash can neither lose the series nor add a time twice. Times that passed
while Jarvis was closed are not added one by one: see ``_add_next``. A snoozed
reminder is a row of its own without a rule, so the series keeps its times.
"""

from __future__ import annotations

import logging
import math
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional, Union

from openjarvis.reminders.repeats import Repeat

logger = logging.getLogger(__name__)

PENDING = "pending"
SENDING = "sending"
DONE = "done"
CANCELLED = "cancelled"
MISSED = "missed"

SENDING_LEASE = 300.0
MISSED_AFTER_HOURS = 12
# The source of a reminder whose series was stopped while it was being shown.
_STOPPED = "stopped"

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
    retry_at   REAL,
    repeat_rule TEXT,
    series_id  INTEGER
);
CREATE INDEX IF NOT EXISTS reminders_due ON reminders (status, due_at);
"""

# Columns added after the first release, for databases created before them.
_ADDED_COLUMNS = {
    "attempts": "INTEGER NOT NULL DEFAULT 0",
    "retry_at": "REAL",
    "repeat_rule": "TEXT",
    "series_id": "INTEGER",
}
# Made once those columns are there. A series has each time only once.
_SERIES_INDEX = """
CREATE UNIQUE INDEX IF NOT EXISTS reminders_series
    ON reminders (series_id, due_at) WHERE repeat_rule IS NOT NULL
"""

MAX_TEXT = 300
_BEING_SHOWN = "This reminder is being shown right now. Try again in a moment."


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
    repeat_rule: Optional[str] = None
    series_id: Optional[int] = None

    @property
    def repeat(self) -> Optional[Repeat]:
        """The rule, or None if it does not repeat or the rule is unreadable."""
        if not self.repeat_rule:
            return None
        try:
            return Repeat.from_rule(self.repeat_rule)
        except ValueError:
            return None

    @property
    def number(self) -> int:
        """The number to show: a repeating reminder keeps its first one."""
        return self.series_id if self.repeat_rule and self.series_id else self.id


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
        self._conn.execute(_SERIES_INDEX)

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

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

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
            repeat_rule=row["repeat_rule"],
            series_id=row["series_id"],
        )

    def add(
        self,
        text: str,
        due_at: float,
        source: str = "",
        *,
        repeat: Optional[Repeat] = None,
    ) -> Reminder:
        """Add a reminder. With *repeat*, *due_at* is the first of a series."""
        text = " ".join((text or "").split())
        if not text:
            raise ValueError("Say what the reminder is for.")
        if len(text) > MAX_TEXT:
            raise ValueError("That reminder is too long.")
        with self._transaction():
            added = self._insert(
                text, due_at, source, repeat_rule=repeat.rule if repeat else None
            )
            if repeat:
                self._conn.execute(
                    "UPDATE reminders SET series_id = id WHERE id = ?", (added,)
                )
        return self.get(added)  # type: ignore[return-value]

    def _insert(
        self,
        text: str,
        due_at: float,
        source: str,
        *,
        repeat_rule: Optional[str] = None,
        series_id: Optional[int] = None,
    ) -> int:
        cur = self._conn.execute(
            "INSERT INTO reminders (text, due_at, created_at, status, source,"
            " repeat_rule, series_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                text,
                float(due_at),
                time.time(),
                PENDING,
                source,
                repeat_rule,
                series_id,
            ),
        )
        return int(cur.lastrowid or 0)

    def _add_next(self, ended: Reminder, now: float) -> None:
        """Add the time that follows *ended* in its series, if it repeats.

        That is the first one still to come. After a missed one it can also be
        the latest that has passed, if Jarvis can still show it, so a week with
        the PC off ends in one notification at most.
        """
        if not ended.repeat_rule:
            return
        repeat = ended.repeat
        if repeat is None:
            logger.warning(
                "Reminder %s has a repeat this version cannot read, so it stops: %s",
                ended.id,
                ended.repeat_rule,
            )
            return
        due_at = repeat.next_after(max(now, ended.due_at))
        if ended.status == MISSED:
            latest = repeat.latest_by(now)
            if latest > ended.due_at and now - latest <= MISSED_AFTER_HOURS * 3600:
                due_at = latest
        self._insert(
            ended.text,
            due_at,
            ended.source,
            repeat_rule=ended.repeat_rule,
            series_id=ended.series_id,
        )

    def get(self, reminder_id: int) -> Optional[Reminder]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
            ).fetchone()
        return self._row(row) if row else None

    def origin(self, reminder: Reminder) -> int:
        """The id that a reminder shares with its repeats and snoozed copies."""
        while reminder.series_id is None:
            copied = re.fullmatch(r"later:(\d+)", reminder.source)
            original = self.get(int(copied[1])) if copied else None
            if original is None or original.id >= reminder.id:
                return reminder.id
            reminder = original
        return reminder.series_id

    def later_time_shown(self, reminder: Reminder) -> bool:
        """Whether its series has gone off again since, at one of its own times."""
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM reminders WHERE series_id = ? AND status = ?"
                " AND repeat_rule IS NOT NULL AND due_at > ?",
                (reminder.series_id, DONE, reminder.due_at),
            ).fetchone()
        return row is not None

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

    def finish_delivery(
        self, reminder_id: int, status: str = DONE, now: Optional[float] = None
    ) -> bool:
        """Mark a reminder taken with ``start_delivery`` as *status*."""
        now = time.time() if now is None else now
        with self._transaction():
            return self._end(reminder_id, status, now, "status = ?", (SENDING,))

    def _end(
        self, reminder_id: int, status: str, now: float, when: str, values: tuple
    ) -> bool:
        """Give a reminder its final status if *when* holds, and add its next time."""
        cur = self._conn.execute(
            "UPDATE reminders SET status = ?, fired_at = ?, retry_at = NULL"
            f" WHERE id = ? AND {when}",
            (status, now, reminder_id, *values),
        )
        if cur.rowcount != 1:
            return False
        self._add_next(self.get(reminder_id), now)  # type: ignore[arg-type]
        return True

    def retry_later(self, reminder_id: int, retry_at: float) -> bool:
        """Put a reminder whose delivery failed back to pending until *retry_at*.

        One whose series was stopped meanwhile is cancelled instead.
        """
        with self._transaction():
            stopped = self._conn.execute(
                "UPDATE reminders SET status = ?, retry_at = NULL"
                " WHERE id = ? AND status = ? AND source = ?",
                (CANCELLED, reminder_id, SENDING, _STOPPED),
            )
            cur = self._conn.execute(
                "UPDATE reminders SET status = ?, retry_at = ?"
                " WHERE id = ? AND status = ?",
                (PENDING, retry_at, reminder_id, SENDING),
            )
            return stopped.rowcount + cur.rowcount == 1

    def is_superseded(self, reminder: Reminder, now: float) -> bool:
        """Whether a later one of the same series is due too, so this can go."""
        if reminder.series_id is None:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM reminders WHERE series_id = ? AND status IN (?, ?)"
                " AND due_at <= ? AND (due_at > ? OR (due_at = ? AND id > ?))",
                (
                    reminder.series_id,
                    PENDING,
                    SENDING,
                    now,
                    reminder.due_at,
                    reminder.due_at,
                    reminder.id,
                ),
            ).fetchone()
        return row is not None

    def cancel(self, reminder_id: int) -> bool:
        """Cancel a reminder that is pending (or whose delivery was abandoned).

        Of a repeating reminder this skips one time only; ``stop_series`` ends
        it. False if it was already shown or is being shown right now.
        """
        now = time.time()
        with self._transaction():
            return self._end(reminder_id, CANCELLED, now, *_can_change(now))

    def cancel_pending(self, reminder_id: int) -> bool:
        """Cancel only before delivery starts, for the dashboard's explicit action."""
        now = time.time()
        with self._transaction():
            return self._end(reminder_id, CANCELLED, now, "status = ?", (PENDING,))

    def stop_series(self, reminder_id: int) -> bool:
        """End the series that *reminder_id* belongs to, snoozed ones included.

        Any reminder of the series will do, also one that has been shown. One
        being shown right now stays, but nothing follows it. False if nothing
        of it was left.
        """
        now = time.time()
        when, values = _can_change(now)
        with self._transaction():
            asked = self.get(reminder_id)
            if asked is None or asked.series_id is None:
                return False
            stopped = self._conn.execute(
                "UPDATE reminders SET status = ?, fired_at = ?, retry_at = NULL"
                f" WHERE series_id = ? AND {when}",
                (CANCELLED, now, asked.series_id, *values),
            )
            # What is left is being shown: it adds no next time and is not retried.
            ending = self._conn.execute(
                "UPDATE reminders SET repeat_rule = NULL, source = ?"
                " WHERE series_id = ? AND status = ? AND source != ?",
                (_STOPPED, asked.series_id, SENDING, _STOPPED),
            )
            return stopped.rowcount + ending.rowcount > 0

    def create_later(self, reminder_id: int, due_at: float) -> Reminder:
        """Set a delivered or missed reminder again, keeping the original record.

        One whose notification failed counts as delivered: the desktop buddy has
        shown it, so it can be snoozed there, and is not tried again.
        Only one later occurrence waits at a time: while it does, asking again
        moves it to the new time, whether of the reminder itself or of a copy
        that was snoozed before. If the reminder repeats and goes off then
        anyway, that one is returned instead of a second. ValueError if it is
        being shown right now.
        """
        now = time.time()
        if not math.isfinite(due_at) or due_at <= now:
            raise ValueError("Choose a time in the future.")
        source = f"later:{reminder_id}"
        when, values = _can_change(now)
        with self._transaction():
            original = self.get(reminder_id)
            if original and original.status == PENDING and original.attempts:
                self._end(reminder_id, DONE, now, "status = ?", (PENDING,))
                original = self.get(reminder_id)
            existing = self._waiting_copy(original) if original else None
            regular = self._conn.execute(
                "SELECT id FROM reminders WHERE series_id = ? AND status = ?"
                " AND repeat_rule IS NOT NULL AND ABS(due_at - ?) < 60",
                (original.series_id if original else None, PENDING, due_at),
            ).fetchone()
            if existing:
                # A delivery whose lease ran out was abandoned, as in cancel().
                cur = self._conn.execute(
                    "UPDATE reminders SET status = ?, due_at = ?, attempts = 0,"
                    f" retry_at = NULL WHERE id = ? AND {when}",
                    (
                        CANCELLED if regular else PENDING,
                        due_at,
                        existing.id,
                        *values,
                    ),
                )
                if cur.rowcount != 1:
                    raise ValueError(_BEING_SHOWN)
            elif original is not None and original.status == SENDING:
                raise ValueError(_BEING_SHOWN)
            elif original is None or original.status not in (DONE, MISSED):
                raise ValueError("Only a sent or missed reminder can be set again.")
            if regular:
                result = regular["id"]
            elif existing:
                result = existing.id
            else:
                result = self._insert(
                    original.text, due_at, source, series_id=original.series_id
                )
            return self.get(result)  # type: ignore[return-value]

    def _waiting_copy(self, reminder: Reminder) -> Optional[Reminder]:
        """The snoozed copy that waits for *reminder* or for one it came from."""
        origin = self.origin(reminder)
        rows = self._conn.execute(
            "SELECT * FROM reminders WHERE source LIKE 'later:%' AND id != ?"
            " AND status IN (?, ?) AND repeat_rule IS NULL ORDER BY id",
            (reminder.id, PENDING, SENDING),
        ).fetchall()
        copies = (self._row(row) for row in rows)
        return next((c for c in copies if self.origin(c) == origin), None)


def _can_change(now: float) -> tuple[str, tuple]:
    """The condition for a reminder that waits, or whose delivery was abandoned."""
    return (
        "(status = ? OR (status = ? AND retry_at <= ?))",
        (PENDING, SENDING, now),
    )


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
    "MISSED_AFTER_HOURS",
    "PENDING",
    "SENDING",
    "SENDING_LEASE",
    "Reminder",
    "ReminderStore",
    "get_store",
]
