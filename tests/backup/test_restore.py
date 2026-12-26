"""Putting a backup back: all of it, or none of it."""

from __future__ import annotations

import errno
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time

import pytest
import tomllib

from openjarvis.agents.manager import AgentManager
from openjarvis.backup import restore, store
from openjarvis.backup.contents import NEW_SUFFIX, OLD_SUFFIX
from openjarvis.backup.errors import BackupBusy, BackupError, UnfinishedRestore
from openjarvis.backup.locks import ServersStopped, server_slot
from openjarvis.core.config import load_config
from openjarvis.reminders.store import ReminderStore
from openjarvis.scheduler.store import SchedulerStore
from tests.backup.conftest import CONFIG, TOKEN


@pytest.fixture(autouse=True)
def _no_running_server(monkeypatch):
    monkeypatch.setattr(restore, "_slot", None)
    yield
    if restore._slot is not None:
        restore._slot.release()


def _change_everything(home) -> None:
    """All but the chats, which a restore does not put back as they were."""
    home.write("config.toml", CONFIG.replace("8000", "9000"))
    home.write("USER.md", "- Likes coffee\n")
    home.write("memory_facts.jsonl.forgotten", "abc\n")
    home.write("skills/tidy/skill.toml", 'name = "messy"\n')
    home.write("skills/new.toml", 'name = "new"\n')
    home.remind("Pay rent")
    home.add("Buy bread")


def _nothing_left_over(home) -> bool:
    return not [
        p
        for p in home.path.rglob("*")
        if p.name.endswith((NEW_SUFFIX, OLD_SUFFIX))
        or p.name in ("restore-journal.json", "restore-request.json")
    ]


def test_puts_everything_back(full):
    before = full.state()
    made = store.create()
    _change_everything(full)

    done = restore.restore_now(made.id)

    assert full.state() == before
    assert _nothing_left_over(full)
    assert done.parts == made.parts
    assert restore.last_result()["ok"] is True
    assert restore.last_result()["safety_id"] == done.safety_id


def test_chats_are_added_to_and_none_is_taken_out(full):
    full.chat("trip", "Where to?")
    made = store.create()
    full.delete_chat("trip")
    full.chat("dinner", "And tomorrow?", at=2000)
    full.chat("new", "Hello")

    done = restore.restore_now(made.id)

    assert full.chats() == ["dinner", "new", "trip"]
    assert len(full.rows("chats.db", "SELECT id FROM messages")) == 4

    restore.restore_now(done.safety_id, ["chats"])
    assert full.chats() == ["dinner", "new"]


def test_a_backup_without_chats_leaves_them_alone(full):
    whole = store.create()
    manifest = whole.folder / "manifest.json"
    data = json.loads(manifest.read_text())
    del data["covered"]["chats.db"]
    data["files"] = [e for e in data["files"] if e["key"] != "chats.db"]
    manifest.write_text(json.dumps(data))
    older = store.get(whole.id)
    assert "chats" not in older.parts
    full.chat("new", "Hello")

    restore.restore_now(older.id)

    assert full.chats() == ["dinner", "new"]


def test_a_backup_from_before_the_first_chat_removes_none(home):
    made = store.create()
    assert "chats" in made.parts
    home.chat("new", "Hello")

    restore.restore_now(made.id)

    assert home.chats() == ["new"]


def test_damaged_chats_are_replaced_and_kept_aside(full):
    made = store.create()
    (full.path / "chats.db").write_bytes(b"not a database" * 100)

    done = restore.restore_now(made.id, ["chats"])

    assert full.chats() == ["dinner"]
    assert full.rows("chats.db", "SELECT value FROM about WHERE key = 'restored'")
    assert len(done.kept_files) == 1
    assert (full.path / done.kept_files[0]).read_bytes().startswith(b"not a data")


def test_a_restore_can_be_undone(full):
    made = store.create()
    _change_everything(full)
    changed = full.state()

    done = restore.restore_now(made.id)
    restore.restore_now(done.safety_id)

    assert full.state() == changed


