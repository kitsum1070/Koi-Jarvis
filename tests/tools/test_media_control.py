"""Tests for media_control. Every Windows call is replaced by a fake."""

from __future__ import annotations

import base64
import ctypes
import subprocess
import types

import pytest

from openjarvis.core.types import ToolCall
from openjarvis.platform import processes as proc_util
from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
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
    def __init__(self, level=40, muted=False, error=None):
        self.level, self.muted, self.error = level, muted, error

    def get(self):
        if self.error:
            raise self.error
        return self.level, self.muted

    def set(self, level=None, muted=None):
        if level is not None:
            self.level = level
        if muted is not None:
            self.muted = muted


class FakeMusic:
    def __init__(self, track=None, broken=False):
        self.track = track
        self.broken = broken
        self.stopped = False

    def now_playing(self):
        if self.broken:
            raise RuntimeError("no music tool")
        return self.track

    def stop(self):
        self.stopped = True
        self.track = None
        return True


@pytest.fixture(autouse=True)
def _windows(monkeypatch):
    monkeypatch.setattr(proc_util, "IS_WINDOWS", True)


def controller(script=None, music=None, audio=None, keys=None):
    def press(action):
        if isinstance(keys, Exception):
            raise keys
        if keys is not None:
            keys.append(action)

    return mc.MediaController(
        session_runner=script or (lambda action: {"sessions": 0}),
        key_presser=press,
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


PAUSED = {
    "app": "308046B0AF4A39CB",
    "title": "Song A",
    "artist": "",
    "status": "Paused",
}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_app_name_uses_exe_names_and_handles_empty():
    assert mc.app_name("C:\\Apps\\Foobar.exe") == "Foobar"
    assert mc.app_name("") == ""
    assert mc.app_name(None) == ""


def test_describe_track_leaves_out_what_is_unknown():
    assert mc.describe_track(None) == ""
    assert mc.describe_track({}) == ""
    assert mc.describe_track({"artist": "Band"}) == "an untitled track by Band"
    assert mc.describe_track({"title": " Song ", "app": "vlc"}) == "Song (VLC)"


@pytest.mark.parametrize(
    "action, data, ok, expected",
    [
        ("status", {"before": PAUSED}, True, "Nothing is playing. Last paused: Song A"),
        ("status", {"before": TRACK}, True, "Playing now: Song A by Band (Firefox)."),
        ("pause", {"before": TRACK, "ok": False}, False, "Firefox did not accept"),
        ("pause", {"before": {"title": "X"}}, False, "The player did not accept"),
        ("next", {"before": TRACK, "after": NEXT, "ok": True}, True, "Skipped to the"),
        ("previous", {"before": TRACK, "after": NEXT, "ok": True}, True, "previous"),
        ("previous", {"before": TRACK, "ok": True}, True, "Went back."),
        ("next", {"before": TRACK, "ok": True}, True, "still shows Song A"),
        ("pause", {"before": TRACK, "after": PAUSED, "ok": True}, True, "Paused"),
        ("stop", {"before": TRACK, "ok": True}, True, "Paused"),
        ("toggle", {"before": TRACK, "after": PAUSED, "ok": True}, True, "Paused"),
        ("toggle", {"before": PAUSED, "after": TRACK, "ok": True}, True, "Playing"),
        ("play", {"before": PAUSED, "ok": True}, True, "Sent 'play' to Song A"),
    ],
)
def test_summarise_session_result(action, data, ok, expected):
    got_ok, text = mc.summarise_session_result(action, data)
    assert got_ok is ok and expected in text


def test_summarise_without_a_session_says_nothing_is_open():
    ok, text = mc.summarise_session_result("play", {})
    assert not ok and "Nothing is playing" in text


@pytest.mark.parametrize(
    "action, current, level, expected",
    [
        ("set_volume", 10, 55.6, 56),
        ("set_volume", 10, 500, 100),
        ("set_volume", 10, -4, 0),
        ("set_volume", 10, "30", 30),
        ("volume_up", 50, None, 60),
        ("volume_up", 50, True, 60),
        ("volume_up", 50, "junk", 60),
        ("volume_down", 5, None, 0),
        ("volume_down", 50, -20, 30),
        ("volume_up", 50, 0, 51),
        ("mute", 42, None, 42),
    ],
)
def test_volume_target(action, current, level, expected):
    assert mc.volume_target(action, current, level) == expected


@pytest.mark.parametrize("level", [None, True, "loud", object()])
def test_set_volume_needs_a_number(level):
    with pytest.raises(mc.MediaError):
        mc.volume_target("set_volume", 10, level)


# ---------------------------------------------------------------------------
# PowerShell session script
# ---------------------------------------------------------------------------


def _fake_run(monkeypatch, stdout=b"", stderr=b"", code=0):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return types.SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(mc.subprocess, "run", run)
    return calls


def test_session_script_sends_the_action_and_parses_the_last_line(monkeypatch):
    calls = _fake_run(monkeypatch, stdout=b'noise\n{"ok": true, "before": null}\n')
    assert mc.run_session_script("next") == {"ok": True, "before": None}
    cmd, kwargs = calls[0]
    script = base64.b64decode(cmd[-1]).decode("utf-16-le")
    assert cmd[0] == "powershell.exe" and "__ACTION__" not in script
    assert "next" in script
    assert kwargs["timeout"] == mc._SCRIPT_TIMEOUT


def test_session_script_failure_uses_the_first_error_line(monkeypatch):
    _fake_run(monkeypatch, stderr=b"boom\nmore", code=1)
    with pytest.raises(mc.MediaError, match="boom"):
        mc.run_session_script("play")


def test_session_script_without_output_is_an_error(monkeypatch):
    _fake_run(monkeypatch, stdout=b"  ")
    with pytest.raises(mc.MediaError, match="failed"):
        mc.run_session_script("play")


def test_session_script_rejects_non_object_json(monkeypatch):
    _fake_run(monkeypatch, stdout=b"[1, 2]")
    with pytest.raises(mc.MediaError, match="unexpected"):
        mc.run_session_script("play")


def test_unparseable_session_output_falls_back_to_media_keys(monkeypatch):
    _fake_run(monkeypatch, stdout=b"not json")
    keys = []
    c = mc.MediaController(
        key_presser=keys.append, audio=FakeAudio(), background_music=FakeMusic()
    )
    ok, text = c.run("pause")
    assert ok and keys == ["pause"] and "media key" in text


def test_a_timed_out_script_falls_back_to_media_keys(monkeypatch):
    def run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 15)

    monkeypatch.setattr(mc.subprocess, "run", run)
    keys = []
    c = mc.MediaController(
        key_presser=keys.append, audio=FakeAudio(), background_music=FakeMusic()
    )
    assert c.run("next")[0] and keys == ["next"]


