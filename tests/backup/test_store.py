"""Making, checking, listing and removing backups."""

from __future__ import annotations

import errno
import json
import logging
import os
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from openjarvis.backup import service, store
from openjarvis.backup.contents import PARTS
from openjarvis.backup.errors import BackupBusy, BackupError, BackupNotFound
from openjarvis.backup.locks import Working
from openjarvis.chats import ChatStore
from tests.backup.conftest import TOKEN


def _text_of(folder) -> bytes:
    return b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


def test_covers_every_part_and_can_be_read(full):
    made = store.create()

    assert made.parts == list(PARTS)
    assert store.list_backups() == [made]
    store.check(made)
    lists = sqlite3.connect(made.folder / "lists" / "quick_lists.db")
    assert lists.execute("SELECT title FROM entries").fetchall() == [("Buy milk",)]
    lists.close()
    assert (made.folder / "settings/skills/tidy/skill.toml").is_file()


def test_waits_for_windows_to_let_go_of_a_file(tmp_path, monkeypatch):
    source, target = tmp_path / "a", tmp_path / "b"
    source.write_text("x")
    tries, real = [], os.replace

    def scanned(*names):
        tries.append(names)
        if len(tries) < 3:
            raise PermissionError(errno.EACCES, "in use")
        real(*names)

    with monkeypatch.context() as patch:
        patch.setattr(store.os, "replace", scanned)
        patch.setattr(store.os, "name", "nt")
        patch.setattr(store.time, "sleep", lambda _: None)
        store.move(source, target)
    assert target.read_text() == "x"


def test_a_leftover_that_cannot_be_removed_stops_no_backup(full, monkeypatch):
    partial = store.saved_folder() / ".partial-2026-12-01-000000-1"
    partial.mkdir(parents=True)

    def stuck(_folder):
        raise PermissionError(errno.EACCES, "in use")

    monkeypatch.setattr(store, "_remove_folder", stuck)
    made = store.create()
    assert store.list_backups() == [made]


def test_an_empty_home_can_be_backed_up(home):
    made = store.create()
    assert made.files == ()
    store.check(made)


def test_no_key_or_sign_in_is_copied_or_logged(full, caplog):
    caplog.set_level(logging.DEBUG)
    made = store.create()

    everything = _text_of(made.folder)
    assert TOKEN.encode() not in everything
    assert b"keep out" not in everything
    assert TOKEN not in caplog.text
    assert made.blank_settings == ("channel.telegram.bot_token",)
    # The connection itself is still in use.
    assert full.rows("agents.db", "SELECT config_json FROM channel_bindings") != []


def test_files_named_like_keys_are_left_out_of_folders(full):
    full.write("skills/tidy/.env", "KEY=1")
    full.write("skills/tidy/server.pem", "KEY=1")
    copied = {entry["path"] for entry in store.create().files}
    assert "tidy/skill.toml" in copied
    assert not {"tidy/.env", "tidy/server.pem"} & copied


@pytest.mark.skipif(os.name == "nt", reason="making links needs a right there")
def test_links_are_not_followed(full, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "private.txt").write_text("mine")
    (full.path / "skills" / "link").symlink_to(tmp_path / "elsewhere")
    (full.path / "skills" / "one.txt").symlink_to(tmp_path / "elsewhere/private.txt")
    assert b"mine" not in _text_of(store.create().folder)


def test_a_folder_outside_the_home_is_left_out(full, tmp_path):
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "a.toml").write_text("x = 1")
    path = (tmp_path / "work").as_posix()
    full.write("config.toml", f'[skills]\nskills_dir = "{path}"\n')
    assert "skills" not in store.create().covered


def test_a_database_named_in_the_settings_is_found(full, tmp_path):
    path = tmp_path / "other.db"
    (full.path / "quick_lists.db").rename(path)
    full.write("config.toml", f'[tools.quick_lists]\ndb_path = "{path.as_posix()}"\n')
    made = store.create()
    assert (made.folder / "lists" / "quick_lists.db").stat().st_size > 0


def test_a_copy_made_during_writes_is_complete(full):
    """What is only in the write-ahead log counts, and no write is torn."""
    path = full.path / "quick_lists.db"
    writer = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    writer.execute("PRAGMA wal_autocheckpoint = 0")
    writer.execute("CREATE TABLE pairs (a INTEGER, b INTEGER)")
    writer.execute("INSERT INTO pairs VALUES (0, 0)")
    stop = threading.Event()

    def write() -> None:
        n = 0
        while not stop.is_set():
            n += 1
            writer.execute("BEGIN")
            writer.execute("INSERT INTO pairs VALUES (?, 0)", (n,))
            writer.execute("UPDATE pairs SET b = a WHERE a = ?", (n,))
            writer.execute("COMMIT")

    thread = threading.Thread(target=write)
    thread.start()
    try:
        for _ in range(5):
            made = store.create()
            copy = made.folder / "lists" / "quick_lists.db"
            assert not copy.with_name("quick_lists.db-wal").exists()
            conn = sqlite3.connect(copy)
            assert (
                conn.execute("SELECT COUNT(*) FROM pairs WHERE a != b").fetchone()[0]
                == 0
            )
            assert conn.execute("SELECT COUNT(*) FROM pairs").fetchone()[0] >= 1
            conn.close()
    finally:
        stop.set()
        thread.join()
        writer.close()