def test_only_the_chosen_parts_change(full):
    made = store.create()
    _change_everything(full)

    done = restore.restore_now(made.id, ["lists"])

    assert done.parts == ["lists"]
    assert full.entries() == ["Buy milk"]
    assert full.reminders() == ["Call mum", "Pay rent"]
    assert full.read("USER.md") == "- Likes coffee\n"
    assert "9000" in full.read("config.toml")


@pytest.mark.parametrize("parts", [[], ["everything"]])
def test_refuses_parts_that_make_no_sense(full, parts):
    made = store.create()
    with pytest.raises(BackupError):
        restore.restore_now(made.id, parts)


def test_sign_ins_and_private_files_stay_as_they_are(full):
    made = store.create()
    full.write("credentials.toml", "new = 1\n")
    full.write("skills/tidy/.env", "KEY=1\n")
    restore.restore_now(made.id)
    assert full.read("credentials.toml") == "new = 1\n"
    assert full.read("skills/tidy/.env") == "KEY=1\n"


def test_keeps_the_present_key_and_connections(full):
    made = store.create()
    newer = TOKEN.replace("Example", "Renewed")
    full.write("config.toml", CONFIG.replace(TOKEN, newer).replace("8000", "9000"))
    manager = AgentManager(str(full.path / "agents.db"))
    later = manager.create_agent("Later")
    manager.bind_channel(later["id"], "slack", config={"bot_token": "xoxb-later"})
    manager.close()

    done = restore.restore_now(made.id)

    config = tomllib.loads(full.read("config.toml"))
    assert config["channel"]["telegram"]["bot_token"] == newer
    assert config["server"]["port"] == 8000
    assert done.keys_missing == []
    assert full.rows("agents.db", "SELECT name FROM managed_agents") == ["Scout"]
    kinds = "SELECT channel_type FROM channel_bindings ORDER BY channel_type"
    assert full.rows("agents.db", kinds) == ["slack", "telegram"]

    # Undoing it brings the later agent back with its connection.
    restore.restore_now(done.safety_id)
    names = "SELECT name FROM managed_agents ORDER BY name"
    assert full.rows("agents.db", names) == ["Later", "Scout"]
    assert full.rows("agents.db", kinds) == ["slack", "telegram"]


def test_names_the_keys_to_enter_again(full):
    made = store.create()
    (full.path / "config.toml").unlink()
    done = restore.restore_now(made.id)
    assert done.keys_missing == ["channel.telegram.bot_token"]
    assert tomllib.loads(full.read("config.toml"))["server"]["port"] == 8000


def test_a_scheduled_task_does_not_run_twice(full):
    made = store.create()
    tasks = SchedulerStore(full.path / "scheduler.db")
    task = tasks.get_task("t1")
    task.update(
        last_run="2026-12-22T09:00:00+00:00",
        next_run="2026-12-23T09:00:00+00:00",
        prompt="Say goodbye",
    )
    tasks.save_task(task)
    tasks.close()

    restore.restore_now(made.id)

    columns = "prompt || ' ' || last_run || ' ' || next_run"
    assert full.rows("scheduler.db", f"SELECT {columns} FROM scheduled_tasks") == [
        "Say hello 2026-12-22T09:00:00+00:00 2026-12-23T09:00:00+00:00"
    ]


def test_what_an_agent_spent_stays_spent(full):
    made = store.create()
    manager = AgentManager(str(full.path / "agents.db"))
    (agent,) = manager.list_agents()
    spent = {"total_cost_increment": 1.5, "total_tokens_increment": 900}
    manager.update_agent(agent["id"], total_runs_increment=2, name="Changed", **spent)
    ran = manager.get_agent(agent["id"])["last_run_at"]
    manager.close()

    restore.restore_now(made.id)

    manager = AgentManager(str(full.path / "agents.db"))
    after = manager.get_agent(agent["id"])
    manager.close()
    assert after["name"] == "Scout"
    assert (after["total_cost"], after["total_tokens"]) == (1.5, 900)
    assert (after["total_runs"], after["last_run_at"]) == (2, ran)


