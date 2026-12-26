"""Tests for start_coding_session. Nothing is launched: the launcher is a fake."""

from __future__ import annotations

import pytest

from openjarvis.platform import processes as proc_util
from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
from openjarvis.tools import coding_session as cs


@pytest.fixture
def roots(tmp_path):
    (tmp_path / "OpenJarvis").mkdir()
    (tmp_path / "uni_workspace").mkdir()
    return [str(tmp_path)]


def test_resolve_folder_by_name_and_limits(roots, tmp_path):
    assert cs.resolve_folder("openjarvis", roots) == (tmp_path / "OpenJarvis").resolve()
    assert (
        cs.resolve_folder("the jarvis repo", roots)
        == (tmp_path / "OpenJarvis").resolve()
    )
    assert (
        cs.resolve_folder("uni workspace", roots)
        == (tmp_path / "uni_workspace").resolve()
    )
    with pytest.raises(cs.SessionError):
        cs.resolve_folder("C:/Windows", roots)
    with pytest.raises(cs.SessionError):
        cs.resolve_folder("nothing like it", roots)


def test_resolve_folder_tells_chinese_names_apart(tmp_path):
    for name in ("論文大綱", "實習報告", "OpenJarvis"):
        (tmp_path / name).mkdir()
    roots = [str(tmp_path)]
    assert cs.resolve_folder("實習報告", roots).name == "實習報告"
    assert cs.resolve_folder("我的論文大綱資料夾", roots).name == "論文大綱"
    assert cs.resolve_folder("論文", roots).name == "論文大綱"
    for unknown in ("旅行計劃", "！？", "the project"):
        with pytest.raises(cs.SessionError):
            cs.resolve_folder(unknown, roots)


def test_build_args_passes_model_effort_and_task():
    args = cs.build_args("claude.exe", "Investigate the tasks bug", "opus", "high")
    assert args[:5] == ["claude.exe", "--model", "opus", "--effort", "high"]
    assert args[5] == "-n" and args[6].startswith("Jarvis: Investigate")
    assert args[-1].endswith("Investigate the tasks bug")


def test_start_runs_the_launcher(monkeypatch, roots, tmp_path):
    monkeypatch.setattr(proc_util, "IS_WINDOWS", True)
    monkeypatch.setattr(cs, "find_command", lambda configured="": "claude.exe")
    launched = []
    starter = cs.SessionStarter(
        launcher=lambda args, folder: launched.append((args, folder)) or 1,
        raiser=lambda before: "Jarvis: x",
        windows=lambda: {},
        settings=({"default_folder": str(tmp_path / "OpenJarvis")}, roots),
    )
    ok, text = starter.start("Fix the input bar", model="sonnet")
    assert ok and "in front" in text
    args, folder = launched[0]
    assert folder == (tmp_path / "OpenJarvis").resolve()
    assert "--model" in args and "sonnet" in args


@pytest.mark.parametrize("model, effort", [("gpt", ""), ("", "extreme")])
def test_start_rejects_unknown_options(monkeypatch, model, effort):
    monkeypatch.setattr(proc_util, "IS_WINDOWS", True)
    ok, text = cs.SessionStarter(settings=({}, [])).start(
        "x", model=model, effort=effort
    )
    assert not ok and "Unknown" in text


def test_session_env_drops_enclosing_session_markers(monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_CHILD_SESSION", "1")
    monkeypatch.setenv("JARVIS_KEEP_ME", "1")
    monkeypatch.setattr(cs, "_persistent_env_names", lambda: set())
    env = cs.session_env()
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_CHILD_SESSION" not in env
    assert env["JARVIS_KEEP_ME"] == "1"


def test_capability():
    assert DEFAULT_TOOL_CAPABILITIES["start_coding_session"] == ["code:execute"]
