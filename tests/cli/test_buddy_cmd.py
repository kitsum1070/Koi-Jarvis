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


def _built_app(folder, *, build_time=1_000_000, source_time=900_000):
    import os

    outputs = [
        folder / "out" / "main" / "index.js",
        folder / "out" / "preload" / "index.js",
        folder / "out" / "renderer" / "index.html",
    ]
    source = folder / "src" / "main" / "index.ts"
    for path in [*outputs, source]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    for path in outputs:
        os.utime(path, (build_time, build_time))
    os.utime(source, (source_time, source_time))
    return source


class _Done:
    def __init__(self, returncode=0):
        self.returncode = returncode


def _record_runs(monkeypatch, build_returncode=0):
    ran = []

    def run(cmd, **kw):
        ran.append(cmd)
        return _Done(build_returncode if cmd[-1] == "build" else 0)

    monkeypatch.setattr(buddy_cmd.subprocess, "run", run)
    return ran


def test_edited_buddy_is_rebuilt_before_it_starts(app_folder, monkeypatch):
    _built_app(app_folder, source_time=1_000_100)
    ran = _record_runs(monkeypatch)
    result = CliRunner().invoke(buddy_cmd.buddy, ["--no-server"])
    assert result.exit_code == 0, result.output
    assert [cmd[-2:] for cmd in ran] == [["run", "build"], ["run", "start:built"]]
    assert "Rebuilding" in result.output


def test_unchanged_buddy_starts_without_a_build(app_folder, monkeypatch):
    _built_app(app_folder)
    ran = _record_runs(monkeypatch)
    result = CliRunner().invoke(buddy_cmd.buddy, ["--no-server"])
    assert result.exit_code == 0, result.output
    assert [cmd[-1] for cmd in ran] == ["start:built"]


def test_test_files_and_dev_mode_never_rebuild(app_folder, monkeypatch):
    import os

    source = _built_app(app_folder)
    test_file = source.with_name("index.test.ts")
    test_file.write_text("")
    os.utime(test_file, (1_000_100, 1_000_100))
    assert not buddy_cmd.build_is_outdated(app_folder)

    os.utime(source, (1_000_100, 1_000_100))
    ran = _record_runs(monkeypatch)
    result = CliRunner().invoke(buddy_cmd.buddy, ["--no-server", "--dev"])
    assert result.exit_code == 0, result.output
    assert [cmd[-1] for cmd in ran] == ["dev"]


def test_newer_package_lock_counts_as_a_change(app_folder):
    import os

    _built_app(app_folder)
    lock = app_folder / "package-lock.json"
    lock.write_text("{}")
    os.utime(lock, (1_000_100, 1_000_100))
    assert buddy_cmd.build_is_outdated(app_folder)


def test_failed_rebuild_falls_back_to_the_previous_build(app_folder, monkeypatch):
    _built_app(app_folder, source_time=1_000_100)
    ran = _record_runs(monkeypatch, build_returncode=1)
    result = CliRunner().invoke(buddy_cmd.buddy, ["--no-server"])
    assert result.exit_code == 0, result.output
    assert [cmd[-1] for cmd in ran] == ["build", "start:built"]
    assert "previous build" in result.output


def test_rebuild_overlaps_the_server_start(app_folder, monkeypatch):
    _built_app(app_folder, source_time=1_000_100)
    order = []
    monkeypatch.setattr(buddy_cmd, "server_running", lambda url, timeout=2.0: False)
    monkeypatch.setattr(buddy_cmd, "start_server", lambda h, p: order.append("serve"))
    monkeypatch.setattr(
        buddy_cmd, "wait_for_server", lambda url, seconds=0: order.append("wait")
    )

    def run(cmd, **kw):
        order.append(cmd[-1])
        return _Done()

    monkeypatch.setattr(buddy_cmd.subprocess, "run", run)
    result = CliRunner().invoke(buddy_cmd.buddy, [])
    assert result.exit_code == 0, result.output
    assert order == ["serve", "build", "wait", "start:built"]
    assert "still starting" in result.output


def test_server_running_treats_any_answer_as_up(monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "get", lambda url, timeout: None)
    assert buddy_cmd.server_running("http://127.0.0.1:1")

    def refuse(url, timeout):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "get", refuse)
    assert not buddy_cmd.server_running("http://127.0.0.1:1")