def test_press_media_key_sends_key_down_and_up(monkeypatch):
    events = []

    class User32:
        def keybd_event(self, *args):
            events.append(args)

    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: User32(), raising=False)
    mc.press_media_key("next")
    assert events == [(0xB0, 0, 0x0001, 0), (0xB0, 0, 0x0003, 0)]


# ---------------------------------------------------------------------------
# Core Audio, driven through a fake COM object table
# ---------------------------------------------------------------------------

WINFUNC = ctypes.CFUNCTYPE


class FakeCom:
    """COM objects built from ctypes callbacks, laid out like real vtables."""

    def __init__(self, level=0.4, muted=False, fail=None):
        self.level, self.muted, self.fail = level, muted, fail
        self.released = 0
        self._keep = []
        self.volume_obj = self._object(
            {
                2: WINFUNC(ctypes.c_ulong, ctypes.c_void_p)(self._release),
                7: WINFUNC(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p
                )(self._set_level),
                9: WINFUNC(
                    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float)
                )(self._get_level),
                14: WINFUNC(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p
                )(self._set_mute),
                15: WINFUNC(
                    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)
                )(self._get_mute),
            }
        )
        self.device_obj = self._object(
            {
                2: WINFUNC(ctypes.c_ulong, ctypes.c_void_p)(self._release),
                3: WINFUNC(
                    ctypes.c_long,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.c_ulong,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p),
                )(self._activate),
            }
        )
        self.enumerator_obj = self._object(
            {
                2: WINFUNC(ctypes.c_ulong, ctypes.c_void_p)(self._release),
                4: WINFUNC(
                    ctypes.c_long,
                    ctypes.c_void_p,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.POINTER(ctypes.c_void_p),
                )(self._default),
            }
        )

    def _object(self, methods):
        table = (ctypes.c_void_p * 24)()
        for index, fn in methods.items():
            table[index] = ctypes.cast(fn, ctypes.c_void_p).value
        holder = ctypes.c_void_p(ctypes.addressof(table))
        self._keep += [table, holder, *methods.values()]
        return holder

    def _failing(self, step):
        return -2147024809 if self.fail == step else 0

    def _release(self, this):
        self.released += 1
        return 0

    def _default(self, this, flow, role, out):
        out[0] = ctypes.addressof(self.device_obj)
        return self._failing("device")

    def _activate(self, this, iid, ctx, params, out):
        out[0] = ctypes.addressof(self.volume_obj)
        return self._failing("volume")

    def _get_level(self, this, out):
        out[0] = self.level
        return self._failing("read")

    def _get_mute(self, this, out):
        out[0] = int(self.muted)
        return 0

    def _set_level(self, this, value, ctx):
        self.level = value
        return self._failing("write")

    def _set_mute(self, this, value, ctx):
        self.muted = bool(value)
        return 0

    def ole32(self):
        com = self

        def co_create(clsid, outer, context, iid, out):
            if com.fail == "enumerator":
                return -2147221164
            out._obj.value = ctypes.addressof(com.enumerator_obj)
            return 0

        return types.SimpleNamespace(
            CoInitializeEx=_attrs(lambda *a: 1),
            CoCreateInstance=_attrs(co_create),
        )


