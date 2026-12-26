"""What becomes of chats when a backup is put back."""

from __future__ import annotations

import shutil
import sqlite3

import pytest

from openjarvis.chats import ChatStore
from openjarvis.chats.carry_over import carry_over
from tests.chats.test_store import message, save, texts


@pytest.fixture
def folder(tmp_path):
    return tmp_path


def edit(path):
    return _Open(path)


class _Open:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.store = ChatStore(self.path)
        return self.store

    def __exit__(self, *_):
        self.store.close()


def ids(store):
    return sorted(chat["id"] for chat in store.summaries())


def copy(path, name):
    """A backup of *path*, which nothing has open."""
    return shutil.copyfile(path, path.with_name(name))


def test_newer_chats_and_messages_stay_and_deleted_ones_come_back(folder):
    now = folder / "chats.db"
    with edit(now) as chats:
        save(chats, "kept", message("1"), message("2", "half a"), at=100, title="Old")
        save(chats, "deleted", message("1", "bring me back"), at=100)
        known_as = chats.id
    backup = copy(now, "backup.db")
    with edit(now) as chats:
        save(chats, "kept", message("2", "half a reply"), at=200, title="New")
        save(chats, "kept", message("3"), message("4", "last"), at=300)
        save(chats, "newer", message("1", "new"), at=300)
        chats.delete("deleted")

    carry_over(backup, now, undo=False)

    with edit(backup) as chats:
        assert ids(chats) == ["deleted", "kept", "newer"]
        assert texts(chats, "kept") == ["hi", "half a reply", "hi", "last"]
        assert texts(chats, "deleted") == ["bring me back"]
        assert chats.get("kept")["title"] == "New"
        assert chats.get("kept")["updatedAt"] == 300
        assert chats.deleted() == []
        # Browsers go on as before, and can write in the chat that came back.
        assert (chats.id, chats.restored()) == (known_as, "")
        save(chats, "deleted", message("2", "again"), at=400)
        save(chats, "kept", message("5", "after"), at=400)
        assert texts(chats, "deleted")[-1] == "again"
        assert texts(chats, "kept")[-1] == "after"


def test_messages_an_import_dropped_come_back_in_order(folder):
    now = folder / "chats.db"
    with edit(now) as chats:
        save(chats, "a", *(message(str(n), f"text {n}") for n in range(4)))
    backup = copy(now, "backup.db")
    with edit(now) as chats:
        old = chats.get("a")
        chats.replace([{**old, "messages": old["messages"][:2]}])
        save(chats, "a", message("new", "text 4"), at=200)

    carry_over(backup, now, undo=False)

    with edit(backup) as chats:
        assert texts(chats, "a") == [f"text {n}" for n in range(5)]


def test_a_chat_deleted_before_the_backup_stays_deleted(folder):
    now = folder / "chats.db"
    with edit(now) as chats:
        save(chats, "a", message("1"))
        chats.delete("a")
    backup = copy(now, "backup.db")
    with edit(now) as chats:
        save(chats, "b", message("1"))
        chats.delete("b")

    carry_over(backup, now, undo=False)

    with edit(backup) as chats:
        assert ids(chats) == []
        assert chats.deleted() == ["a", "b"]


def test_a_chat_that_is_there_now_stays_even_if_the_backup_has_it_as_deleted(folder):
    now = folder / "chats.db"
    with edit(now) as chats:
        save(chats, "a", message("1"))
        everything = chats.everything()
        chats.delete("a")
    backup = copy(now, "backup.db")
    with edit(now) as chats:
        chats.replace(everything)  # imported again

    carry_over(backup, now, undo=False)

    with edit(backup) as chats:
        assert ids(chats) == ["a"]
        assert chats.deleted() == []


def test_undoing_takes_out_what_came_back_unless_it_was_used(folder):
    now = folder / "chats.db"
    with edit(now) as chats:
        for name in ("untouched", "used"):
            save(chats, name, message("1"))
    first = copy(now, "first.db")
    with edit(now) as chats:
        chats.delete("untouched")
        chats.delete("used")
    before = copy(now, "before.db")
    carry_over(first, now, undo=False)
    with edit(first) as chats:
        save(chats, "used", message("2", "since"), at=9_000_000_000_000)
        save(chats, "new", message("1"))

    carry_over(before, first, undo=True)

    with edit(before) as chats:
        assert ids(chats) == ["new", "used"]
        assert texts(chats, "used") == ["hi", "since"]
        assert chats.deleted() == ["untouched"]


@pytest.mark.parametrize("there", [None, "empty"])
def test_browsers_send_their_chats_again_when_the_present_ones_are_lost(folder, there):
    now = folder / "chats.db"
    with edit(now) as chats:
        save(chats, "a", message("1"))
        known_as = chats.id
    backup = copy(now, "backup.db")
    if there == "empty":
        now.write_bytes(b"")

    carry_over(backup, now if there else None, undo=False)

    with edit(backup) as chats:
        assert ids(chats) == ["a"]
        assert chats.id == known_as
        assert chats.restored()


def test_a_backup_of_an_empty_file_keeps_what_is_there(folder):
    now = folder / "chats.db"
    with edit(now) as chats:
        save(chats, "a", message("1"))
        known_as = chats.id
    backup = folder / "backup.db"
    backup.touch()

    carry_over(backup, now, undo=False)

    with edit(backup) as chats:
        assert ids(chats) == ["a"]
        assert chats.id == known_as


def test_the_restored_file_needs_no_other(folder):
    now = folder / "chats.db"
    with edit(now) as chats:
        save(chats, "a", message("1"))
        backup = folder / "backup.db"
        with sqlite3.connect(now) as live, sqlite3.connect(backup) as target:
            live.backup(target)
        # The present chats are still in the log of a Jarvis that was killed.
        save(chats, "b", message("1"))

        carry_over(backup, now, undo=False)

    assert [p.name for p in folder.glob("backup.db*")] == ["backup.db"]
    with edit(backup) as chats:
        assert ids(chats) == ["a", "b"]
