"""SQLite store for the dashboard's chats (``<OPENJARVIS_HOME>/chats.db``).

Chats and messages use the names the dashboard and its export files use
(``createdAt``, ``updatedAt``). Times are milliseconds since 1970, set by the
browser that made the change.

Saving adds to a chat and never takes anything out of it, so that these are
all safe: saving the same thing twice, two tabs writing in one chat, and a move
of a browser's older chats that stops halfway and starts again. A message that
is already there is replaced only by one saved later, so an old copy cannot
undo a newer reply. A deleted chat leaves its ID behind, without its text, and
saving it again is refused: otherwise the next tab or browser that still has a
copy would bring it back.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Union

from openjarvis.security.file_utils import secure_create

VERSION = 1
NEW_CHAT = "New chat"

_SCHEMA = (
    "CREATE TABLE about (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    """
    CREATE TABLE chats (
        id         TEXT PRIMARY KEY,
        title      TEXT NOT NULL,
        model      TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    )
    """,
    # data is the message as JSON, with everything the dashboard shows of it.
    """
    CREATE TABLE messages (
        chat_id  TEXT NOT NULL REFERENCES chats (id) ON DELETE CASCADE,
        id       TEXT NOT NULL,
        position INTEGER NOT NULL,
        saved_at INTEGER NOT NULL,
        data     TEXT NOT NULL,
        PRIMARY KEY (chat_id, id)
    )
    """,
    "CREATE INDEX messages_in_order ON messages (chat_id, position)",
    "CREATE TABLE deleted_chats (id TEXT PRIMARY KEY, deleted_at INTEGER NOT NULL)",
)


class ChatDeleted(LookupError):
    """The chat was deleted, so nothing may be added to it."""


def default_path() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir() / "chats.db"


def _whole(text: str) -> str:
    """*text* without halves of characters, which SQLite and UTF-8 refuse.

    JavaScript leaves one behind where it cuts a text in the middle of an emoji.
    """
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _message_json(message: Mapping[str, Any]) -> str:
    return _whole(json.dumps(message, ensure_ascii=False, separators=(",", ":")))


def _chat(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "model": row["model"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


class ChatStore:
    def __init__(self, path: Union[Path, str, None] = None) -> None:
        self.path = Path(path).expanduser() if path else default_path()
        if not self.path.exists():
            secure_create(self.path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            self.path, isolation_level=None, check_same_thread=False, timeout=10
        )
        try:
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA foreign_keys = ON")
            # Overwrites deleted text instead of only marking its place as free.
            self._conn.execute("PRAGMA secure_delete = ON")
            self._create_tables()
            #: Tells this database from another, such as one started afresh.
            self.id: str = self._conn.execute(
                "SELECT value FROM about WHERE key = 'id'"
            ).fetchone()[0]
        except BaseException:
            self._conn.close()
            raise

    def _create_tables(self) -> None:
        with self._transaction():
            version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            if version > VERSION:
                raise sqlite3.DatabaseError(
                    "chats.db was made by a newer version of Jarvis"
                )
            if version == VERSION:
                return
            for statement in _SCHEMA:
                self._conn.execute(statement)
            self._conn.execute(
                "INSERT INTO about (key, value) VALUES ('id', ?)", (uuid.uuid4().hex,)
            )
            self._conn.execute(f"PRAGMA user_version = {VERSION}")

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

    # -- reading -------------------------------------------------------------

    def restored(self) -> str:
        """Which backup was put back after the chats were lost, or nothing.

        Chats that browsers moved here since that backup may be missing.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM about WHERE key = 'restored'"
            ).fetchone()
        return row["value"] if row else ""

    def summaries(self) -> list[dict[str, Any]]:
        """Every chat with its number of messages, the latest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT *, (SELECT COUNT(*) FROM messages WHERE chat_id = chats.id)"
                " AS message_count FROM chats ORDER BY updated_at DESC, id"
            ).fetchall()
        return [{**_chat(row), "messageCount": row["message_count"]} for row in rows]

    def get(self, chat_id: str) -> dict[str, Any] | None:
        """One chat with its messages, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
            if row is None:
                return None
            messages = self._conn.execute(
                "SELECT data FROM messages WHERE chat_id = ? ORDER BY position",
                (chat_id,),
            ).fetchall()
        return {**_chat(row), "messages": [json.loads(m["data"]) for m in messages]}

    def everything(self) -> list[dict[str, Any]]:
        """Every chat with its messages, all as of the same moment."""
        with self._lock:
            chats = {
                row["id"]: {**_chat(row), "messages": []}
                for row in self._conn.execute(
                    "SELECT * FROM chats ORDER BY updated_at DESC, id"
                )
            }
            for row in self._conn.execute(
                "SELECT chat_id, data FROM messages ORDER BY chat_id, position"
            ):
                chats[row["chat_id"]]["messages"].append(json.loads(row["data"]))
        return list(chats.values())

    def deleted(self) -> list[str]:
        """The IDs of deleted chats, so that a browser can tell them from lost ones."""
        with self._lock:
            rows = self._conn.execute("SELECT id FROM deleted_chats ORDER BY id")
            return [row["id"] for row in rows]

    def is_deleted(self, chat_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM deleted_chats WHERE id = ?", (chat_id,)
            ).fetchone()
        return row is not None

    # -- changing ------------------------------------------------------------

    def save(
        self,
        chat_id: str,
        *,
        model: str,
        created_at: int,
        updated_at: int,
        messages: Iterable[Mapping[str, Any]] = (),
        title: str | None = None,
    ) -> int:
        """Add to a chat, making it if needed. Return how many messages it has.

        *messages* are the new or changed ones, saved as of *updated_at*. A
        *title* of None leaves the present one. Raises ChatDeleted.
        """
        with self._transaction():
            if self._conn.execute(
                "SELECT 1 FROM deleted_chats WHERE id = ?", (chat_id,)
            ).fetchone():
                raise ChatDeleted(chat_id)
            self._save(chat_id, title, model, created_at, updated_at, messages)
            return self._conn.execute(
                "SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,)
            ).fetchone()[0]

    def _save(
        self,
        chat_id: str,
        title: str | None,
        model: str,
        created_at: int,
        updated_at: int,
        messages: Iterable[Mapping[str, Any]],
    ) -> None:
        shown = None if title is None else _whole(title)
        self._conn.execute(
            """
            INSERT INTO chats (id, title, model, created_at, updated_at)
            VALUES (:id, COALESCE(:title, :new), :model, :created_at, :updated_at)
            ON CONFLICT (id) DO UPDATE SET
                title = CASE WHEN :updated_at >= updated_at
                        THEN COALESCE(:title, title) ELSE title END,
                model = CASE WHEN :updated_at >= updated_at
                        THEN :model ELSE model END,
                updated_at = MAX(updated_at, :updated_at)
            """,
            {
                "id": chat_id,
                "title": shown,
                "new": NEW_CHAT,
                "model": _whole(model),
                "created_at": created_at,
                "updated_at": updated_at,
            },
        )
        position = self._conn.execute(
            "SELECT COALESCE(MAX(position), 0) FROM messages WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()[0]
        self._conn.executemany(
            """
            INSERT INTO messages (chat_id, id, position, saved_at, data)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (chat_id, id) DO UPDATE SET
                saved_at = excluded.saved_at, data = excluded.data
            WHERE excluded.saved_at >= saved_at
            """,
            [
                (chat_id, _whole(m["id"]), number, updated_at, _message_json(m))
                for number, m in enumerate(messages, start=position + 1)
            ],
        )

    def delete(self, chat_id: str) -> bool:
        """Delete a chat for good. False if there was none.

        The ID is kept either way: a browser may still hold a copy that has
        not been moved here yet.
        """
        with self._transaction():
            deleted = self._delete([chat_id])
        self._forget_old_pages()
        return deleted > 0

    def _delete(self, chat_ids: list[str]) -> int:
        now = int(time.time() * 1000)
        self._conn.executemany(
            "INSERT OR IGNORE INTO deleted_chats (id, deleted_at) VALUES (?, ?)",
            [(chat_id, now) for chat_id in chat_ids],
        )
        return self._conn.executemany(
            "DELETE FROM chats WHERE id = ?", [(chat_id,) for chat_id in chat_ids]
        ).rowcount

    def replace(self, chats: Iterable[Mapping[str, Any]]) -> list[str]:
        """Put *chats* in place of every chat, all together or not at all.

        The user chose them, so a chat among them that was deleted comes back.
        Returns the IDs of the chats that are gone after it.
        """
        with self._transaction():
            gone = dict.fromkeys(
                r["id"] for r in self._conn.execute("SELECT id FROM chats")
            )
            self._delete(list(gone))
            for chat in chats:
                gone.pop(chat["id"], None)
                self._conn.execute(
                    "DELETE FROM deleted_chats WHERE id = ?", (chat["id"],)
                )
                self._save(
                    chat["id"],
                    chat["title"],
                    chat["model"],
                    chat["createdAt"],
                    chat["updatedAt"],
                    chat["messages"],
                )
        self._forget_old_pages()
        return list(gone)

    def _forget_old_pages(self) -> None:
        """Take deleted text out of the write-ahead log too, if nobody reads it."""
        with self._lock:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            except sqlite3.Error:
                pass  # It goes with a later checkpoint; the chat is deleted.


__all__ = ["NEW_CHAT", "ChatDeleted", "ChatStore", "default_path"]
