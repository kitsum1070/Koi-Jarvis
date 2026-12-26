"""Put the chats of a backup back without losing any that are there now.

A backup of chats is wanted because some are missing: deleted by mistake, or
lost with a damaged file. So it adds what is missing and takes nothing out.
Chats and messages written since the backup stay, and a message that is in both
is kept as it was saved last. A chat deleted since the backup comes back.
"""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from typing import Optional

from openjarvis.chats.store import ChatStore

# Chats that *restored* has as deleted and that nobody wrote in since. An
# earlier restore brought them back.
_BROUGHT_BACK = """
    SELECT chat.id FROM now.chats AS chat
    JOIN main.deleted_chats AS old ON old.id = chat.id
    WHERE chat.updated_at <= old.deleted_at
"""

_ADD_CHATS = """
    INSERT INTO main.chats (id, title, model, created_at, updated_at)
    SELECT id, title, model, created_at, updated_at FROM now.chats
    WHERE id NOT IN (SELECT id FROM left_out)
    ON CONFLICT (id) DO UPDATE SET
        title = excluded.title,
        model = excluded.model,
        updated_at = excluded.updated_at
    WHERE excluded.updated_at >= updated_at
"""

# New messages go after those of the backup, in the order they have now.
_ADD_MESSAGES = """
    INSERT INTO main.messages (chat_id, id, position, saved_at, data)
    SELECT new.chat_id, new.id, new.position + COALESCE(last.position, 0),
        new.saved_at, new.data
    FROM now.messages AS new
    LEFT JOIN last ON last.chat_id = new.chat_id
    WHERE new.chat_id NOT IN (SELECT id FROM left_out)
    ON CONFLICT (chat_id, id) DO UPDATE SET
        saved_at = excluded.saved_at, data = excluded.data
    WHERE excluded.saved_at >= saved_at
"""


def carry_over(restored: Path, current: Optional[Path], *, undo: bool) -> None:
    """Add the chats of *current* to *restored*, which replaces it.

    *current* is None when there is none that can be read. With *undo*,
    *restored* was made just before another restore, and chats which that one
    brought back are left out again.
    """
    # Makes the tables if the backup is of a file that had none yet.
    ChatStore(restored).close()
    with closing(sqlite3.connect(restored)) as conn:
        if current is None or not _add(conn, current, undo):
            # Browsers may have moved chats here after the backup was made.
            # This tells them to do so again.
            conn.execute(
                "INSERT OR REPLACE INTO about (key, value) VALUES ('restored', ?)",
                (uuid.uuid4().hex,),
            )
            conn.commit()
        # One file, with no log beside it that could go missing.
        conn.execute("PRAGMA journal_mode = DELETE")


def _add(conn: sqlite3.Connection, current: Path, undo: bool) -> bool:
    """Add everything of *current*. False if it is still empty."""
    conn.execute("ATTACH DATABASE ? AS now", (str(current),))
    try:
        if not conn.execute("PRAGMA now.table_info(messages)").fetchone():
            return False
        conn.execute("CREATE TEMP TABLE left_out (id TEXT PRIMARY KEY)")
        if undo:
            conn.execute(f"INSERT INTO left_out {_BROUGHT_BACK}")
        conn.execute(
            "CREATE TEMP TABLE last AS SELECT chat_id, MAX(position) AS position"
            " FROM main.messages GROUP BY chat_id"
        )
        conn.execute(_ADD_CHATS)
        conn.execute(_ADD_MESSAGES)
        conn.execute(
            "INSERT OR IGNORE INTO main.deleted_chats (id, deleted_at)"
            " SELECT id, deleted_at FROM now.deleted_chats"
        )
        conn.execute(
            "DELETE FROM main.deleted_chats WHERE id IN (SELECT id FROM main.chats)"
        )
        # Browsers know the file by these, and must go on taking it for the same.
        conn.execute("DELETE FROM main.about")
        conn.execute("INSERT INTO main.about SELECT key, value FROM now.about")
        conn.commit()
        return True
    finally:
        conn.rollback()
        conn.execute("DETACH DATABASE now")


__all__ = ["carry_over"]
