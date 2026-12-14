"""Sources, desktop checks and the reader thread of now_playing, with fakes."""

from __future__ import annotations

import ctypes
import io
import sys
import threading
import time
import types
from datetime import datetime, timedelta, timezone

import pytest

from openjarvis.media import now_playing as np
from openjarvis.media.now_playing import (
    JARVIS_MUSIC_APP,
    CoverCache,
    JarvisMusicSource,
    MediaSession,
    NowPlayingReader,
    PowerShellSource,
    SourceUnavailable,
    WinrtSource,
)


def sess(app="a", title="T", status="playing", **kw):
    kw.setdefault("duration", 100.0)
    return MediaSession(app_id=app, title=title, artist="A", status=status, **kw)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def test_is_browser_and_player_names():
    assert np.is_browser("Chrome.exe") and np.is_browser("308046B0AF4A39CB")
    assert not np.is_browser("Spotify.exe") and not np.is_browser("")
    assert np.player_name(JARVIS_MUSIC_APP) == "Jarvis music"
    assert np.player_name("Spotify.exe") == "Spotify"
    assert np.player_name("Weird.App!Main") == "Weird.App"


def test_with_position_anchors_a_copy():
    moved = np.with_position(sess(), 12.0, 99.0)
    assert (moved.position, moved.updated_at) == (12.0, 99.0)


def test_session_values_convert_and_validate():
    s = np.session_from_values(
        app_id="x",
        title="null",
        artist="  Band ",
        album="Al",
        status=4,
        rate=None,
        playback_type=2,
        position=15.0,
        start=5.0,
        end=65.0,
        updated_at=7.0,
        is_current=True,
    )
    assert (s.title, s.artist, s.status, s.rate) == ("", "Band", "playing", 1.0)
    assert (s.position, s.duration, s.playback_type) == (10.0, 60.0, "video")
    empty = np.session_from_values(
        app_id="x",
        title="",
        artist="",
        album="",
        status=99,
        rate=2,
        playback_type=None,
        position=0,
        start=0,
        end=0,
        updated_at=None,
        is_current=False,
    )
    assert empty.status == "stopped" and empty.position is None
    assert empty.duration is None and empty.playback_type == "unknown"


def test_time_conversions():
    assert np._seconds(None) == 0.0
    assert np._seconds(timedelta(seconds=2.5)) == 2.5
    assert np._seconds(3) == 3.0
    assert np._epoch(datetime(2024, 1, 1, tzinfo=timezone.utc)) == pytest.approx(
        1704067200.0
    )
    assert np._epoch(datetime(1601, 1, 1, tzinfo=timezone.utc)) is None
    assert np._epoch(None) is None


def test_image_types():
    assert np.image_type(b"\xff\xd8\xff") == "image/jpeg"
    assert np.image_type(b"RIFF\0\0\0\0WEBPx") == "image/webp"
    assert np.image_type(b"GIF89a....") == "image/gif"


def test_shrink_cover_returns_the_data_when_pillow_is_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "PIL", None)
    assert np.shrink_cover(b"abc") == (b"abc", "")


def test_watch_rows_convert_epoch_milliseconds():
    row = {
        "app": "firefox",
        "title": "Song",
        "status": 4,
        "pos": 10,
        "end": 200,
        "updated": 1_704_067_200_000,
        "current": 1,
    }
    s = np.parse_watch_row(row)
    assert s.updated_at == pytest.approx(1_704_067_200.0)
    assert s.is_current and s.status == "playing" and s.duration == 200.0
    assert np.parse_watch_row({"updated": 5}).updated_at is None
    assert np.parse_watch_row({}).status == "stopped"


def test_site_is_found_from_window_titles():
    titles = ["Song | YouTube Music - Firefox", "Clip - YouTube", "x_哔哩哔哩_bilibili"]
    find = np.site_from_window_titles
    assert find("Song", titles) == "youtube_music"
    assert find("Clip", titles) == "youtube"
    assert find("x", titles) == "bilibili"
    assert find("Missing", ["Notes"]) == ""
    assert find("Missing", ["YouTube Music"]) == "youtube_music"
    assert find("", titles) == ""