def test_numbers_given_since_the_backup_are_not_given_again(full):
    made = store.create()
    full.remind("Water plants")
    full.add("Buy bread")
    restore.restore_now(made.id)
    full.remind("Ring the landlord")
    full.add("Buy jam")
    ids = "SELECT id FROM {} ORDER BY id"
    assert full.rows("reminders.db", ids.format("reminders")) == [1, 3]
    assert full.rows("quick_lists.db", ids.format("entries")) == [1, 3]


def test_a_reminder_shown_since_the_backup_is_not_shown_again(full):
    reminders = ReminderStore(full.path / "reminders.db")
    now = time.time()
    shown = reminders.add("Bins", now - 60)
    reminders.close()
    made = store.create()
    reminders = ReminderStore(full.path / "reminders.db")
    assert reminders.start_delivery(shown.id, now)
    assert reminders.finish_delivery(shown.id)
    reminders.close()

    restore.restore_now(made.id)

    reminders = ReminderStore(full.path / "reminders.db")
    assert reminders.due(now) == []
    assert reminders.get(shown.id).status == "done"
    assert [r.text for r in reminders.pending()] == ["Call mum"]
    reminders.close()


def test_follows_the_paths_of_the_restored_settings(full, tmp_path):
    """Settings that are put back can name another place for a database."""
    moved = tmp_path / "moved.db"
    old_config = f'[tools.quick_lists]\ndb_path = "{moved.as_posix()}"\n'
    (full.path / "quick_lists.db").rename(moved)
    full.write("config.toml", old_config)
    made = store.create()
    full.write("config.toml", "")
    full.add("In the new place")

    restore.restore_now(made.id)

    conn = sqlite3.connect(moved)
    assert conn.execute("SELECT title FROM entries").fetchall() == [("Buy milk",)]
    conn.close()


def test_a_damaged_file_is_replaced_and_kept_aside(full):
    made = store.create()
    broken = b"not a database, but maybe of use" * 50
    (full.path / "quick_lists.db").write_bytes(broken)
    full.write("config.toml", f'[channel.telegram\nbot_token = "{TOKEN}"\n')

    done = restore.restore_now(made.id)

    assert full.entries() == ["Buy milk"]
    lists, config = sorted(done.kept_files, reverse=True)
    assert (full.path / lists).read_bytes() == broken
    assert TOKEN in full.read(config)
    safety = store.get(done.safety_id)
    assert set(safety.damaged) == {"quick_lists.db", "config.toml"}
    everything = [p.read_bytes() for p in safety.folder.rglob("*") if p.is_file()]
    assert not any(TOKEN.encode() in data for data in everything)


def test_a_damaged_backup_changes_nothing(full):
    made = store.create()
    _change_everything(full)
    before = full.state()
    (made.folder / "memories" / "USER.md").write_text("changed")
    with pytest.raises(BackupError, match="damaged"):
        restore.restore_now(made.id)
    assert full.state() == before
    assert store.list_backups() == [made]
    assert restore.last_result()["ok"] is False
    # The rest of it can still be used.
    restore.restore_now(made.id, ["lists"])


# -- stopping half way --------------------------------------------------------


def _steps(monkeypatch, fail_at: int, error: Exception) -> list[str]:
    """Fail the *fail_at*-th rename of a restore, and count them."""
    seen: list[str] = []
    real = os.replace

    def rename(source, target):
        if str(target).endswith(OLD_SUFFIX) or str(source).endswith(NEW_SUFFIX):
            seen.append(str(target))
            if len(seen) == fail_at:
                raise error
        real(source, target)

    monkeypatch.setattr(store.os, "replace", rename)
    return seen


def test_an_error_at_any_rename_is_undone(full, monkeypatch):
    original = full.state()
    made = store.create()
    _change_everything(full)
    before = full.state()
    step = 0
    while True:
        step += 1
        with monkeypatch.context() as patch:
            seen = _steps(patch, step, OSError(errno.EIO, "broken disk"))
            try:
                restore.restore_now(made.id)
            except OSError as exc:
                assert "broken disk" in str(exc)
            else:
                assert len(seen) == step - 1  # past the last rename
                break
        assert full.state() == before, f"step {step}"
        assert _nothing_left_over(full)
    assert step > 15
    assert full.state() == original


