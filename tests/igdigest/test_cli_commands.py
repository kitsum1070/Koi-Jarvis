"""``jarvis igdigest`` commands with the pipeline, collector and importer faked."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from openjarvis.igdigest import collector, importer, judge, pipeline

from .conftest import make_item


@pytest.fixture()
def group(settings, monkeypatch):
    from openjarvis.cli import igdigest_cmd

    monkeypatch.setattr(igdigest_cmd, "_settings", lambda: settings)
    return igdigest_cmd.igdigest


def invoke(group, args, **kw):
    return CliRunner().invoke(group, args, **kw)


def test_settings_helper_loads_real_loader(monkeypatch, settings):
    from openjarvis.cli import igdigest_cmd
    from openjarvis.igdigest import settings as settings_mod

    monkeypatch.setattr(settings_mod, "load_settings", lambda: settings)
    assert igdigest_cmd._settings() is settings


@pytest.mark.parametrize(
    ("args", "step", "expect_scheduled"),
    [
        (["collect"], "collect", None),
        (["judge"], "judge", None),
        (["daily"], "daily", False),
        (["daily", "--scheduled"], "daily", True),
    ],
)
def test_run_commands_exit_with_pipeline_code(
    group, settings, monkeypatch, args, step, expect_scheduled
):
    calls = []

    def fake_run(name, s, **kw):
        calls.append((name, s, kw))
        return 4

    monkeypatch.setattr(pipeline, "run", fake_run)
    res = invoke(group, args)
    assert res.exit_code == 4
    name, s, kw = calls[0]
    assert name == step and s is settings
    assert kw.get("scheduled_check") == expect_scheduled


def test_run_command_success_exit_zero(group, monkeypatch):
    monkeypatch.setattr(pipeline, "run", lambda *a, **k: 0)
    assert invoke(group, ["collect"]).exit_code == 0


# --------------------------------------------------------------------- login


def test_login_ok_sets_status(group, settings, monkeypatch):
    monkeypatch.setattr(collector, "login", lambda s, show, log: None)
    res = invoke(group, ["login"])
    assert res.exit_code == 0
    status = json.loads(settings.status_path.read_text(encoding="utf-8"))
    assert status["login"] == "ok" and status["message"] == ""


def test_login_passes_show_flag(group, monkeypatch):
    seen = []
    monkeypatch.setattr(collector, "login", lambda s, show, log: seen.append(show))
    invoke(group, ["login", "--show"])
    assert seen == [True]


def test_login_stop_exits_three_and_records_message(group, settings, monkeypatch):
    def stop(s, show, log):
        raise collector.Stop("security check at /challenge/")

    monkeypatch.setattr(collector, "login", stop)
    res = invoke(group, ["login"])
    assert res.exit_code == 3
    assert "STOP security check" in res.output
    status = json.loads(settings.status_path.read_text(encoding="utf-8"))
    assert status["login"] == "needs you"
    assert status["message"] == "security check at /challenge/"


def test_login_setup_stores_password_and_hints_config(group, settings, monkeypatch):
    stored = []
    monkeypatch.setattr(collector, "login", lambda s, show, log: None)
    monkeypatch.setattr(
        collector, "store_password", lambda s, user, pwd: stored.append((user, pwd))
    )
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "hunter2")
    res = invoke(group, ["login", "--setup"], input="@sample_user\n")
    assert res.exit_code == 0
    assert stored == [("sample_user", "hunter2")]
    assert 'username = "sample_user"' in res.output
    assert settings.username == "sample_user"


def test_login_setup_keeps_existing_user_without_new_password(
    group, settings, monkeypatch
):
    settings.username = "same_user"
    stored = []
    monkeypatch.setattr(collector, "login", lambda s, show, log: None)
    monkeypatch.setattr(collector, "store_password", lambda *a: stored.append(a))
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "")
    res = invoke(group, ["login", "--setup"], input="\n")
    assert res.exit_code == 0
    assert stored == []
    assert "config.toml" not in res.output


def test_login_setup_requires_username(group, monkeypatch):
    monkeypatch.setattr(collector, "login", lambda *a: pytest.fail("no sign-in"))
    res = invoke(group, ["login", "--setup"], input="  \n")
    assert res.exit_code != 0
    assert "No username given" in res.output


# ----------------------------------------------------------------- translate


def _patch_translate(monkeypatch, results):
    calls = []
    it = iter(results)

    def fake(s, store, judge_impl, log, *, limit):
        calls.append(limit)
        return next(it, 0)

    monkeypatch.setattr(judge, "make_judge", lambda s: object())
    monkeypatch.setattr(pipeline, "translate", fake)
    return calls


def test_translate_loops_until_nothing_saved(group, store, monkeypatch):
    store.add_items([make_item("NeedsZh01")])
    calls = _patch_translate(monkeypatch, [40, 10, 0])
    res = invoke(group, ["translate", "--limit", "100"])
    assert res.exit_code == 0
    assert calls == [40, 40, 40]
    assert "1 reels still without a Chinese takeaway" in res.output


def test_translate_limit_caps_batch(group, monkeypatch):
    calls = _patch_translate(monkeypatch, [5, 5, 5])
    invoke(group, ["translate", "--limit", "7"])
    assert calls == [7, 2]


def test_translate_zero_limit_does_nothing(group, monkeypatch):
    calls = _patch_translate(monkeypatch, [5])
    res = invoke(group, ["translate", "--limit", "0"])
    assert res.exit_code == 0 and calls == []
    assert "0 reels still without" in res.output


def test_translate_busy_exits_with_busy_code(group, settings, monkeypatch):
    settings.root.mkdir(parents=True, exist_ok=True)
    (settings.root / "run.lock").write_text(str(os.getpid()))
    monkeypatch.setattr(pipeline, "_lock_alive", lambda lock: True)
    _patch_translate(monkeypatch, [])
    res = invoke(group, ["translate"])
    assert res.exit_code == pipeline.EXIT_BUSY
    assert "another IG Digest run is in progress" in res.output


# -------------------------------------------------------------------- import


def test_import_prints_summary_and_warnings(group, tmp_path, monkeypatch):
    report = SimpleNamespace(summary=lambda: "3 reels added", errors=["bad row"])
    seen = []
    monkeypatch.setattr(
        importer, "import_legacy", lambda src, s, st: seen.append(src) or report
    )
    src = tmp_path / "old"
    src.mkdir()
    res = invoke(group, ["import", "--from", str(src)])
    assert res.exit_code == 0
    assert "3 reels added" in res.output and "warning: bad row" in res.output
    assert str(seen[0]) == str(src)


def test_import_rejects_missing_folder(group, tmp_path):
    res = invoke(group, ["import", "--from", str(tmp_path / "missing")])
    assert res.exit_code == 2


# ---------------------------------------------------------------------- list


def test_list_empty_and_json(group, store):
    res = invoke(group, ["list"])
    assert res.exit_code == 0 and "No reels match." in res.output
    store.add_items([make_item("ListJson01", "Gold", title="Tea idioms")])
    res = invoke(group, ["list", "--json", "-n", "5"])
    data = json.loads(res.output)
    assert [r["id"] for r in data] == ["ListJson01"]


def test_list_search_filters(group, store):
    store.add_items(
        [
            make_item("ListRice01", title="Crispy rice"),
            make_item("ListTea001", title="Tea idioms"),
        ]
    )
    res = invoke(group, ["list", "--search", "crispy"])
    assert "ListRice01" in res.output and "ListTea001" not in res.output


def test_list_removed_shows_only_removed(group, store):
    store.add_items([make_item("ListGone01"), make_item("ListKept01")])
    store.remove("ListGone01")
    res = invoke(group, ["list", "--removed"])
    assert "ListGone01" in res.output and "ListKept01" not in res.output


# ------------------------------------------------------------ remove/restore


def test_remove_by_id_prints_restore_hint(group, store):
    store.add_items([make_item("RemoveId01", title="Pasta bake")])
    res = invoke(group, ["remove", "RemoveId01"])
    assert res.exit_code == 0
    assert "Removed RemoveId01: Pasta bake" in res.output
    assert "jarvis igdigest restore RemoveId01" in res.output


def test_remove_ambiguous_lists_candidates(group, store):
    store.add_items(
        [
            make_item("AmbigOne01", title="Chicken curry"),
            make_item("AmbigTwo02", title="Chicken soup"),
        ]
    )
    res = invoke(group, ["remove", "chicken"])
    assert res.exit_code == 1
    assert "Several reels match" in res.output
    assert "AmbigOne01" in res.output and "AmbigTwo02" in res.output
    assert "Removed" not in res.output


def test_remove_no_match_is_an_error(group, store):
    res = invoke(group, ["remove", "unicorn"])
    assert res.exit_code == 1
    assert "No reel matches that." in res.output


def test_restore_by_id(group, store):
    store.add_items([make_item("RestoreId1", title="Pasta bake")])
    store.remove("RestoreId1")
    res = invoke(group, ["restore", "RestoreId1"])
    assert res.exit_code == 0
    assert "Restored RestoreId1: Pasta bake" in res.output


def test_restore_ambiguous_lists_removed(group, store):
    store.add_items(
        [
            make_item("GoneOne001", title="Chicken curry"),
            make_item("GoneTwo002", title="Chicken soup"),
        ]
    )
    store.remove("GoneOne001")
    store.remove("GoneTwo002")
    res = invoke(group, ["restore", "chicken"])
    assert res.exit_code == 1
    assert "Several removed reels match" in res.output
    assert "GoneOne001" in res.output and "GoneTwo002" in res.output


def test_restore_nothing_to_restore(group, store):
    res = invoke(group, ["restore"])
    assert res.exit_code == 1
    assert "Nothing to restore" in res.output


# --------------------------------------------------------------------- probe


def test_probe_prints_result_json(group, settings, monkeypatch):
    seen = {}

    def fake(s, url, out_dir, log):
        seen.update(url=url, out_dir=out_dir)
        return {"url": url, "found": []}

    monkeypatch.setattr(collector, "probe", fake)
    res = invoke(group, ["probe", "https://www.instagram.com/reels/"])
    assert res.exit_code == 0
    assert json.loads(res.output)["url"] == "https://www.instagram.com/reels/"
    assert seen["out_dir"] == settings.logs_dir
