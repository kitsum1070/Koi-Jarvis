"""Smoke tests for `jarvis self-update`.

Focus on the surface that's easy to corrupt (output formatting, exit
codes, --check short-circuit). We don't actually run pip/uv from a
unit test; the subprocess call is mocked.
"""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from openjarvis.cli._install_detect import InstallInfo
from openjarvis.cli.self_update_cmd import _setup_hint, self_update


def _mock_info(kind: str = "editable-git") -> InstallInfo:
    if kind != "editable-git":
        return InstallInfo(kind)
    return InstallInfo(kind, "jarvis self-update", Path("/tmp/repo with spaces"))


def test_check_shows_the_plan_and_runs_nothing():
    with (
        patch(
            "openjarvis.cli.self_update_cmd.detect_install",
            return_value=_mock_info(),
        ),
        patch("openjarvis.cli.self_update_cmd.subprocess.run") as mock_run,
    ):
        result = CliRunner().invoke(self_update, ["--check"])
    assert result.exit_code == 0
    assert "git pull --ff-only" in result.output
    assert "repo with spaces" in result.output
    mock_run.assert_not_called()


@pytest.mark.parametrize("args", [["--check"], ["-y"], []])
@pytest.mark.parametrize("kind", ["pypi", "uv-tool", "unknown"])
def test_a_copy_that_is_not_a_checkout_is_left_alone(kind, args):
    """The ``openjarvis`` package on PyPI is a different project."""
    with (
        patch(
            "openjarvis.cli.self_update_cmd.detect_install",
            return_value=_mock_info(kind),
        ),
        patch("openjarvis.cli.self_update_cmd.subprocess.run") as mock_run,
    ):
        result = CliRunner().invoke(self_update, args)
    assert result.exit_code == 1
    assert "cannot update itself" in result.output
    assert "pip" not in result.output
    mock_run.assert_not_called()


@pytest.mark.parametrize(
    "platform, script, said",
    [("win32", True, True), ("win32", False, False), ("linux", True, False)],
)
def test_windows_is_told_how_to_update_koi(
    tmp_path, monkeypatch, platform, script, said
):
    if script:
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "setup.ps1").touch()
    monkeypatch.setattr("openjarvis.cli.self_update_cmd.sys.platform", platform)
    assert ("setup.ps1" in _setup_hint(tmp_path)) is said


@pytest.mark.parametrize("shallow", ["true", "false"])
def test_editable_git_repairs_history_and_rebuilds_active_venv(monkeypatch, shallow):
    """Recover tags before rebuilding even when Git has no new commits."""
    mock_proc = CompletedProcess([], 0, stdout=shallow + "\n", stderr="")
    monkeypatch.setattr("openjarvis.cli.self_update_cmd.sys.prefix", "/managed venv")
    monkeypatch.setattr(
        "openjarvis.cli.self_update_cmd.sys.executable", "/managed venv/bin/python"
    )
    with (
        patch(
            "openjarvis.cli.self_update_cmd.detect_install",
            return_value=_mock_info(),
        ),
        patch(
            "openjarvis.cli.self_update_cmd.subprocess.run",
            return_value=mock_proc,
        ) as mock_run,
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0, result.output
    commands = [call.args[0] for call in mock_run.call_args_list]
    assert commands[0] == ["git", "rev-parse", "--is-shallow-repository"]
    assert commands[1] == ["git", "fetch", "--tags"] + (
        ["--unshallow"] if shallow == "true" else []
    )
    assert commands[2] == ["git", "pull", "--ff-only"]
    assert commands[3] == [
        "uv",
        "sync",
        "--python",
        "/managed venv/bin/python",
        "--inexact",
        "--reinstall-package",
        "openjarvis",
    ]
    for call in mock_run.call_args_list:
        assert call.kwargs.get("shell") is not True
        assert call.kwargs["cwd"] == _mock_info().repo_root
    assert mock_run.call_args.kwargs["env"]["UV_PROJECT_ENVIRONMENT"] == "/managed venv"


def test_editable_global_install_rebuilds_running_interpreter(monkeypatch):
    mock_proc = CompletedProcess([], 0, stdout="false\n", stderr="")
    monkeypatch.setattr("openjarvis.cli.self_update_cmd.sys.prefix", "/global python")
    monkeypatch.setattr(
        "openjarvis.cli.self_update_cmd.sys.base_prefix", "/global python"
    )
    monkeypatch.setattr(
        "openjarvis.cli.self_update_cmd.sys.executable", "/global python/python"
    )
    with (
        patch(
            "openjarvis.cli.self_update_cmd.detect_install",
            return_value=_mock_info(),
        ),
        patch(
            "openjarvis.cli.self_update_cmd.subprocess.run",
            return_value=mock_proc,
        ) as mock_run,
    ):
        result = CliRunner().invoke(self_update, ["-y"])

    assert result.exit_code == 0
    assert mock_run.call_args.args[0] == [
        "uv",
        "pip",
        "install",
        "--python",
        "/global python/python",
        "--reinstall-package",
        "openjarvis",
        "-e",
        ".",
    ]


@pytest.mark.parametrize("failed_step", [0, 1, 2, 3])
def test_editable_upgrade_stops_on_failure(monkeypatch, failed_step):
    monkeypatch.setattr("openjarvis.cli.self_update_cmd.sys.prefix", "/managed venv")
    responses = [CompletedProcess([], 0, stdout="true\n", stderr="")] * failed_step
    responses.append(CompletedProcess([], 7, stdout="", stderr="failed"))
    with (
        patch(
            "openjarvis.cli.self_update_cmd.detect_install",
            return_value=_mock_info(),
        ),
        patch(
            "openjarvis.cli.self_update_cmd.subprocess.run", side_effect=responses
        ) as run,
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 7
    assert run.call_count == failed_step + 1
    assert "Upgrade complete" not in result.output


def test_decline_confirmation_exits_nonzero():
    with (
        patch(
            "openjarvis.cli.self_update_cmd.detect_install",
            return_value=_mock_info(),
        ),
        patch("openjarvis.cli.self_update_cmd.subprocess.run") as mock_run,
    ):
        result = CliRunner().invoke(self_update, input="n\n")
    assert result.exit_code == 1
    assert "Aborted" in result.output
    mock_run.assert_not_called()
