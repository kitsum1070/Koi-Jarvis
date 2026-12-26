"""Tests for the offer of an update."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from openjarvis.cli import _version_check
from openjarvis.cli._install_detect import InstallInfo
from openjarvis.cli._version_check import (
    _check_disabled,
    _config_disabled,
    check_for_updates,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for v in ("OPENJARVIS_NO_UPDATE_CHECK", "CI", "OPENJARVIS_CONFIG"):
        monkeypatch.delenv(v, raising=False)
    # Point config + cache at empty tmp paths so tests don't see the
    # developer's real ~/.openjarvis state.
    monkeypatch.setenv("OPENJARVIS_CONFIG", str(tmp_path / "no-config.toml"))
    monkeypatch.setattr(_version_check, "_CACHE_PATH", tmp_path / "version-check.json")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()


def _commit(repo: Path, message: str) -> None:
    _git(repo, "commit", "--allow-empty", "-m", message)


@pytest.fixture()
def checkout(tmp_path, monkeypatch) -> tuple[Path, Path]:
    """A repository and a clone of it that Jarvis appears to run from."""
    for name in ("GIT_AUTHOR", "GIT_COMMITTER"):
        monkeypatch.setenv(f"{name}_NAME", "Update Test")
        monkeypatch.setenv(f"{name}_EMAIL", "test@example.invalid")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    source, clone = tmp_path / "source", tmp_path / "clone"
    source.mkdir()
    _git(source, "init", "-b", "main")
    _commit(source, "first")
    _git(tmp_path, "clone", str(source), str(clone))
    monkeypatch.setattr(
        "openjarvis.cli._install_detect.detect_install",
        lambda: InstallInfo("editable-git", "jarvis self-update", clone),
    )
    return source, clone


class TestCheckDisabled:
    def test_default_not_disabled(self):
        assert _check_disabled() is False

    @pytest.mark.parametrize("value", ["1", "true", "yes", "on", "anything"])
    def test_jarvis_no_update_check_disables(self, monkeypatch, value):
        monkeypatch.setenv("OPENJARVIS_NO_UPDATE_CHECK", value)
        assert _check_disabled() is True

    @pytest.mark.parametrize("value", ["", "0", "false", "no", "off"])
    def test_falsy_does_not_disable(self, monkeypatch, value):
        monkeypatch.setenv("OPENJARVIS_NO_UPDATE_CHECK", value)
        assert _check_disabled() is False

    def test_ci_env_disables_by_default(self, monkeypatch):
        monkeypatch.setenv("CI", "true")
        assert _check_disabled() is True

    def test_ci_false_does_not_disable(self, monkeypatch):
        monkeypatch.setenv("CI", "false")
        assert _check_disabled() is False


class TestConfigDisabled:
    def test_missing_file_not_disabled(self):
        assert _config_disabled() is False

    def test_auto_update_false_disables(self, monkeypatch, tmp_path):
        cfg = tmp_path / "config.toml"
        cfg.write_text("[updates]\nauto_update = false\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _config_disabled() is True

    def test_auto_update_true_does_not_disable(self, monkeypatch, tmp_path):
        cfg = tmp_path / "config.toml"
        cfg.write_text("[updates]\nauto_update = true\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _config_disabled() is False

    def test_updates_section_absent_does_not_disable(self, monkeypatch, tmp_path):
        cfg = tmp_path / "config.toml"
        cfg.write_text("[other]\nkey = 1\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _config_disabled() is False

    def test_malformed_toml_treated_as_optout(self, monkeypatch, tmp_path):
        """A typo in the user's config must not silently re-enable updates.

        Conservative: if the user touched the file at all, assume they meant
        to opt out and would rather see no nudge than the wrong behavior.
        """
        cfg = tmp_path / "config.toml"
        cfg.write_text("[updates\nauto_update = false\n")  # missing ]
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _config_disabled() is True

    def test_openjarvis_config_env_override(self, monkeypatch, tmp_path):
        """OPENJARVIS_CONFIG should redirect the lookup, matching core.config."""
        cfg = tmp_path / "alt.toml"
        cfg.write_text("[updates]\nauto_update = false\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _check_disabled() is True


class TestOffer:
    def test_nothing_new_offers_nothing(self, checkout, capsys):
        _version_check._do_check()
        assert capsys.readouterr().err == ""

    def test_a_new_commit_on_the_followed_branch_is_offered(self, checkout, capsys):
        _commit(checkout[0], "second")
        _version_check._do_check()
        said = capsys.readouterr().err
        assert "An update to Koi-Jarvis is available" in said
        assert "jarvis self-update" in said

    def test_the_offer_ends_once_updated(self, checkout, capsys):
        source, clone = checkout
        _commit(source, "second")
        _version_check._do_check()
        _git(clone, "pull", "--ff-only")
        capsys.readouterr()
        _version_check._do_check()
        assert capsys.readouterr().err == ""

    def test_fetched_but_not_merged_is_still_offered(self, checkout, capsys):
        source, clone = checkout
        _commit(source, "second")
        _git(clone, "fetch")
        _version_check._do_check()
        assert "available" in capsys.readouterr().err

    def test_commits_only_here_offer_nothing(self, checkout, capsys):
        _commit(checkout[1], "local work")
        _version_check._do_check()
        assert capsys.readouterr().err == ""

    def test_another_branch_offers_nothing(self, checkout, capsys):
        source, _ = checkout
        _git(source, "checkout", "-b", "other")
        _commit(source, "elsewhere")
        _version_check._do_check()
        assert capsys.readouterr().err == ""

    @pytest.mark.parametrize("args", [("--detach",), ("-b", "mine")])
    def test_a_checkout_that_follows_nothing_asks_nobody(self, checkout, args, capsys):
        source, clone = checkout
        _commit(source, "second")
        _git(clone, "checkout", *args)
        with patch("openjarvis.cli._version_check._latest_commit") as latest:
            _version_check._do_check()
        latest.assert_not_called()
        assert capsys.readouterr().err == ""

    def test_the_remote_is_asked_once_a_day(self, checkout, capsys):
        source, _ = checkout
        _version_check._do_check()
        _commit(source, "second")
        _version_check._do_check()
        assert capsys.readouterr().err == ""

        cache = _version_check._CACHE_PATH
        data = json.loads(cache.read_text())
        data["last_check"] = time.time() - 999_999
        cache.write_text(json.dumps(data))
        _version_check._do_check()
        assert "available" in capsys.readouterr().err

    def test_a_remote_that_cannot_be_reached_is_not_remembered(self, checkout, capsys):
        source, clone = checkout
        _git(clone, "remote", "set-url", "origin", str(source.parent / "gone"))
        _version_check._do_check()
        assert capsys.readouterr().err == ""
        assert not _version_check._CACHE_PATH.exists()

    @pytest.mark.parametrize(
        "text", ["", "[]", '{"last_check": 9999999999, "latest_version": "9.9.9"}']
    )
    def test_a_cache_without_a_commit_is_replaced(self, checkout, text, capsys):
        _version_check._CACHE_PATH.write_text(text)
        _version_check._do_check()
        assert capsys.readouterr().err == ""
        assert "commit" in json.loads(_version_check._CACHE_PATH.read_text())

    def test_git_never_asks_for_a_password(self, tmp_path):
        with patch("openjarvis.cli._version_check.subprocess.run") as run:
            _version_check._git(tmp_path, "ls-remote")
        assert run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
        assert run.call_args.kwargs["env"]["GCM_INTERACTIVE"] == "never"

    def test_a_copy_that_is_not_a_checkout_offers_nothing(self, monkeypatch, capsys):
        monkeypatch.setattr(
            "openjarvis.cli._install_detect.detect_install",
            lambda: InstallInfo("pypi"),
        )
        with patch("openjarvis.cli._version_check.subprocess.run") as run:
            _version_check._do_check()
        run.assert_not_called()
        assert capsys.readouterr().err == ""


class TestCheckForUpdates:
    @patch("openjarvis.cli._version_check._do_check")
    def test_runs_for_ask_command(self, mock_do):
        check_for_updates("ask")
        mock_do.assert_called_once()

    @patch("openjarvis.cli._version_check._do_check")
    def test_runs_for_doctor_command(self, mock_do):
        """Widened list: doctor wasn't checked before."""
        check_for_updates("doctor")
        mock_do.assert_called_once()

    @patch("openjarvis.cli._version_check._do_check")
    def test_skips_unknown_command(self, mock_do):
        check_for_updates("_bootstrap")
        mock_do.assert_not_called()

    @patch("openjarvis.cli._version_check._do_check")
    def test_ci_env_short_circuits_widely(self, mock_do, monkeypatch):
        monkeypatch.setenv("CI", "1")
        check_for_updates("ask")
        mock_do.assert_not_called()

    @patch(
        "openjarvis.cli._version_check._do_check",
        side_effect=Exception("boom"),
    )
    def test_exception_in_do_check_never_propagates(self, mock_do):
        # Best-effort: a broken check must not break the user's command.
        check_for_updates("ask")
        mock_do.assert_called_once()
