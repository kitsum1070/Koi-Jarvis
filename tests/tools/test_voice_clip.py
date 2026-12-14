"""Tests for the Voice Clip launcher tools. No real process or socket is used."""

from __future__ import annotations

import subprocess as real_subprocess
import sys
from types import SimpleNamespace

import pytest

from openjarvis.core.types import ToolCall
from openjarvis.platform import processes as proc_util
from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
from openjarvis.tools import voice_clip
from openjarvis.tools._stubs import ToolExecutor
from openjarvis.voiceclip import security as vc_security


class _Child:
    pid = 5150


@pytest.fixture(autouse=True)
def network(monkeypatch, tmp_path):
    """An empty config.toml and a PC on 192.168.1.20 unless a test says otherwise."""
    config = tmp_path / "config.toml"
    config.write_text("", encoding="utf-8")
    monkeypatch.setenv("OPENJARVIS_CONFIG", str(config))
    monkeypatch.delenv("OPENJARVIS_VOICECLIP_ARGS", raising=False)
    state = {"address": "192.168.1.20", "config": config}
    monkeypatch.setattr(vc_security, "phone_address", lambda: state["address"])
    return state


@pytest.fixture
def env(monkeypatch, tmp_path):
    state = {"port_open": False, "alive": set(), "spawned": [], "killed": []}

    def popen(command, **kwargs):
        state["spawned"].append((command, kwargs))
        state["alive"].add(_Child.pid)
        return _Child()

    monkeypatch.setattr(
        voice_clip,
        "subprocess",
        SimpleNamespace(
            Popen=popen,
            DEVNULL=real_subprocess.DEVNULL,
            list2cmdline=real_subprocess.list2cmdline,
        ),
    )
    monkeypatch.setattr(
        proc_util, "port_open", lambda port, *a, **k: state["port_open"]
    )
    monkeypatch.setattr(voice_clip, "port_listening", lambda port: state["port_open"])
    monkeypatch.setattr(proc_util, "process_create_time", lambda pid: 50.0)
    monkeypatch.setattr(
        proc_util,
        "matches_record",
        lambda record, name_hint="": record.get("pid") in state["alive"],
    )

    def terminate(pid, timeout=3.0):
        state["killed"].append(pid)
        state["alive"].discard(pid)
        return True

    monkeypatch.setattr(proc_util, "terminate_tree", terminate)
    # Never touch real windows on the desktop running the tests.
    state["window"] = True
    state["raised"] = []
    state["scheduled"] = []
    monkeypatch.setattr(
        voice_clip,
        "bring_window_to_front",
        lambda *a, **k: state["raised"].append(k) or state["window"],
    )
    monkeypatch.setattr(
        voice_clip, "_raise_when_ready", lambda: state["scheduled"].append(True)
    )
    state["launcher"] = voice_clip.VoiceClipLauncher(
        tmp_path / "launcher.json", port=8443
    )
    return state


def test_command_prefers_jarvis_on_path(monkeypatch, network):
    network["address"] = None
    monkeypatch.setattr(voice_clip.shutil, "which", lambda name: "C:/bin/jarvis.exe")
    assert voice_clip.voice_clip_command() == ["C:/bin/jarvis.exe", "voiceclip"]
    monkeypatch.setattr(voice_clip.shutil, "which", lambda name: None)
    assert voice_clip.voice_clip_command() == [
        sys.executable,
        "-m",
        "openjarvis.cli",
        "voiceclip",
    ]


def test_command_listens_on_the_phone_network_only(monkeypatch):
    monkeypatch.setattr(voice_clip.shutil, "which", lambda name: "C:/bin/jarvis.exe")
    assert voice_clip.voice_clip_command() == [
        "C:/bin/jarvis.exe",
        "voiceclip",
        "--bind",
        "192.168.1.20",
    ]


def test_command_keeps_the_bind_from_config(monkeypatch, network):
    network["config"].write_text(
        '[voiceclip]\nbind = "192.168.1.23"\n', encoding="utf-8"
    )
    monkeypatch.setattr(voice_clip.shutil, "which", lambda name: "C:/bin/jarvis.exe")
    assert voice_clip.voice_clip_command() == ["C:/bin/jarvis.exe", "voiceclip"]


def test_command_keeps_public_from_config(monkeypatch, network):
    network["config"].write_text("[voiceclip]\npublic = true\n", encoding="utf-8")
    monkeypatch.setattr(voice_clip.shutil, "which", lambda name: "C:/bin/jarvis.exe")
    assert voice_clip.voice_clip_command() == ["C:/bin/jarvis.exe", "voiceclip"]


def test_bind_from_env_is_not_doubled(monkeypatch):
    monkeypatch.setattr(voice_clip.shutil, "which", lambda name: "C:/bin/jarvis.exe")
    monkeypatch.setenv("OPENJARVIS_VOICECLIP_ARGS", "--bind 10.0.0.7")
    assert voice_clip.voice_clip_command() == [
        "C:/bin/jarvis.exe",
        "voiceclip",
        "--bind",
        "10.0.0.7",
    ]


def test_extra_args_from_env(monkeypatch):
    monkeypatch.setattr(voice_clip.shutil, "which", lambda name: "C:/bin/jarvis.exe")
    monkeypatch.setenv("OPENJARVIS_VOICECLIP_ARGS", "--public")
    assert voice_clip.voice_clip_command() == [
        "C:/bin/jarvis.exe",
        "voiceclip",
        "--public",
    ]


