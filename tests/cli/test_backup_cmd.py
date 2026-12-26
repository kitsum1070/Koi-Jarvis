"""``jarvis backup``."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from openjarvis.backup import store
from openjarvis.backup.locks import server_slot
from openjarvis.cli import cli


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(store, "_SPARE_SPACE", 0)
    (tmp_path / "USER.md").write_text("- Likes tea\n")
    return tmp_path


def _run(*args: str, answer: str | None = None):
    return CliRunner().invoke(cli, ["backup", *args], input=answer)


def test_make_list_check_and_delete(home):
    assert "no backups yet" in _run("list").output
    assert _run("now").exit_code == 0
    (made,) = store.list_backups()
    assert made.id in _run("list").output
    assert "whole" in _run("check", made.id).output
    assert _run("delete", made.id, answer="n\n").exit_code == 1
    assert store.list_backups() == [made]
    assert _run("delete", made.id, answer="y\n").exit_code == 0
    assert store.list_backups() == []


def test_restore_asks_first(home):
    _run("now")
    (made,) = store.list_backups()
    (home / "USER.md").write_text("- Likes coffee\n")

    refused = _run("restore", made.id, answer="n\n")
    assert refused.exit_code == 1
    assert "Memories" in refused.output
    assert (home / "USER.md").read_text() == "- Likes coffee\n"

    done = _run("restore", made.id, "--only", "memories", answer="y\n")
    assert done.exit_code == 0, done.output
    assert (home / "USER.md").read_text() == "- Likes tea\n"
    safety = store.list_backups()[0]
    assert f"jarvis backup restore {safety.id}" in done.output


def test_restore_is_refused_while_jarvis_runs(home):
    _run("now")
    (made,) = store.list_backups()
    slot = server_slot(store.locks_folder())
    try:
        refused = _run("restore", made.id, "--yes")
    finally:
        slot.release()
    assert refused.exit_code == 1
    assert "Jarvis is running. Stop it first." in refused.output


@pytest.mark.parametrize("command", ["check", "restore", "delete"])
def test_an_unknown_backup_is_an_error_without_a_traceback(home, command):
    result = _run(command, "nothing")
    assert result.exit_code == 1
    assert result.output == "Error: There is no backup with this name.\n"


def test_any_command_first_undoes_a_restore_that_was_cut_short(home):
    notes = home / "USER.md"
    notes.rename(home / "USER.md.restore-old")
    notes.write_text("half restored")
    journal = home / "backups" / "restore-journal.json"
    journal.parent.mkdir()
    change = {
        "target": str(notes),
        "replaces": True,
        "existed": [""],
        "keep_as": "",
    }
    journal.write_text(
        json.dumps({"state": "swapping", "changes": [change], "outcome": None})
    )
    assert CliRunner().invoke(cli, ["memory", "list"]).exit_code == 0
    assert notes.read_text() == "- Likes tea\n"
    assert not journal.exists()