def _attrs(fn):
    fn.argtypes = None
    fn.restype = None
    return fn


@pytest.fixture
def com(monkeypatch):
    fake = FakeCom()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: fake.ole32(), raising=False)
    if not hasattr(ctypes, "WINFUNCTYPE"):
        monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    return fake


def test_core_audio_reads_volume_and_mute(com):
    com.level, com.muted = 0.37, True
    assert mc._CoreAudio().get() == (37, True)
    assert com.released == 3


def test_core_audio_sets_volume_and_mute(com):
    audio = mc._CoreAudio()
    audio.set(level=150)
    assert com.level == pytest.approx(1.0)
    audio.set(level=25, muted=True)
    assert com.level == pytest.approx(0.25) and com.muted is True
    audio.set(muted=False)
    assert com.muted is False and com.level == pytest.approx(0.25)


@pytest.mark.parametrize(
    "step, message",
    [
        ("enumerator", "open the audio devices"),
        ("device", "find the speakers"),
        ("volume", "open the volume control"),
        ("read", "read the volume"),
    ],
)
def test_core_audio_errors_name_the_step(com, step, message):
    com.fail = step
    with pytest.raises(mc.MediaError, match=message):
        mc._CoreAudio().get()


def test_core_audio_write_failure_is_reported(com):
    com.fail = "write"
    with pytest.raises(mc.MediaError, match="set the volume"):
        mc._CoreAudio().set(level=10)


def test_controller_builds_core_audio_on_first_use(monkeypatch):
    monkeypatch.setattr(mc, "_CoreAudio", lambda: FakeAudio(70))
    c = mc.MediaController(session_runner=lambda a: {})
    assert c.audio is c.audio
    assert c.run("volume_down", 20) == (True, "PC volume set to 50 (was 70).")


# ---------------------------------------------------------------------------
# Controller behaviour
# ---------------------------------------------------------------------------


def test_not_on_windows(monkeypatch):
    monkeypatch.setattr(proc_util, "IS_WINDOWS", False)
    ok, text = controller().run("pause")
    assert not ok and "only works on Windows" in text