def test_browser_site_uses_window_titles_and_survives_errors(monkeypatch):
    monkeypatch.setattr(np, "window_titles", lambda: ["Song - YouTube"])
    assert np.browser_site("Song") == "youtube"

    def broken():
        raise OSError("no desktop")

    monkeypatch.setattr(np, "window_titles", broken)
    assert np.browser_site("Song") == ""


# ---------------------------------------------------------------------------
# Jarvis music source
# ---------------------------------------------------------------------------


class Player:
    def __init__(self, record=None, broken=False):
        self.record, self.broken, self.reads = record, broken, 0

    def now_playing(self):
        self.reads += 1
        if self.broken:
            raise RuntimeError("down")
        return self.record


def test_music_source_reports_the_track_with_its_position():
    record = {"track": "Lofi", "artist": "Me", "started_at": 100.0, "duration": 90}
    source = JarvisMusicSource(Player(record), clock=lambda: 130.0)
    (s,) = source.read()
    assert (s.app_id, s.title, s.artist, s.source) == (
        JARVIS_MUSIC_APP,
        "Lofi",
        "Me",
        "jarvis",
    )
    assert (s.position, s.duration, s.status) == (30.0, 90.0, "playing")
    source.close()


def test_music_source_is_empty_when_nothing_plays_or_the_player_breaks():
    assert JarvisMusicSource(Player(None)).read() == []
    assert JarvisMusicSource(Player(broken=True)).read() == []


def test_music_source_reads_the_record_at_most_once_a_second():
    player = Player({"title": "A"})
    source = JarvisMusicSource(player)
    source.read()
    source.read()
    assert player.reads == 1


def test_music_source_gets_the_shared_player_when_none_is_given(monkeypatch):
    from openjarvis.media import music_player

    player = Player({"title": "Shared"})
    monkeypatch.setattr(music_player, "get_player", lambda: player)
    (s,) = JarvisMusicSource().read()
    assert s.title == "Shared" and s.duration is None


# ---------------------------------------------------------------------------
# pywinrt source (fake modules)
# ---------------------------------------------------------------------------


class FakeStream:
    def __init__(self, data):
        self.data, self.size, self.closed = data, len(data), False

    async def read_async(self, buffer, size, options):
        return self.data

    def close(self):
        self.closed = True


class FakeThumb:
    def __init__(self, stream=None, error=None):
        self.stream, self.error = stream, error

    async def open_read_async(self):
        if self.error:
            raise self.error
        return self.stream


class FakeSession:
    def __init__(self, app, title="Song", status=4, thumb=None, name_error=False):
        self.source_app_user_model_id = app
        self._props = types.SimpleNamespace(
            title=title, artist="Band", album_title="Album", thumbnail=thumb
        )
        self._status = status

    async def try_get_media_properties_async(self):
        return self._props

    def get_playback_info(self):
        return types.SimpleNamespace(
            playback_status=self._status, playback_rate=1.0, playback_type=1
        )

    def get_timeline_properties(self):
        return types.SimpleNamespace(
            position=timedelta(seconds=30),
            start_time=timedelta(0),
            end_time=timedelta(seconds=200),
            last_updated_time=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )


class FakeManager:
    sessions: list = []
    fail = False

    @classmethod
    async def request_async(cls):
        return cls()

    def get_current_session(self):
        return self.sessions[0] if self.sessions else None

    def get_sessions(self):
        if FakeManager.fail:
            raise OSError("api gone")
        return list(self.sessions)


@pytest.fixture
def winrt(monkeypatch):
    FakeManager.sessions, FakeManager.fail = [], False
    control = types.SimpleNamespace(
        GlobalSystemMediaTransportControlsSessionManager=FakeManager
    )
    streams = types.SimpleNamespace(
        Buffer=lambda size: bytearray(size),
        InputStreamOptions=types.SimpleNamespace(READ_AHEAD=1),
    )
    monkeypatch.setitem(sys.modules, "winrt.windows.media.control", control)
    monkeypatch.setitem(sys.modules, "winrt.windows.storage.streams", streams)
    source = WinrtSource()
    source._covers = CoverCache(ages=(0.0,))
    yield source
    source.close()


