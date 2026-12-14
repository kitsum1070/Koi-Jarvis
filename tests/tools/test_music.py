"""Tests for the background music player and tools.

No test starts yt-dlp or ffplay: the module's ``subprocess`` is replaced by a
fake and executable lookup is stubbed, so nothing can play audio.
"""

from __future__ import annotations

import subprocess as real_subprocess
from types import SimpleNamespace

import pytest

from openjarvis.core.types import ToolCall
from openjarvis.media import music_player
from openjarvis.platform import processes as proc_util
from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
from openjarvis.tools import music
from openjarvis.tools._stubs import ToolExecutor


class _FakeChild:
    _next_pid = 4000

    def __init__(self, args, **kwargs):
        _FakeChild._next_pid += 1
        self.pid = _FakeChild._next_pid
        self.args = args
        self.kwargs = kwargs
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


class _FakeSubprocess:
    DEVNULL = real_subprocess.DEVNULL
    TimeoutExpired = real_subprocess.TimeoutExpired

    def __init__(self, stdout="Rainy Jazz\nhttps://stream.example/audio\n", code=0):
        self.stdout = stdout
        self.code = code
        self.run_calls = []
        self.children = []
        self.raise_timeout = False

    def run(self, args, **kwargs):
        self.run_calls.append((args, kwargs))
        if self.raise_timeout:
            raise real_subprocess.TimeoutExpired(args, kwargs.get("timeout"))
        return SimpleNamespace(returncode=self.code, stdout=self.stdout, stderr="boom")

    def Popen(self, args, **kwargs):  # noqa: N802 - mirrors subprocess API
        child = _FakeChild(args, **kwargs)
        self.children.append(child)
        return child


@pytest.fixture
def fake(monkeypatch):
    fake = _FakeSubprocess()
    monkeypatch.setattr(music_player, "subprocess", fake)
    monkeypatch.setattr(music_player, "resolve_exe", lambda name: f"C:/fake/{name}.exe")
    monkeypatch.setattr(proc_util, "bind_to_this_process", lambda pid: True)
    monkeypatch.setattr(proc_util, "process_create_time", lambda pid: 123.0)
    monkeypatch.setattr(
        proc_util, "stop_popen", lambda child, timeout=3.0: child.terminate()
    )
    alive: set[int] = set()

    def matches(record, name_hint=""):
        return record.get("pid") in alive

    monkeypatch.setattr(proc_util, "matches_record", matches)

    def terminate(pid, timeout=3.0):
        alive.discard(pid)
        return True

    monkeypatch.setattr(proc_util, "terminate_tree", terminate)
    fake.alive = alive
    return fake


@pytest.fixture
def player(tmp_path, fake):
    return music_player.MusicPlayer(state_dir=tmp_path)


def test_ytdlp_args_search_and_url():
    assert music_player.build_ytdlp_args(" rainy jazz ")[-1] == "ytsearch1:rainy jazz"
    url = "https://www.youtube.com/watch?v=abc"
    assert music_player.build_ytdlp_args(url)[-1] == url
    assert "--no-playlist" in music_player.build_ytdlp_args("x")


def test_parse_ytdlp_output_finds_title_and_url():
    title, url = music_player.parse_ytdlp_output("Song\r\nhttps://a/b\n")
    assert (title, url) == ("Song", "https://a/b")
    assert music_player.parse_ytdlp_output("https://a/b")[0] == "Unknown track"
    with pytest.raises(RuntimeError):
        music_player.parse_ytdlp_output("just a title")


def test_ffplay_args_clamp_volume_and_seek():
    args = music_player.build_ffplay_args("https://a", 150)
    assert args[:2] == ["-nodisp", "-autoexit"]
    assert args[args.index("-volume") + 1] == "100"
    assert "-ss" not in args
    seek = music_player.build_ffplay_args("https://a", -5, 42.7)
    assert seek[seek.index("-ss") + 1] == "42"
    assert seek[seek.index("-volume") + 1] == "0"


def test_clamp_volume_rejects_text():
    with pytest.raises(ValueError):
        music_player.clamp_volume("loud")


def test_play_uses_hidden_processes_and_records_state(player, fake):
    record = player.play("rainy jazz")
    assert record["title"] == "Rainy Jazz"
    ((args, kwargs),) = fake.run_calls
    assert args[0] == "C:/fake/yt-dlp.exe"
    assert kwargs["timeout"] == music_player.YTDLP_TIMEOUT
    assert kwargs["creationflags"] == proc_util.hidden_flags()
    child = fake.children[0]
    assert child.args[0] == "C:/fake/ffplay.exe"
    assert child.args[-1] == "https://stream.example/audio"
    assert child.kwargs["stdin"] == real_subprocess.DEVNULL
    saved = player._record.read()
    assert saved["pid"] == child.pid
    assert saved["query"] == "rainy jazz"
    assert saved["volume"] == music_player.DEFAULT_VOLUME


def test_play_empty_query_uses_saved_default(player, fake):
    player.save_preferences(default_query="cafe piano", volume=30)
    record = player.play("")
    assert fake.run_calls[0][0][-1] == "ytsearch1:cafe piano"
    assert record["volume"] == 30


