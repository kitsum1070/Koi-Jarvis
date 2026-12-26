"""Tests for choosing a Python interpreter from PATH."""

from __future__ import annotations

import subprocess
import sys

import pytest

from openjarvis.core import utils

STORE = "C:\\Users\\me\\AppData\\Local\\Microsoft\\WindowsApps\\"


def _on_path(monkeypatch, system: str, **found: str) -> None:
    monkeypatch.setattr(utils.platform, "system", lambda: system)
    monkeypatch.setattr(utils.shutil, "which", found.get)


def test_python3_comes_before_python(monkeypatch):
    _on_path(monkeypatch, "Linux", python3="/usr/bin/python3", python="/bin/python")
    assert utils.get_python_executable() == "/usr/bin/python3"


def test_store_placeholder_is_passed_over_for_a_real_python(monkeypatch):
    _on_path(
        monkeypatch,
        "Windows",
        python3=STORE + "python3.EXE",
        python="C:\\Python312\\python.EXE",
    )
    assert utils.get_python_executable() == "C:\\Python312\\python.EXE"


def test_only_store_placeholders_means_the_running_python(monkeypatch):
    _on_path(
        monkeypatch,
        "Windows",
        python3=STORE + "python3.EXE",
        python=STORE + "python.EXE",
    )
    assert utils.get_python_executable() == sys.executable


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_nothing_on_path_names_the_missing_command(monkeypatch, system):
    _on_path(monkeypatch, system)
    assert utils.get_python_executable() == "python3"


def test_the_chosen_python_runs():
    result = subprocess.run(
        [utils.get_python_executable(), "-c", "print('ready')"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.stdout.strip() == "ready"