def test_mute_and_unmute_messages():
    audio = FakeAudio(30)
    c = controller(audio=audio)
    assert c.run("mute") == (True, "The PC is muted.")
    assert audio.muted
    assert c.run("unmute") == (True, "The PC is unmuted (volume 30).")
    assert not audio.muted


def test_volume_change_while_muted_says_it_unmuted():
    audio = FakeAudio(20, muted=True)
    ok, text = controller(audio=audio).run("volume_up", 5)
    assert ok and text == "PC volume set to 25 (was 20) and unmuted."
    assert audio.muted is False


def test_volume_to_zero_keeps_the_mute():
    audio = FakeAudio(20, muted=True)
    ok, text = controller(audio=audio).run("set_volume", 0)
    assert ok and audio.muted is True and "unmuted" not in text


def test_volume_errors_become_results():
    ok, text = controller(audio=FakeAudio(error=mc.MediaError("nope"))).run("mute")
    assert (ok, text) == (False, "nope")
    ok, text = controller(audio=FakeAudio(error=OSError("no device"))).run("mute")
    assert not ok and "no device" in text
    ok, text = controller().run("set_volume")
    assert not ok and "Say which volume" in text


def test_background_music_cannot_skip():
    music = FakeMusic({"title": "lofi"})
    ok, text = controller(music=music).run("next")
    assert ok and "cannot skip" in text and not music.stopped


def test_status_mentions_background_music_and_the_pc_player():
    music = FakeMusic({"title": "lofi"})
    c = controller(lambda a: {"before": TRACK, "ok": True}, music=music)
    ok, text = c.run("status")
    assert ok and "background music is playing: lofi" in text and "Song A" in text


def test_status_with_only_background_music():
    music = FakeMusic({"title": "lofi"})
    ok, text = controller(music=music).run("status")
    assert ok and text == "Jarvis's background music is playing: lofi."


def test_background_music_without_a_title_still_stops():
    music = FakeMusic({"track": "x"})
    ok, text = controller(music=music).run("stop")
    assert ok and "the background music" in text


def test_unavailable_music_tool_is_ignored():
    c = controller(
        lambda a: {"before": TRACK, "after": NEXT, "ok": True},
        music=FakeMusic(broken=True),
    )
    ok, text = c.run("next")
    assert ok and "Song B" in text


def test_status_fallback_when_the_session_api_fails():
    def broken(action):
        raise OSError("no powershell")

    ok, text = controller(broken).run("status")
    assert not ok and "Could not read" in text
    music = FakeMusic({"title": "lofi"})
    ok, text = controller(broken, music=music).run("status")
    assert ok and "lofi" in text


def test_media_key_failure_is_reported():
    def broken(action):
        raise mc.MediaError("x")

    ok, text = controller(broken, keys=OSError("blocked")).run("play")
    assert not ok and "blocked" in text


def test_music_player_is_fetched_lazily(monkeypatch):
    from openjarvis.media import music_player

    player = FakeMusic({"title": "lofi"})
    monkeypatch.setattr(music_player, "get_player", lambda: player)
    c = mc.MediaController(session_runner=lambda a: {})
    assert c.music is player
    assert c.run("pause")[1].startswith("Stopped Jarvis's background music")


def test_shared_controller_is_created_once(monkeypatch):
    monkeypatch.setattr(mc, "_CONTROLLER", None)
    first = mc.get_controller()
    assert mc.get_controller() is first
    assert mc.MediaControlTool().controller is first


def test_tool_execute_and_spec():
    tool = mc.MediaControlTool(controller(audio=FakeAudio(30)))
    result = tool.execute(action=" MUTE ")
    assert result.success and result.content == "The PC is muted."
    bad = tool.execute()
    assert not bad.success and "Unknown action" in bad.content
    spec = tool.spec
    assert spec.name == "media_control"
    assert spec.parameters["properties"]["action"]["enum"] == list(mc.ACTIONS)