def test_windows_console_keeps_window_open():
    line = voice_clip.windows_console_command(["C:/a b/jarvis.exe", "voiceclip"])
    assert line.startswith('cmd.exe /k "title Voice Clip & ')
    assert '"C:/a b/jarvis.exe" voiceclip' in line


def test_port_from_env(monkeypatch):
    monkeypatch.setenv("OPENJARVIS_VOICECLIP_PORT", "9000")
    assert voice_clip.voice_clip_port() == 9000
    monkeypatch.setenv("OPENJARVIS_VOICECLIP_PORT", "nope")
    assert voice_clip.voice_clip_port() == voice_clip.DEFAULT_PORT


def test_start_launches_in_own_console_and_records(env):
    text = env["launcher"].start()
    assert "starting" in text
    ((command, kwargs),) = env["spawned"]
    assert "voiceclip" in (command if isinstance(command, str) else " ".join(command))
    if proc_util.IS_WINDOWS:
        assert kwargs["creationflags"] & proc_util.CREATE_NEW_CONSOLE
    assert env["launcher"].record.read()["pid"] == _Child.pid


def test_start_detects_running_by_port(env):
    env["port_open"] = True
    text = env["launcher"].start()
    assert "already running" in text and "QR code" in text
    assert "in front" in text
    assert env["raised"] and env["spawned"] == []


def test_running_server_without_a_window_we_can_find(env):
    env["port_open"] = True
    env["window"] = False
    text = env["launcher"].start()
    assert "already running" in text and "could not find" in text
    assert "in front" not in text


def test_fresh_start_raises_its_window_on_windows(env):
    env["launcher"].start()
    assert env["scheduled"] == ([True] if proc_util.IS_WINDOWS else [])


def test_start_mentions_the_qr_code(env):
    assert "QR code" in env["launcher"].start()
    ((command, _kwargs),) = env["spawned"]
    line = command if isinstance(command, str) else " ".join(command)
    assert "--bind 192.168.1.20" in line


def test_start_without_a_shared_network_explains_instead(env, network):
    network["address"] = None
    text = env["launcher"].start()
    assert "same network" in text
    assert env["spawned"] == []
    assert env["launcher"].record.read() is None


def test_start_detects_our_starting_process(env):
    env["launcher"].start()
    assert "still starting" in env["launcher"].start()
    assert len(env["spawned"]) == 1


def test_window_left_open_after_server_ended_is_replaced(env, monkeypatch):
    env["launcher"].start()
    later = voice_clip._now() + 120
    monkeypatch.setattr(voice_clip, "_now", lambda: later)
    assert "starting" in env["launcher"].start()
    assert env["killed"] == [_Child.pid]
    assert len(env["spawned"]) == 2


def test_stop_kills_only_what_jarvis_started(env):
    env["launcher"].start()
    assert env["launcher"].stop() == "Voice Clip stopped."
    assert env["killed"] == [_Child.pid]
    assert env["launcher"].record.read() is None


def test_stop_leaves_foreign_server_alone(env):
    env["port_open"] = True
    assert "not started by Jarvis" in env["launcher"].stop()
    assert env["killed"] == []


def test_stop_when_not_running(env):
    assert env["launcher"].stop() == "Voice Clip was not running."


def test_tools_through_executor(env):
    launcher = env["launcher"]
    executor = ToolExecutor(
        [
            voice_clip.StartVoiceClipTool(launcher=launcher),
            voice_clip.StopVoiceClipTool(launcher=launcher),
        ]
    )
    started = executor.execute(ToolCall(id="1", name="start_voice_clip", arguments=""))
    assert started.success and "starting" in started.content
    stopped = executor.execute(ToolCall(id="2", name="stop_voice_clip", arguments=""))
    assert stopped.content == "Voice Clip stopped."


def test_launch_failure_is_reported(env, monkeypatch):
    def broken(*a, **k):
        raise FileNotFoundError("missing")

    monkeypatch.setattr(voice_clip.subprocess, "Popen", broken)  # fake namespace
    result = voice_clip.StartVoiceClipTool(launcher=env["launcher"]).execute()
    assert result.success is False
    assert "jarvis command" in result.content


def test_canonical_capabilities():
    assert DEFAULT_TOOL_CAPABILITIES["start_voice_clip"] == ["code:execute"]
    assert DEFAULT_TOOL_CAPABILITIES["stop_voice_clip"] == ["code:execute"]


def test_bring_window_to_front_waits_for_the_window(monkeypatch):
    if not proc_util.IS_WINDOWS:
        assert voice_clip.bring_window_to_front(wait=0.0) is False
        return
    calls = {"n": 0}
    raised = []

    def find(prefix):
        calls["n"] += 1
        return 42 if calls["n"] >= 3 else 0

    monkeypatch.setattr(voice_clip, "_find_console_window", find)
    monkeypatch.setattr(
        voice_clip.win, "raise_window", lambda h: raised.append(h) or True
    )
    monkeypatch.setattr(voice_clip.time, "sleep", lambda s: None)
    assert voice_clip.bring_window_to_front(wait=5.0) is True
    assert raised == [42]


def test_bring_window_to_front_gives_up(monkeypatch):
    monkeypatch.setattr(voice_clip, "_find_console_window", lambda prefix: 0)
    monkeypatch.setattr(voice_clip.time, "sleep", lambda s: None)
    assert voice_clip.bring_window_to_front(wait=0.0) is False