@pytest.mark.skipif(
    not hasattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE"),
    reason="needs Python 3.12 to keep the log on close",
)
def test_the_memory_store_keeps_saving_after_a_copy(tmp_path):
    """The store has its own SQLite; a copy must not take its log away."""
    sqlite_memory = pytest.importorskip("openjarvis.tools.storage.sqlite")
    try:
        memory = sqlite_memory.SQLiteMemory(tmp_path / "memory.db")
    except ImportError:
        pytest.skip("the Rust extension is not built")
    memory.store("saved before the backup")
    store._copy_database(tmp_path / "memory.db", tmp_path / "copy.db")
    memory.store("saved after the backup")

    with sqlite3.connect(tmp_path / "copy.db") as copy:
        assert copy.execute("SELECT COUNT(*) FROM documents").fetchone() == (1,)
    # What a restart, or any other program, finds in the file.
    uri = (tmp_path / "memory.db").as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as other:
        assert other.execute("SELECT COUNT(*) FROM documents").fetchone() == (2,)


def test_chats_can_be_saved_while_a_backup_is_made(full):
    chats = ChatStore(full.path / "chats.db")
    chats.delete("dinner")
    stop = threading.Event()
    written: list[int] = []

    def write() -> None:
        # Each save has two messages, so a copy never holds an odd number.
        while not stop.is_set():
            n = len(written)
            pair = [
                {"id": f"{n}-{half}", "role": "user", "content": "x"} for half in "ab"
            ]
            chats.save("long", model="m", created_at=1, updated_at=n, messages=pair)
            written.append(n)

    with ThreadPoolExecutor(1) as pool:
        writing = pool.submit(write)
        try:
            for _ in range(5):
                copy = store.create().folder / "chats" / "chats.db"
                assert b"What can I cook?" not in copy.read_bytes()
                conn = sqlite3.connect(copy)
                (count,) = conn.execute("SELECT COUNT(*) FROM messages").fetchone()
                conn.close()
                assert count % 2 == 0
        finally:
            stop.set()
        writing.result()
    chats.close()
    assert written