def _png():
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (300, 300), (10, 120, 200)).save(out, "PNG")
    return out.getvalue()


def test_winrt_source_reads_sessions_and_marks_the_current_one(winrt):
    FakeManager.sessions = [FakeSession("spotify"), FakeSession("chrome", "Other", 5)]
    first, second = winrt.read()
    assert (first.app_id, first.title, first.artist) == ("spotify", "Song", "Band")
    assert first.playing and first.is_current and not second.is_current
    assert (first.position, first.duration, first.playback_type) == (
        30.0,
        200.0,
        "music",
    )
    assert second.status == "paused"
    assert first.updated_at == pytest.approx(1_704_067_200.0)


def test_winrt_source_attaches_cover_art_once_the_song_has_settled(winrt):
    stream = FakeStream(_png())
    FakeManager.sessions = [FakeSession("spotify", thumb=FakeThumb(stream))]
    assert winrt.read()[0].cover == b""
    s = winrt.read()[0]
    assert s.cover_type == "image/jpeg" and s.cover.startswith(b"\xff\xd8")
    assert stream.closed


@pytest.mark.parametrize(
    "thumb",
    [
        FakeThumb(error=OSError("denied")),
        FakeThumb(FakeStream(b"")),
        FakeThumb(FakeStream(b"not a picture")),
    ],
)
def test_winrt_source_has_no_cover_when_the_picture_cannot_be_used(winrt, thumb):
    FakeManager.sessions = [FakeSession("spotify", thumb=thumb)]
    winrt.read()
    assert winrt.read()[0].cover == b""


def test_winrt_source_keeps_a_readable_unshrunk_picture(winrt, monkeypatch):
    picture = _png()
    monkeypatch.setitem(sys.modules, "PIL", None)
    FakeManager.sessions = [FakeSession("a", thumb=FakeThumb(FakeStream(picture)))]
    winrt.read()
    s = winrt.read()[0]
    assert s.cover_type == "image/png"


def test_winrt_source_failure_becomes_source_unavailable_and_recovers(winrt):
    FakeManager.sessions = [FakeSession("spotify")]
    winrt.read()
    FakeManager.fail = True
    with pytest.raises(SourceUnavailable, match="api gone"):
        winrt.read()
    FakeManager.fail = False
    assert len(winrt.read()) == 1


# ---------------------------------------------------------------------------
# PowerShell watcher source
# ---------------------------------------------------------------------------


class FakeProc:
    pid = 0

    def __init__(self, lines, rc=None):
        self.stdout = iter(lines)
        self.rc, self.terminated = rc, False

    def poll(self):
        return self.rc

    def terminate(self):
        self.terminated, self.rc = True, 1

    def wait(self, timeout=None):
        return self.rc

    def kill(self):
        self.rc = 1


def _watcher(monkeypatch, lines, rc=None):
    proc = FakeProc(lines, rc)
    monkeypatch.setattr(np.subprocess, "Popen", lambda *a, **k: proc)
    source = PowerShellSource()
    source._thread.join(timeout=2)
    return source, proc


def test_powershell_source_serves_the_latest_rows(monkeypatch):
    lines = [
        "garbage\n",
        '[{"app": "firefox", "title": "Old", "status": 4}]\n',
        '{"app": "spotify", "title": "New", "status": 4}\n',
        '[1, {"app": "vlc", "title": "V", "status": 5}]\n',
    ]
    source, _ = _watcher(monkeypatch, lines)
    sessions = source.read()
    assert [s.app_id for s in sessions] == ["vlc"]
    sessions.clear()
    assert len(source.read()) == 1


def test_powershell_source_reads_a_single_object_row(monkeypatch):
    source, _ = _watcher(monkeypatch, ['{"app": "spotify", "title": "New"}\n'])
    assert [s.title for s in source.read()] == ["New"]


def test_powershell_source_is_empty_before_the_first_line(monkeypatch):
    source, _ = _watcher(monkeypatch, [])
    assert source.read() == []


def test_powershell_source_reports_a_stopped_watcher(monkeypatch):
    source, _ = _watcher(monkeypatch, [], rc=1)
    with pytest.raises(SourceUnavailable, match="stopped"):
        source.read()


