"""Tests for ``jarvis buddy``. No server, npm or Electron process is started."""

from __future__ import annotations

import json

import pytest
import tomlkit
from click.testing import CliRunner

from openjarvis.cli import buddy_cmd


@pytest.fixture
def app_folder(tmp_path, monkeypatch):
    folder = tmp_path / "desktop-buddy"
    (folder / "node_modules").mkdir(parents=True)
    (folder / "package.json").write_text("{}")
    monkeypatch.setenv("OPENJARVIS_BUDDY_DIR", str(folder))
    monkeypatch.setattr(buddy_cmd.shutil, "which", lambda name: f"C:/bin/{name}.cmd")
    monkeypatch.setattr(buddy_cmd, "_server_address", lambda h, p: ("127.0.0.1", 8123))
    monkeypatch.setattr(buddy_cmd, "missing_buddy_tools", lambda: [])
    return folder


def test_app_dir_points_at_apps_folder(monkeypatch):
    monkeypatch.delenv("OPENJARVIS_BUDDY_DIR", raising=False)
    path = buddy_cmd.app_dir()
    assert path.parts[-2:] == ("apps", "desktop-buddy")


def test_launch_prefers_built_app(app_folder):
    assert buddy_cmd.launch_command(app_folder, dev=False)[-1] == "dev"
    built = app_folder / "out" / "main"
    built.mkdir(parents=True)
    (built / "index.js").write_text("")
    assert buddy_cmd.launch_command(app_folder, dev=False)[-1] == "start:built"
    assert buddy_cmd.launch_command(app_folder, dev=True)[-1] == "dev"


def test_built_app_runs_electron_directly(app_folder):
    built = app_folder / "out" / "main"
    built.mkdir(parents=True)
    (built / "index.js").write_text("")
    electron = app_folder / "node_modules" / "electron"
    (electron / "dist").mkdir(parents=True)
    (electron / "path.txt").write_text("electron.exe")
    (electron / "dist" / "electron.exe").write_text("")
    command = buddy_cmd.launch_command(app_folder, dev=False)
    assert command == [str(electron / "dist" / "electron.exe"), "."]
    # Dev mode still needs electron-vite through npm.
    assert buddy_cmd.launch_command(app_folder, dev=True)[-1] == "dev"


def test_no_server_skips_the_server_check(app_folder, monkeypatch):
    ran = []
    monkeypatch.setattr(
        buddy_cmd, "server_running", lambda url, timeout=2.0: pytest.fail("probed")
    )
    monkeypatch.setattr(
        buddy_cmd.subprocess, "run", lambda cmd, **kw: ran.append((cmd, kw))
    )
    result = CliRunner().invoke(buddy_cmd.buddy, ["--no-server"])
    assert result.exit_code == 0, result.output
    ((_command, kwargs),) = ran
    assert kwargs["env"]["OPENJARVIS_URL"] == "http://127.0.0.1:8123"


def test_starts_server_then_buddy(app_folder, monkeypatch):
    started, ran = [], []
    monkeypatch.setattr(buddy_cmd, "server_running", lambda url, timeout=2.0: False)
    monkeypatch.setattr(buddy_cmd, "start_server", lambda h, p: started.append((h, p)))
    monkeypatch.setattr(buddy_cmd, "wait_for_server", lambda url, seconds=0: True)
    monkeypatch.setattr(
        buddy_cmd.subprocess, "run", lambda cmd, **kw: ran.append((cmd, kw))
    )
    result = CliRunner().invoke(buddy_cmd.buddy, [])
    assert result.exit_code == 0, result.output
    assert started == [("127.0.0.1", 8123)]
    ((command, kwargs),) = ran
    assert command[-2:] == ["run", "dev"]
    assert kwargs["env"]["OPENJARVIS_URL"] == "http://127.0.0.1:8123"
    assert json.loads(kwargs["env"]["OPENJARVIS_CLI"])[-1] == "openjarvis.cli"


def test_running_server_is_reused_and_install_runs_npm(app_folder, monkeypatch):
    ran = []
    monkeypatch.setattr(buddy_cmd, "server_running", lambda url, timeout=2.0: True)
    monkeypatch.setattr(
        buddy_cmd, "start_server", lambda h, p: pytest.fail("must not start")
    )

    class _Done:
        returncode = 0

    def run(cmd, **kw):
        ran.append(cmd)
        return _Done()

    monkeypatch.setattr(buddy_cmd.subprocess, "run", run)
    result = CliRunner().invoke(buddy_cmd.buddy, ["--install"])
    assert result.exit_code == 0, result.output
    assert ran[0][-1] == "install"


def test_missing_packages_explains_install(app_folder):
    (app_folder / "node_modules").rmdir()
    result = CliRunner().invoke(buddy_cmd.buddy, [])
    assert result.exit_code != 0
    assert "jarvis buddy --install" in result.output


def test_enable_tools_adds_missing_names(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text(
        '[tools]\nenabled = "think,web_search"\n\n[server]\nport = 8000\n'
    )
    monkeypatch.setenv("OPENJARVIS_CONFIG", str(config))
    result = CliRunner().invoke(buddy_cmd.buddy, ["enable-tools"])
    assert result.exit_code == 0, result.output
    data = tomlkit.parse(config.read_text())
    names = data["tools"]["enabled"].split(",")
    assert names[:2] == ["think", "web_search"]
    assert set(buddy_cmd.BUDDY_TOOLS) <= set(names)
    assert data["server"]["port"] == 8000
    again = CliRunner().invoke(buddy_cmd.buddy, ["enable-tools"])
    assert "already" in again.output
