"""Tests for the background music player and tools.

No test starts yt-dlp or ffplay: the module's ``subprocess`` is replaced by a
fake and executable lookup is stubbed, so nothing can play audio.
"""

from __future__ import annotations

import json
import re
import shutil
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
    monkeypatch.setattr(music_player, "stream_answers", lambda url: True)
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
    assert "seek_point" not in args[-1]
    assert args[-3:-1] == ["-f", "lavfi"]
    assert args[-1].startswith("amovie=filename=https\\\\://a,dynaudnorm=")
    seek = music_player.build_ffplay_args("https://a", -5, 42.7)
    assert ":seek_point=42," in seek[-1]
    assert seek[seek.index("-volume") + 1] == "0"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs FFmpeg")
def test_levelling_keeps_a_track_to_its_end(tmp_path):
    song = tmp_path / "it's [a], b;c.wav"
    make = ["-f", "lavfi", "-i", "sine=duration=6", "-af", "volume=0.1", str(song)]
    real_subprocess.run(["ffmpeg", "-v", "error", *make], check=True)
    source = music_player.build_ffplay_args(song.as_posix(), 50, 2)[-1]
    read = ["ffmpeg", "-f", "lavfi", "-i", source, "-af", "volumedetect"]
    said = real_subprocess.run(
        [*read, "-f", "null", "-"], capture_output=True, text=True, check=True
    ).stderr
    # Four seconds are left of the song, and half a second is added after it.
    # FFmpeg versions differ by a few hundredths in the time they report.
    played = re.findall(r"time=00:00:(\d+\.\d+)", said)[-1]
    assert float(played) == pytest.approx(4.5, abs=0.1)
    assert float(re.search(r"max_volume: (-?[\d.]+)", said)[1]) > -27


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
    assert "//stream.example/audio,dynaudnorm" in child.args[-1]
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
    assert ":seek_point=30," in restarted[-1]
    assert restarted[restarted.index("-volume") + 1] == "20"
    assert len(fake.run_calls) == 1  # no second yt-dlp lookup
    assert player.preferences()["volume"] == 20


def test_moving_the_slider_restarts_nothing_until_it_rests(player, fake):
    player.play("one")
    fake.alive.add(fake.children[0].pid)
    for level in (40, 30, 20):
        player.set_volume(level, moving=True)
    assert len(fake.children) == 1
    assert player.preferences()["volume"] == 50
    player.set_volume(20)
    player.set_volume(20)
    assert len(fake.children) == 2


@pytest.fixture
def mixer(monkeypatch, tmp_path):
    """A PC where a player's volume can be changed as it plays."""
    levels = {}
    ffplay = tmp_path / "bin" / "ffplay.exe"
    ffplay.parent.mkdir()
    ffplay.write_bytes(b"x" * 10)
    monkeypatch.setattr(music_player, "_WHOLE_FFPLAY", 10)
    monkeypatch.setattr(music_player.sys, "platform", "win32")
    monkeypatch.setattr(music_player, "resolve_exe", lambda name: str(ffplay))
    monkeypatch.setattr(music_player.app_volume, "output_device", lambda: "speakers")

    def set_app_volume(pid, level):
        levels.setdefault(pid, []).append(level)
        return True

    monkeypatch.setattr(music_player.app_volume, "set_app_volume", set_app_volume)
    return levels


def test_volume_changes_as_it_plays(player, fake, mixer):
    player.play("one")
    child = fake.children[0]
    fake.alive.add(child.pid)
    assert child.args[0] == str(player.state_dir / "koi-ffplay.exe")
    assert child.args[child.args.index("-volume") + 1] == "100"
    for level in (60, 80):
        player.set_volume(level, moving=True)
    assert mixer[child.pid][-1] == 80
    assert player.preferences()["volume"] == 50
    level, record = player.set_volume(85)
    assert (level, record["volume"], mixer[child.pid][-1]) == (85, 85, 85)
    assert player.preferences()["volume"] == 85
    assert len(fake.children) == 1
    child.returncode = 0