def test_powershell_source_close_ends_the_process(monkeypatch):
    source, proc = _watcher(monkeypatch, [])
    source.close()
    assert proc.terminated


# ---------------------------------------------------------------------------
# Choosing a source
# ---------------------------------------------------------------------------


@pytest.fixture
def on_windows(monkeypatch):
    monkeypatch.setattr(np, "IS_WINDOWS", True)


def test_open_source_prefers_pywinrt(on_windows, monkeypatch):
    monkeypatch.setattr(np, "WinrtSource", lambda: "winrt")
    assert np.open_windows_source() == "winrt"


def test_open_source_falls_back_to_powershell(on_windows, monkeypatch):
    def missing():
        raise ImportError

    def broken():
        raise RuntimeError("no loop")

    monkeypatch.setattr(np, "PowerShellSource", lambda: "ps")
    for failure in (missing, broken):
        monkeypatch.setattr(np, "WinrtSource", failure)
        assert np.open_windows_source() == "ps"


def test_open_source_is_none_when_nothing_works(on_windows, monkeypatch):
    def fail():
        raise ImportError

    monkeypatch.setattr(np, "WinrtSource", fail)
    monkeypatch.setattr(np, "PowerShellSource", fail)
    assert np.open_windows_source() is None


def test_nothing_is_read_off_windows(monkeypatch):
    monkeypatch.setattr(np, "IS_WINDOWS", False)
    assert np.open_windows_source() is None
    assert not np.foreground_fullscreen()
    assert not np.window_covers_screen(1)
    assert np.window_titles() == []


# ---------------------------------------------------------------------------
# Desktop checks, against a fake user32
# ---------------------------------------------------------------------------


def _user32(
    *,
    cls="Chrome_WidgetWin_1",
    rect=(0, 0, 1920, 1080),
    style=0,
    zoomed=False,
    monitor=(0, 0, 1920, 1080),
    has_rect=True,
    has_monitor=True,
):
    def get_class(hwnd, buf, n):
        buf.value = cls

    def get_rect(hwnd, ref):
        if has_rect:
            r = ref._obj
            r.left, r.top, r.right, r.bottom = rect
        return has_rect

    def monitor_from(hwnd, flags):
        return 7 if has_monitor else 0

    monitor_from.restype = None

    def monitor_info(handle, ref):
        m = ref._obj.rcMonitor
        m.left, m.top, m.right, m.bottom = monitor
        return 1

    return types.SimpleNamespace(
        GetClassNameW=get_class,
        GetWindowRect=get_rect,
        MonitorFromWindow=monitor_from,
        GetMonitorInfoW=monitor_info,
        GetWindowLongW=lambda hwnd, idx: style,
        IsZoomed=lambda hwnd: zoomed,
    )


@pytest.fixture
def desktop(on_windows, monkeypatch):
    def install(user32=None, shell32=None):
        monkeypatch.setattr(
            ctypes,
            "windll",
            types.SimpleNamespace(user32=user32, shell32=shell32),
            raising=False,
        )

    return install


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({}, True),
        ({"cls": "Progman"}, False),
        ({"has_rect": False}, False),
        ({"has_monitor": False}, False),
        ({"rect": (0, 0, 800, 600)}, False),
        ({"style": 0x00C00000}, False),
        ({"zoomed": True}, False),
    ],
)
def test_window_covers_screen(desktop, kwargs, expected):
    desktop(_user32(**kwargs))
    assert np.window_covers_screen(5) is expected


def _shell(state, result=0, raises=None):
    def query(ref):
        if raises:
            raise raises
        ref._obj.value = state
        return result

    return types.SimpleNamespace(SHQueryUserNotificationState=query)


@pytest.mark.parametrize(
    "state, result, raises, expected",
    [
        (3, 0, None, True),
        (2, 0, None, True),
        (4, 0, None, True),
        (5, 0, None, False),
        (3, 1, None, False),
        (3, 0, OSError("x"), False),
    ],
)
def test_windows_own_fullscreen_state(desktop, state, result, raises, expected):
    desktop(None, _shell(state, result, raises))
    assert np._windows_says_fullscreen() is expected