def test_only_one_player_at_a_time(player, fake):
    player.play("one")
    first = fake.children[0]
    fake.alive.add(first.pid)
    player.play("two")
    assert first.returncode is not None
    assert len(fake.children) == 2
    assert player._record.read()["pid"] == fake.children[1].pid


def test_stop_reaches_player_started_by_another_process(tmp_path, fake):
    other = music_player.MusicPlayer(state_dir=tmp_path)
    other.play("one")
    pid = fake.children[0].pid
    fake.alive.add(pid)
    this = music_player.MusicPlayer(state_dir=tmp_path)
    assert this.stop() is True
    assert pid not in fake.alive
    assert this._record.read() is None


def test_stop_when_nothing_plays(player):
    assert player.stop() is False


def test_stale_record_is_cleared(player, fake):
    player._record.write({"pid": 99999, "create_time": 1.0, "title": "Old"})
    assert player.now_playing() is None
    assert player._record.read() is None


def test_set_volume_restarts_current_track_at_same_point(player, fake, monkeypatch):
    monkeypatch.setattr(music_player, "_now", lambda: 1000.0)
    player.play("one")
    fake.alive.add(fake.children[0].pid)
    monkeypatch.setattr(music_player, "_now", lambda: 1030.0)
    level, record = player.set_volume(20)
    assert level == 20
    assert record is not None
    restarted = fake.children[-1].args
    assert restarted[restarted.index("-ss") + 1] == "30"
    assert restarted[restarted.index("-volume") + 1] == "20"
    assert len(fake.run_calls) == 1  # no second yt-dlp lookup
    assert player.preferences()["volume"] == 20


def test_set_volume_without_track_only_saves(player, fake):
    level, record = player.set_volume(70)
    assert (level, record) == (70, None)
    assert fake.children == []


def test_ytdlp_failure_and_timeout(player, fake):
    fake.code = 1
    with pytest.raises(RuntimeError, match="boom"):
        player.play("x")
    fake.code = 0
    fake.raise_timeout = True
    with pytest.raises(RuntimeError, match="too long"):
        player.play("x")
    assert fake.children == []


def test_query_validation(player):
    with pytest.raises(ValueError):
        player.play("a" * 400)
    with pytest.raises(ValueError):
        player.play("bad\x07query")


def test_resolve_exe_env_override(tmp_path, monkeypatch):
    exe = tmp_path / "ffplay.exe"
    exe.write_text("")
    monkeypatch.setenv("OPENJARVIS_FFPLAY", str(exe))
    assert music_player.resolve_exe("ffplay") == str(exe)


def test_resolve_exe_missing_gives_hint(monkeypatch):
    monkeypatch.delenv("OPENJARVIS_YTDLP", raising=False)
    monkeypatch.setattr(music_player.shutil, "which", lambda name: None)
    monkeypatch.setattr(music_player, "_known_locations", lambda name: [])
    with pytest.raises(FileNotFoundError, match="pip install yt-dlp"):
        music_player.resolve_exe("yt-dlp")


def test_tools_through_executor(player, fake):
    tools = [
        music.PlayMusicTool(player=player),
        music.StopMusicTool(player=player),
        music.SetMusicVolumeTool(player=player),
    ]
    executor = ToolExecutor(tools)
    played = executor.execute(
        ToolCall(id="1", name="play_background_music", arguments='{"query":"lofi"}')
    )
    assert played.success, played.content
    assert "Rainy Jazz" in played.content
    fake.alive.add(fake.children[0].pid)
    vol = executor.execute(
        ToolCall(id="2", name="set_music_volume", arguments='{"volume": 10}')
    )
    assert vol.success and "10" in vol.content
    fake.alive.add(fake.children[-1].pid)
    stopped = executor.execute(ToolCall(id="3", name="stop_music", arguments="{}"))
    assert stopped.content == "Music stopped."
    again = executor.execute(ToolCall(id="4", name="stop_music", arguments="{}"))
    assert again.content == "Nothing was playing."


def test_play_tool_reports_missing_program(player, monkeypatch):
    def missing(name):
        raise FileNotFoundError(f"{name} was not found.")

    monkeypatch.setattr(music_player, "resolve_exe", missing)
    result = music.PlayMusicTool(player=player).execute(query="x")
    assert result.success is False
    assert "yt-dlp was not found" in result.content


def test_bad_parameters_are_rejected(player):
    assert music.PlayMusicTool(player=player).execute(query=5).success is False
    assert music.SetMusicVolumeTool(player=player).execute(volume=True).success is False
    assert music.SetMusicVolumeTool(player=player).execute().success is False


def test_canonical_capabilities():
    assert DEFAULT_TOOL_CAPABILITIES["play_background_music"] == [
        "network:fetch",
        "code:execute",
    ]
    assert DEFAULT_TOOL_CAPABILITIES["stop_music"] == ["code:execute"]
    assert DEFAULT_TOOL_CAPABILITIES["set_music_volume"] == ["code:execute"]


def test_shutdown_stops_own_player(player, fake):
    player.play("one")
    child = fake.children[0]
    player.shutdown()
    assert child.returncode is not None
    assert player._record.read() is None