def test_small_ffplay_needs_its_libraries_so_it_keeps_its_name(
    player, fake, mixer, monkeypatch
):
    monkeypatch.setattr(music_player, "_WHOLE_FFPLAY", 11)
    player.play("one")
    args = fake.children[0].args
    assert args[0].endswith("bin\\ffplay.exe") or args[0].endswith("bin/ffplay.exe")
    assert args[args.index("-volume") + 1] == "50"


def test_a_new_output_device_gets_the_volume_too(player, fake, mixer, monkeypatch):
    devices = iter(["speakers", "speakers", "headphones", "headphones"])
    child = _FakeChild([])

    def device():
        name = next(devices, None)
        if name is None:
            child.returncode = 0
        return name or "headphones"

    clock = iter(range(0, 100, 2))
    monkeypatch.setattr(music_player.app_volume, "output_device", device)
    monkeypatch.setattr(
        music_player,
        "time",
        SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda s: None),
    )
    player.save_preferences(volume=35)
    player._keep_level(child)
    assert mixer[child.pid] == [35, 35]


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


# -- choosing, pausing and skipping ------------------------------------------


def _found(title="晴天", page="https://www.youtube.com/watch?v=one", **more):
    details = {"title": title, "webpage_url": page, "duration": 200, **more}
    # yt-dlp prints a Chinese title without its Chinese on Windows.
    return f"  \n{json.dumps(details)}\nhttps://stream.example/audio\n"


def test_chinese_title_comes_from_the_details(player, fake):
    fake.stdout = _found()
    assert player.play("jay chou")["title"] == "晴天"
    fake.stdout = _found("lofi radio 2026-12-23 15:10", is_live=True)
    assert player.play("lofi")["title"] == "lofi radio"


def test_pause_and_resume_at_the_same_place(player, fake, monkeypatch):
    monkeypatch.setattr(music_player, "_now", lambda: 1000.0)
    fake.stdout = _found()
    player.play("one")
    fake.alive.add(fake.children[0].pid)
    monkeypatch.setattr(music_player, "_now", lambda: 1062.0)
    assert player.pause() is True
    assert player.now_playing() is None
    assert player.status()["state"] == "paused"

    # A new process, such as Jarvis after a restart, still knows the place.
    again = music_player.MusicPlayer(state_dir=player.state_dir)
    again.set_volume(15)
    again.resume()
    args = fake.children[-1].args
    assert ":seek_point=60," in args[-1]
    assert args[args.index("-volume") + 1] == "15"
    assert len(fake.run_calls) == 1


@pytest.mark.parametrize("carry_on", ["resume", "skip"])
def test_the_volume_shown_is_the_one_playing(player, fake, carry_on):
    fake.stdout = _found()
    player.play("jazz", 32)
    assert player.preferences()["volume"] == 32
    fake.alive.add(fake.children[0].pid)
    player.pause()
    player.save_preferences(volume=100)
    assert getattr(player, carry_on)()["volume"] == 100
    args = fake.children[-1].args
    assert args[args.index("-volume") + 1] == "100"


def test_resume_finds_an_old_stream_again(player, fake, monkeypatch):
    monkeypatch.setattr(music_player, "_now", lambda: 1000.0)
    fake.stdout = _found()
    player.play("one")
    fake.alive.add(fake.children[0].pid)
    monkeypatch.setattr(music_player, "_now", lambda: 1062.0)
    player.pause()
    monkeypatch.setattr(music_player, "_now", lambda: 90_000.0)
    player.resume()
    assert fake.run_calls[-1][0][-1] == "https://www.youtube.com/watch?v=one"
    args = fake.children[-1].args
    assert ":seek_point=60," in args[-1]