def test_foreground_fullscreen_combines_both_checks(desktop):
    user32 = _user32(rect=(0, 0, 800, 600))
    user32.GetForegroundWindow = lambda: 5
    desktop(user32, _shell(3))
    assert np.foreground_fullscreen()
    desktop(user32, _shell(5))
    assert not np.foreground_fullscreen()
    user32.GetForegroundWindow = lambda: 0
    assert not np.foreground_fullscreen()


def test_window_titles_lists_the_top_windows(on_windows, monkeypatch):
    from openjarvis.platform import windows as win

    shown = [win.Window(1, "First", "A"), win.Window(4, "Last", "B")]
    monkeypatch.setattr(win, "top_windows", lambda: shown)
    assert np.window_titles() == ["First", "Last"]


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------


class ListSource:
    def __init__(self, sessions=(), error=None):
        self.sessions, self.error, self.closed = list(sessions), error, False

    def read(self):
        if self.error:
            raise self.error
        return list(self.sessions)

    def close(self):
        self.closed = True


def _reader(windows=None, music=None, **kw):
    return NowPlayingReader(
        lambda state: None,
        windows_source=windows or (lambda: ListSource()),
        music_source=music or ListSource(),
        fullscreen=kw.pop("fullscreen", lambda: False),
        **kw,
    )


def test_poll_combines_windows_and_jarvis_music():
    play = sess("spotify", position=5.0, updated_at=0.0)
    reader = _reader(windows=lambda: ListSource([play]), clock=lambda: 10.0)
    state = reader.poll_once()
    assert state.available and state.session.app_id == "spotify"
    assert state.position == pytest.approx(15.0)
    assert reader.last is state


def test_poll_ignores_a_failing_music_source():
    reader = _reader(music=ListSource(error=RuntimeError("x")))
    assert reader.poll_once().session is None


def test_fullscreen_state_is_cached_and_survives_errors():
    calls = []

    def check():
        calls.append(1)
        raise RuntimeError("no desktop")

    reader = _reader(fullscreen=check)
    assert reader.poll_once().fullscreen is False
    reader.poll_once()
    assert len(calls) == 1
    full = _reader(fullscreen=lambda: True)
    assert full.poll_once().fullscreen is True


def test_lost_windows_source_is_closed_and_retried_after_a_minute():
    source = ListSource(error=SourceUnavailable("gone"))
    opened = []

    def open_source():
        opened.append(1)
        return source

    reader = _reader(windows=open_source)
    assert reader.poll_once().available is False and source.closed
    reader.poll_once()
    assert len(opened) == 1
    reader._windows_failed_at -= np.RETRY_UNAVAILABLE_SECONDS + 1
    source.error = None
    assert reader.poll_once().available is True
    assert len(opened) == 2


def test_no_windows_source_is_unavailable():
    reader = _reader(windows=lambda: None)
    assert reader.poll_once().available is False


def test_reader_thread_delivers_states_until_stopped():
    seen = []
    got = threading.Event()
    source = ListSource([sess("spotify", position=0.0, updated_at=0.0)])

    def on_state(state):
        seen.append(state)
        got.set()

    reader = NowPlayingReader(
        on_state,
        windows_source=lambda: source,
        music_source=ListSource(),
        interval=0.02,
        fullscreen=lambda: False,
    )
    assert not reader.running
    reader.start()
    reader.start()
    assert got.wait(2) and reader.running
    reader.stop()
    assert not reader.running and source.closed
    assert seen[0].session.app_id == "spotify"


def test_reader_keeps_going_when_the_callback_fails():
    calls = []

    def on_state(state):
        calls.append(1)
        raise RuntimeError("ui gone")

    reader = NowPlayingReader(
        on_state,
        windows_source=lambda: ListSource(),
        music_source=ListSource(),
        interval=0.02,
        fullscreen=lambda: False,
    )
    reader.start()
    deadline = time.monotonic() + 2
    while len(calls) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    reader.stop()
    assert len(calls) >= 3


def test_stop_survives_a_source_that_cannot_close():
    class Stubborn(ListSource):
        def close(self):
            raise OSError("busy")

    reader = _reader(windows=lambda: Stubborn())
    reader.poll_once()
    reader.stop()
    assert reader._windows is None