# A server that is started to restore, takes two seconds over it and runs on.
_SLOW_START = textwrap.dedent(
    """
    import time
    from openjarvis.backup import restore

    prepare = restore._prepare

    def slowly(*args):
        print("restoring", flush=True)
        time.sleep(2)
        prepare(*args)

    restore._prepare = slowly
    restore.prepare_start()
    time.sleep(60)
    """
)

_CRASH = textwrap.dedent(
    """
    import os, sys
    from openjarvis.backup import restore, store
    store._SPARE_SPACE = 0
    seen, real = 0, os.replace
    def rename(source, target):
        global seen
        if "backups" not in str(source):
            seen += 1
            if seen == int(sys.argv[2]):
                os._exit(9)
        real(source, target)
    os.replace = rename
    restore.restore_now(sys.argv[1])
    """
)


def test_a_process_that_dies_half_way_is_undone_at_the_next_start(full):
    made = store.create()
    _change_everything(full)
    before = full.state()
    for step in (1, 2, 5, 9, 14):
        ended = subprocess.run([sys.executable, "-c", _CRASH, made.id, str(step)])
        assert ended.returncode == 9
        assert restore.unfinished()
        assert restore.prepare_start() is None
        restore._slot.release()
        restore._slot = None
        assert full.state() == before, f"step {step}"
        assert _nothing_left_over(full)
        assert "nothing was changed" in restore.last_result()["message"]


def test_a_full_disk_while_copying_changes_nothing(full, monkeypatch):
    made = store.create()
    _change_everything(full)
    before = full.state()
    real = restore.shutil.copyfile

    def out_of_space(source, target):
        if target.name.startswith("quick_lists.db"):
            target.write_bytes(b"half")
            raise OSError(errno.ENOSPC, "No space left on device")
        real(source, target)

    monkeypatch.setattr(restore.shutil, "copyfile", out_of_space)
    with pytest.raises(OSError):
        restore.restore_now(made.id)
    assert full.state() == before
    assert _nothing_left_over(full)
    assert restore.last_result()["message"] == "The disk is full."


def test_without_a_safety_copy_there_is_no_restore(full, monkeypatch):
    made = store.create()
    _change_everything(full)
    before = full.state()

    def fail(_kind):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(store, "make", fail)
    with pytest.raises(OSError):
        restore.restore_now(made.id)
    assert full.state() == before


def test_jarvis_does_not_start_on_a_mix(full, monkeypatch):
    """Undoing fails too: nothing may open the data until it has worked."""
    made = store.create()
    _change_everything(full)
    before = full.state()
    subprocess.run([sys.executable, "-c", _CRASH, made.id, "9"])

    def stuck(source, target):
        raise PermissionError(errno.EACCES, "in use", str(source))

    with monkeypatch.context() as patch:
        patch.setattr(store, "move", stuck)
        with pytest.raises(UnfinishedRestore, match="start Jarvis again"):
            restore.prepare_start()
        with pytest.raises(UnfinishedRestore):
            restore.ensure_whole()
    restore.ensure_whole()
    assert full.state() == before


def test_files_that_cannot_be_deleted_do_not_stop_jarvis(full, monkeypatch):
    before = full.state()
    made = store.create()
    _change_everything(full)
    with monkeypatch.context() as patch:

        def stuck(_entry):
            raise PermissionError(errno.EACCES, "in use")

        patch.setattr(restore, "_finish", stuck)
        restore.restore_now(made.id)
        assert not restore.unfinished()
        restore.ensure_whole()
    assert restore.last_result()["ok"] is True
    restore.prepare_start()
    assert full.state() == before
    assert _nothing_left_over(full)


# -- asking in the dashboard ----------------------------------------------------


def test_a_restore_waits_for_the_next_start(full):
    before = full.state()
    made = store.create()
    _change_everything(full)
    restore.request(made.id)
    assert restore.requested()["backup_id"] == made.id
    assert full.state() != before

    done = restore.prepare_start()

    assert done is not None and full.state() == before
    assert restore.requested() is None
    assert restore._slot is not None


def test_the_restored_settings_apply_to_that_start(home):
    home.write("config.toml", "[server]\nport = 8101\n")
    made = store.create()
    home.write("config.toml", "[server]\nport = 8102\n")
    load_config.cache_clear()
    assert load_config().server.port == 8102
    restore.request(made.id)
    restore.prepare_start()
    assert load_config().server.port == 8101
    load_config.cache_clear()


