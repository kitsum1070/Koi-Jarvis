"""Tests for media_control. Every Windows call is replaced by a fake."""

from __future__ import annotations

import pytest

from openjarvis.core.types import ToolCall
from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
from openjarvis.tools import _desktop_process as proc_util
from openjarvis.tools import media_control as mc
from openjarvis.tools._stubs import ToolExecutor

TRACK = {
    "app": "308046B0AF4A39CB",
    "title": "Song A",
    "artist": "Band",
    "status": "Playing",
}
NEXT = {
    "app": "308046B0AF4A39CB",
    "title": "Song B",
    "artist": "Band",
    "status": "Playing",
}


class FakeAudio:
    def __init__(self, level=40, muted=False):
        self.level, self.muted = level, muted

    def get(self):
        return self.level, self.muted

    def set(self, level=None, muted=None):
        if level is not None:
            self.level = level
        if muted is not None:
            self.muted = muted


class FakeMusic:
    def __init__(self, track=None):
        self.track = track
        self.stopped = False

    def now_playing(self):
        return self.track

    def stop(self):
        self.stopped = True
        self.track = None
        return True


@pytest.fixture(autouse=True)
def _windows(monkeypatch):
    monkeypatch.setattr(proc_util, "IS_WINDOWS", True)


def controller(script=None, music=None, audio=None, keys=None):
    return mc.MediaController(
        session_runner=script or (lambda action: {"sessions": 0}),
        key_presser=(keys.append if keys is not None else lambda a: None),
        audio=audio or FakeAudio(),
        background_music=music or FakeMusic(),
    )


def test_skip_reports_the_new_track():
    c = controller(
        lambda a: {"sessions": 1, "before": TRACK, "after": NEXT, "ok": True}
    )
    ok, text = c.run("next")
    assert ok and "Song B by Band (Firefox)" in text


def test_status_reads_the_track():
    c = controller(lambda a: {"sessions": 1, "before": TRACK, "ok": True})
    assert c.run("status") == (True, "Playing now: Song A by Band (Firefox).")


def test_nothing_playing_is_said_plainly():
    ok, text = controller().run("pause")
    assert not ok and "Nothing is playing" in text


def test_player_refusal_is_reported():
    c = controller(lambda a: {"sessions": 1, "before": TRACK, "ok": False})
    ok, text = c.run("next")
    assert not ok and "did not accept" in text


def test_background_music_is_stopped_by_pause():
    music = FakeMusic({"title": "lofi beats"})
    ok, text = controller(music=music).run("pause")
    assert ok and music.stopped and "lofi beats" in text


def test_falls_back_to_media_keys():
    keys = []

    def broken(action):
        raise mc.MediaError("no WinRT")

    ok, text = controller(broken, keys=keys).run("next")
    assert ok and keys == ["next"] and "cannot confirm" in text


@pytest.mark.parametrize(
    "action, level, start, expected",
    [
        ("set_volume", 30, 50, 30),
        ("volume_up", None, 95, 100),
        ("volume_down", 5, 40, 35),
    ],
)
def test_volume(action, level, start, expected):
    audio = FakeAudio(start)
    ok, text = controller(audio=audio).run(action, level)
    assert ok and audio.level == expected and f"set to {expected}" in text


def test_set_volume_unmutes_and_mute_works():
    audio = FakeAudio(20, muted=True)
    c = controller(audio=audio)
    c.run("set_volume", 25)
    assert audio.muted is False
    c.run("mute")
    assert audio.muted is True


def test_unknown_action():
    ok, text = controller().run("explode")
    assert not ok and "Unknown action" in text


@pytest.mark.parametrize(
    "app_id, name",
    [
        ("Spotify.exe", "Spotify"),
        ("Chrome._crx_cinhimbnkkaeohfgghhklpknlkffjgod", "YouTube Music"),
        ("MSEdge", "Edge"),
        ("308046B0AF4A39CB", "Firefox"),
        ("weird.app!App", ""),
    ],
)
def test_app_name(app_id, name):
    assert mc.app_name(app_id) == name


def test_tool_runs_through_executor_with_capability():
    tool = mc.MediaControlTool(
        controller(lambda a: {"sessions": 1, "before": TRACK, "ok": True})
    )
    result = ToolExecutor([tool]).execute(
        ToolCall(id="1", name="media_control", arguments='{"action": "status"}')
    )
    assert result.success and "Song A" in result.content
    assert DEFAULT_TOOL_CAPABILITIES["media_control"] == ["code:execute"]


def test_script_only_takes_known_actions():
    with pytest.raises(ValueError):
        mc.run_session_script("next'; Remove-Item x; '")