def test_a_refused_audio_link_is_looked_up_again(player, fake, monkeypatch):
    fake.stdout = _found()
    answers = iter([False, True])
    monkeypatch.setattr(music_player, "stream_answers", lambda url: next(answers))
    player.play("one")
    assert (len(fake.run_calls), len(fake.children)) == (2, 1)

    monkeypatch.setattr(music_player, "stream_answers", lambda url: False)
    with pytest.raises(RuntimeError) as refused:
        player.play("two")
    assert "will not play" in music_player.plain_problem(refused.value)
    assert len(fake.children) == 1


def test_last_track_can_be_played_again(player, fake):
    fake.stdout = _found()
    player.play("one")
    player.stop()
    now = player.status()
    assert (now["state"], now["track"]["title"]) == ("stopped", "晴天")
    player.resume()
    assert fake.run_calls[-1][0][-1] == "https://www.youtube.com/watch?v=one"
    assert "seek_point" not in fake.children[-1].args[-1]


def test_skip_goes_through_the_matches(player, fake):
    fake.stdout = _found()
    player.play("jazz", index=3, page="https://www.youtube.com/watch?v=three")
    assert fake.run_calls[-1][0][-1] == "https://www.youtube.com/watch?v=three"
    record = player.skip()
    assert fake.run_calls[-1][0][-1] == "ytsearch4:jazz"
    assert record["index"] == 4
    player.play("https://www.youtube.com/watch?v=one")
    with pytest.raises(ValueError):
        player.skip()


def test_skip_passes_over_a_video_that_will_not_play(player, fake, monkeypatch):
    fake.stdout = _found()
    player.play("jazz")
    find = player._find_stream

    def first_is_gone(query, index=1):
        if index == 2:
            raise RuntimeError("ERROR: [youtube] x: This video is unavailable")
        return find(query, index)

    monkeypatch.setattr(player, "_find_stream", first_is_gone)
    assert player.skip()["index"] == 3


def test_a_newer_request_or_a_stop_wins_over_a_slow_search(player, monkeypatch, fake):
    def slow(query, index=1):
        assert player.status()["finding"] == query
        after()
        return "Slow", "https://stream.example/slow", {}

    monkeypatch.setattr(player, "_find_stream", slow)
    after = player.stop
    with pytest.raises(music_player.Superseded):
        player.play("one")
    assert fake.children == []
    assert player.status()["finding"] == ""


def test_search_lists_matches(player, fake):
    fake.stdout = "\n".join(
        json.dumps(row)
        for row in (
            {
                "title": "雨天爵士",
                "channel": "Café",
                "duration": 61,
                "url": "https://y/1",
            },
            {"title": "Radio", "url": "https://y/2", "live_status": "is_live"},
            {"title": None, "url": "https://y/3"},
        )
    )
    assert player.search("rain") == [
        {
            "title": "雨天爵士",
            "channel": "Café",
            "duration": 61,
            "url": "https://y/1",
            "live": False,
        },
        {
            "title": "Radio",
            "channel": "",
            "duration": None,
            "url": "https://y/2",
            "live": True,
        },
    ]
    assert fake.children == []


def test_saved_music_always_has_the_usual(player):
    assert player.preferences()["saved"] == [
        {"name": music_player.DEFAULT_QUERY, "query": music_player.DEFAULT_QUERY}
    ]
    jazz = {"name": "Jazz", "query": "rainy jazz"}
    player.save_preferences(saved=[jazz, jazz, {"name": "no query"}])
    prefs = player.save_preferences(default_query="cafe piano")
    assert [s["query"] for s in prefs["saved"]] == [
        "cafe piano",
        music_player.DEFAULT_QUERY,
        "rainy jazz",
    ]


@pytest.mark.parametrize(
    ("raised", "said"),
    [
        (music_player.NothingFound("x"), "Nothing more"),
        (RuntimeError("ERROR: [youtube] a: Video unavailable"), "will not play"),
        (RuntimeError("Unable to download API page: getaddrinfo"), "internet"),
        (FileNotFoundError("ffplay was not found."), "ffplay"),
    ],
)
def test_problems_are_in_plain_words(raised, said):
    assert said in music_player.plain_problem(raised)