def test_a_cancelled_restore_does_not_happen(full):
    made = store.create()
    _change_everything(full)
    before = full.state()
    restore.request(made.id)
    restore.cancel_request()
    assert restore.prepare_start() is None
    assert full.state() == before


def test_a_failed_restore_is_not_tried_at_every_start(full):
    made = store.create()
    restore.request(made.id)
    store.remove(made.id)
    assert restore.prepare_start() is None
    assert restore.requested() is None
    assert restore.last_result()["ok"] is False


def test_a_damaged_backup_cannot_be_asked_for(full):
    made = store.create()
    (made.folder / "memories" / "USER.md").unlink()
    with pytest.raises(BackupError):
        restore.request(made.id)
    assert restore.requested() is None


def test_nothing_is_restored_under_a_running_server(full):
    made = store.create()
    before = full.state()
    slot = server_slot(store.locks_folder())
    try:
        with pytest.raises(BackupBusy, match="Stop it first"):
            restore.restore_now(made.id)
        restore.request(made.id)
        assert restore.prepare_start() is None  # a second server
        assert restore.requested() is not None
        store.create()  # but a backup can be made
    finally:
        slot.release()
    assert full.state() == before


def test_a_server_does_not_start_during_a_restore(home, monkeypatch):
    monkeypatch.setattr(restore, "_PATIENCE", 0.3)
    with ServersStopped(store.locks_folder()):
        with pytest.raises(UnfinishedRestore, match="being restored"):
            restore.prepare_start()


def test_a_command_gives_up_on_a_restore_that_does_not_end(home, monkeypatch):
    monkeypatch.setattr(restore, "_PATIENCE", 0.3)
    restore._journal().parent.mkdir()
    restore._journal().write_text('{"state": "swapping", "changes": []}')
    with ServersStopped(store.locks_folder()):
        with pytest.raises(BackupBusy, match="is being restored"):
            restore.ensure_whole()
    restore.ensure_whole()
    assert not restore.unfinished()


def test_a_program_that_reads_the_journal_does_not_stop_a_restore(home):
    restore._journal().parent.mkdir()
    restore._write_journal("preparing", [])
    reader = restore._journal().open()
    closing = threading.Timer(0.4, reader.close)
    closing.start()
    try:
        restore._write_journal("swapping", [])
    finally:
        closing.join()
    assert restore.read_json(restore._journal())["state"] == "swapping"
    assert [p.name for p in restore._journal().parent.iterdir()] == [
        "restore-journal.json"
    ]


def test_what_starts_during_a_restore_waits_for_it(full):
    made = store.create()
    before = full.state()
    _change_everything(full)
    restore.request(made.id)
    slow = subprocess.Popen(
        [sys.executable, "-c", _SLOW_START], stdout=subprocess.PIPE, text=True
    )
    others = []
    try:
        assert slow.stdout.readline() == "restoring\n"
        for call in ("ensure_whole", "prepare_start"):
            code = f"from openjarvis.backup import restore; restore.{call}()"
            others.append(subprocess.Popen([sys.executable, "-c", code]))
        assert [other.wait(30) for other in others] == [0, 0]
    finally:
        for process in (slow, *others):
            process.kill()
            process.wait()
        slow.stdout.close()
    assert full.state() == before


def test_a_lock_ends_with_its_process(home):
    code = (
        "import sys, time\n"
        "from openjarvis.backup import store\n"
        "from openjarvis.backup.locks import server_slot\n"
        "slot = server_slot(store.locks_folder())\n"
        "print('ready', flush=True)\n"
        "time.sleep(60)\n"
    )
    server = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    try:
        assert server.stdout.readline().strip() == b"ready"
        with pytest.raises(BackupBusy):
            restore.check_servers_stopped()
    finally:
        server.kill()
        server.wait()
        server.stdout.close()
    for _ in range(50):
        try:
            restore.check_servers_stopped()
            break
        except BackupBusy:
            time.sleep(0.1)
    restore.check_servers_stopped()