def test_gives_up_on_a_database_that_stays_locked(full, monkeypatch):
    monkeypatch.setattr(store, "_DATABASE_WAIT", 0.2)
    path = full.path / "scheduler.db"  # not in WAL mode, so a writer blocks readers
    writer = sqlite3.connect(path, isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    started = time.monotonic()
    try:
        with pytest.raises((BackupError, sqlite3.OperationalError)) as caught:
            store.create()
    finally:
        writer.close()
    assert "in use" in store.explain(caught.value)
    assert time.monotonic() - started < 15
    assert store.list_backups() == []


def test_a_damaged_database_stops_the_backup(full):
    (full.path / "reminders.db").write_bytes(b"not a database" * 100)
    with pytest.raises(BackupError, match="reminders.db is damaged"):
        store.create()
    assert store.list_backups() == []
    assert not list(store.saved_folder().iterdir())


def test_a_full_disk_leaves_nothing_behind(full, monkeypatch):
    real = store._read_steadily

    def out_of_space(path):
        if path.name == "USER.md":
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return real(path)

    monkeypatch.setattr(store, "_read_steadily", out_of_space)
    with pytest.raises(OSError) as caught:
        store.create()
    assert store.explain(caught.value) == "The disk is full."
    assert not list(store.saved_folder().iterdir())


def test_checks_for_space_before_copying(full, monkeypatch):
    monkeypatch.setattr(
        store.shutil, "disk_usage", lambda _path: SimpleNamespace(free=10)
    )
    with pytest.raises(BackupError, match="not enough free space"):
        store.create()


def test_what_an_interrupted_backup_left_is_cleared(full):
    partial = store.saved_folder() / ".partial-2026-12-01-000000-1"
    partial.mkdir(parents=True)
    (partial / "x").write_text("half")
    assert store.list_backups() == []
    store.create()
    assert not partial.exists()


def test_only_one_at_a_time(full):
    with Working(store.locks_folder()):
        with pytest.raises(BackupBusy):
            store.create()
    store.create()


def test_check_finds_a_changed_or_missing_file(full):
    made = store.create()
    copy = made.folder / "memories" / "USER.md"
    copy.write_text("- Likes coffee\n")
    with pytest.raises(BackupError, match="USER.md"):
        store.check(made)
    copy.unlink()
    with pytest.raises(BackupError, match="USER.md"):
        store.check(made)
    store.check(made, ["reminders.db"])


@pytest.mark.parametrize(
    "change",
    [
        lambda m: m.update(made_by="someone"),
        lambda m: m.update(format=99),
        lambda m: m.pop("files"),
        lambda m: m["files"][0].update(stored="../../../config.toml"),
        lambda m: m["files"][0].update(stored="/etc/passwd"),
        lambda m: m.update(covered=["x"]),
    ],
)
def test_a_manifest_that_is_not_ours_is_refused(full, change):
    made = store.create()
    path = made.folder / "manifest.json"
    manifest = json.loads(path.read_text())
    change(manifest)
    path.write_text(json.dumps(manifest))
    with pytest.raises(BackupError):
        store.get(made.id)
    assert store.list_backups() == []


@pytest.mark.parametrize("name", ["", "..", "../saved", "2026-12-22-before-clearing"])
def test_other_names_are_not_backups(full, name):
    store.create()
    with pytest.raises(BackupNotFound):
        store.remove(name)


def _aged(kind: str, days: int, monkeypatch) -> store.Backup:
    real = time.time()
    with monkeypatch.context() as patch:
        patch.setattr(store.time, "time", lambda: real - days * 86400)
        return store.create(kind)


def test_old_daily_backups_go_and_nothing_else_does(home, monkeypatch):
    by_hand = home.path / "backups" / "2026-01-01-before-clearing-lists"
    by_hand.mkdir(parents=True)
    (by_hand / "lists.db").write_text("made by hand")
    stranger = store.saved_folder() / "2025-01-01-000000-daily"
    stranger.mkdir(parents=True)
    (stranger / "keep.txt").write_text("not ours")
    manual = _aged(store.MANUAL, 90, monkeypatch)
    daily = [_aged(store.DAILY, days, monkeypatch) for days in range(6, 0, -1)]

    store.remove_old(3, keep=[daily[0].id])

    left = {backup.id for backup in store.list_backups()}
    assert left == {manual.id, daily[0].id, *(b.id for b in daily[-3:])}
    assert (by_hand / "lists.db").exists()
    assert (stranger / "keep.txt").exists()


@pytest.mark.skipif(os.name == "nt", reason="making links needs a right there")
def test_a_link_in_the_folder_is_never_followed_to_delete(home, tmp_path):
    made = store.create(store.DAILY)
    outside = tmp_path / "outside"
    made.folder.rename(outside)
    made.folder.symlink_to(outside)
    with pytest.raises(BackupNotFound):
        store.remove(made.id)
    assert (outside / "manifest.json").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such modes")
def test_only_the_owner_can_read_a_backup(full):
    made = store.create()
    for path in [made.folder, *made.folder.rglob("*")]:
        assert path.stat().st_mode & 0o077 == 0, path


class TestDaily:
    def test_makes_one_a_day(self, home):
        daily = service.DailyBackup()
        assert daily.run_once() and daily.run_once()
        assert len(store.list_backups()) == 1
        store.create()  # one made by hand does not replace the next daily one
        later = service.DailyBackup(clock=lambda: time.time() + 86400)
        assert service.is_due(time.time() + 86400)
        assert later.run_once()
        assert len(store.list_backups()) == 3

    def test_can_be_turned_off(self, home):
        home.write("config.toml", "[backup]\nautomatic = false\n")
        assert service.DailyBackup().run_once()
        assert store.list_backups() == []

    @pytest.mark.parametrize("value", ["0", "-1", "true", '"7"'])
    def test_an_odd_number_to_keep_is_ignored(self, home, value):
        home.write("config.toml", f"[backup]\nkeep = {value}\n")
        assert service.keep_daily() == store.KEEP_DAILY

    def test_a_failure_is_kept_until_the_next_success(self, full):
        good = (full.path / "reminders.db").read_bytes()
        (full.path / "reminders.db").write_bytes(b"broken" * 1000)
        daily = service.DailyBackup()
        assert not daily.run_once()
        assert "reminders.db is damaged" in service.last_problem()["message"]
        (full.path / "reminders.db").write_bytes(good)
        assert daily.run_once()
        assert service.last_problem() is None

    def test_a_failure_removes_no_old_backup(self, full, monkeypatch):
        full.write("config.toml", "[backup]\nkeep = 1\n")
        old = _aged(store.DAILY, 2, monkeypatch)
        (full.path / "reminders.db").write_bytes(b"broken" * 1000)
        assert not service.DailyBackup().run_once()
        assert store.list_backups() == [old]

    def test_the_thread_makes_it_and_stops(self, home):
        daily = service.DailyBackup(first_wait=0)
        daily.start()
        for _ in range(100):
            if store.list_backups():
                break
            time.sleep(0.05)
        daily.stop()
        daily._thread.join(5)
        assert not daily._thread.is_alive()
        assert len(store.list_backups()) == 1