def test_wait_for_server_polls_until_up(monkeypatch):
    answers = iter([False, False, True])
    monkeypatch.setattr(buddy_cmd, "server_running", lambda url: next(answers))
    monkeypatch.setattr(buddy_cmd.time, "sleep", lambda s: None)
    assert buddy_cmd.wait_for_server("http://x", seconds=60)
    monkeypatch.setattr(buddy_cmd, "server_running", lambda url: False)
    assert not buddy_cmd.wait_for_server("http://x", seconds=0)


def _config(host="127.0.0.1", port=8000, enabled="", agent_tools=""):
    from types import SimpleNamespace

    return SimpleNamespace(
        server=SimpleNamespace(host=host, port=port),
        tools=SimpleNamespace(enabled=enabled),
        agent=SimpleNamespace(tools=agent_tools),
    )


def test_server_address_reaches_a_wildcard_bind_locally(monkeypatch):
    import openjarvis.core.config as core_config

    monkeypatch.setattr(core_config, "load_config", lambda: _config("0.0.0.0", 9001))
    assert buddy_cmd._server_address(None, None) == ("127.0.0.1", 9001)
    assert buddy_cmd._server_address("192.168.1.5", 9100) == ("192.168.1.5", 9100)

    def broken():
        raise ValueError("bad config")

    monkeypatch.setattr(core_config, "load_config", broken)
    assert buddy_cmd._server_address(None, None) == ("127.0.0.1", 8000)


def test_missing_buddy_tools_reads_list_or_comma_string(monkeypatch):
    import openjarvis.core.config as core_config

    some = ["play_background_music", "stop_music"]
    monkeypatch.setattr(core_config, "load_config", lambda: _config(enabled=some))
    missing = buddy_cmd.missing_buddy_tools()
    assert "play_background_music" not in missing
    assert "start_voice_clip" in missing

    every = ",".join(buddy_cmd.BUDDY_TOOLS)
    monkeypatch.setattr(core_config, "load_config", lambda: _config(agent_tools=every))
    assert buddy_cmd.missing_buddy_tools() == []


def test_start_server_on_windows_opens_its_own_console(monkeypatch):
    calls = []
    monkeypatch.setattr(buddy_cmd.sys, "platform", "win32")
    monkeypatch.setattr(buddy_cmd.subprocess, "CREATE_NEW_CONSOLE", 16, raising=False)
    monkeypatch.setattr(
        buddy_cmd.subprocess, "Popen", lambda cmd, **kw: calls.append((cmd, kw))
    )
    buddy_cmd.start_server("127.0.0.1", 8123)
    ((command, kwargs),) = calls
    assert command[-5:] == ["serve", "--host", "127.0.0.1", "--port", "8123"]
    assert kwargs == {"creationflags": 16}


def test_start_server_elsewhere_logs_to_the_config_folder(tmp_path, monkeypatch):
    import openjarvis.core.paths as core_paths

    calls = []
    monkeypatch.setattr(buddy_cmd.sys, "platform", "linux")
    monkeypatch.setattr(core_paths, "get_config_dir", lambda: tmp_path)

    def popen(cmd, **kw):
        calls.append(kw)
        kw["stdout"].close()

    monkeypatch.setattr(buddy_cmd.subprocess, "Popen", popen)
    buddy_cmd.start_server("127.0.0.1", 8123)
    assert calls[0]["start_new_session"] is True
    assert (tmp_path / "logs" / "buddy-serve.log").is_file()


def test_startpage_status_and_logout(monkeypatch):
    import openjarvis.tools.startpage as startpage

    states = iter(
        [
            {"configured": False, "signedIn": False, "email": None},
            {"configured": True, "signedIn": True, "email": "a@example.com"},
            {"configured": True, "signedIn": False, "email": None},
        ]
    )
    signed_out = []

    class _Client:
        @classmethod
        def from_credentials(cls):
            return cls()

        def status(self):
            return next(states)

        def sign_out(self):
            signed_out.append(True)

    monkeypatch.setattr(startpage, "StartpageClient", _Client)
    runner = CliRunner()
    outputs = [
        runner.invoke(buddy_cmd.buddy, ["startpage-status"]).output for _ in range(3)
    ]
    assert "Not set up" in outputs[0]
    assert "a@example.com" in outputs[1]
    assert "not signed in" in outputs[2]
    result = runner.invoke(buddy_cmd.buddy, ["logout-startpage"])
    assert result.exit_code == 0, result.output
    assert signed_out == [True]
