"""Reads what is playing on this PC, and where it is in the song.

Sources:

* Windows media sessions, the same list the volume flyout shows (browser
  tabs, Spotify, the Media Player app and so on). Read in process through
  pywinrt (the ``lyrics`` extra); when that is missing, a long lived
  PowerShell prints the sessions as JSON lines instead.
* Jarvis's own background music (``play_background_music``), which has no
  media session. Its position comes from the time it started.

A player reports its position only now and then (Firefox about every 50
seconds), together with the time of that report, so the position at any
moment is extrapolated from that anchor (``position_now``). One anchor
predicts the next report to within a hundredth of a second.

The reader runs in its own thread, so a busy server event loop never delays
it. Everything that decides something (which session counts, when a song
changed) is a plain class that tests can drive with made up sessions.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

POLL_SECONDS = 0.25
#: A newly playing session must play this long before it takes over.
TAKEOVER_SECONDS = 1.0
#: Title, artist or length must stay the same this long before a song counts as new.
SETTLE_SECONDS = 0.6
#: A length change bigger than this means another song (or another version).
LENGTH_CHANGE_SECONDS = 1.0
#: Jarvis's music record is read at most this often.
MUSIC_READ_SECONDS = 1.0
#: How often the foreground window is checked for full screen.
FULLSCREEN_CHECK_SECONDS = 1.0
#: After the media session API failed, it is tried again this often.
RETRY_UNAVAILABLE_SECONDS = 60.0
#: A song's cover art is read this long after its title, artist and album stop
#: changing, and again later: browsers often send the picture after the title.
COVER_READ_AGES = (0.5, 3.0, 8.0)
#: Cover art is scaled down to fit this square (when Pillow is installed).
COVER_SIZE = 256

_STATUS = {
    0: "closed",
    1: "opened",
    2: "changing",
    3: "stopped",
    4: "playing",
    5: "paused",
}
_TYPES = {0: "unknown", 1: "music", 2: "video", 3: "image"}

_BROWSERS = (
    "308046b0af4a39cb",
    "firefox",
    "chrome",
    "msedge",
    "brave",
    "opera",
    "vivaldi",
)

JARVIS_MUSIC_APP = "openjarvis.music"


@dataclass(frozen=True)
class MediaSession:
    """One player as the source reported it, at the moment it was read."""

    app_id: str
    title: str = ""
    artist: str = ""
    album: str = ""
    status: str = "stopped"
    rate: float = 1.0
    #: Position in seconds at ``updated_at`` (the player's last report).
    position: Optional[float] = None
    duration: Optional[float] = None
    #: Wall clock time of the player's last position report.
    updated_at: Optional[float] = None
    playback_type: str = "unknown"
    #: Windows' own idea of the current session.
    is_current: bool = False
    source: str = "windows"
    #: The player's cover art for this song (PNG or JPEG bytes), when it gives one.
    cover: bytes = field(default=b"", compare=False, repr=False)
    cover_type: str = field(default="", compare=False, repr=False)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.app_id}"

    @property
    def playing(self) -> bool:
        return self.status == "playing"


def position_now(session: MediaSession, now: float) -> Optional[float]:
    """Where the player is now: the last report, moved on by the time since it."""
    if session.position is None:
        return None
    if not session.playing or session.updated_at is None:
        return session.position
    rate = session.rate if session.rate and session.rate > 0 else 1.0
    return session.position + max(0.0, now - session.updated_at) * rate


def is_browser(app_id: str) -> bool:
    low = (app_id or "").lower()
    return any(name in low for name in _BROWSERS)


def player_name(app_id: str) -> str:
    if app_id == JARVIS_MUSIC_APP:
        return "Jarvis music"
    try:
        from openjarvis.tools.media_control import app_name

        return app_name(app_id) or app_id.split("!")[0]
    except Exception:  # noqa: BLE001 - a name is only for show
        return app_id


# ---------------------------------------------------------------------------
# Choosing the session that counts
# ---------------------------------------------------------------------------


class SessionChooser:
    """Picks the one session lyrics follow.

    The playing one; with several, the one that started playing most
    recently, after it has played for ``TAKEOVER_SECONDS``. A tie goes to
    Windows' current session. A paused current session stays chosen until
    another one has played for the takeover time, so a short pause never
    loses the lyrics. ``pin`` (part of an app id) limits the choice to one
    player, which the silent test player uses.
    """

    def __init__(self, takeover: float = TAKEOVER_SECONDS) -> None:
        self.takeover = takeover
        self.pin = ""
        self._current: Optional[str] = None
        self._playing_since: dict[str, float] = {}

    def choose(
        self, sessions: list[MediaSession], now: float
    ) -> Optional[MediaSession]:
        pin = self.pin.lower()
        if pin:
            sessions = [s for s in sessions if pin in s.app_id.lower()]
        by_key = {s.key: s for s in sessions}
        for key in list(self._playing_since):
            s = by_key.get(key)
            if s is None or not s.playing:
                del self._playing_since[key]
        for s in sessions:
            if s.playing:
                self._playing_since.setdefault(s.key, now)

        current = by_key.get(self._current or "")
        playing = [s for s in sessions if s.playing]

        def started(s: MediaSession) -> float:
            return self._playing_since.get(s.key, now)

        def order(s: MediaSession) -> tuple[float, int]:
            return (started(s), 1 if s.is_current else 0)

        if current is None:
            pick = max(playing, key=order) if playing else None
        else:
            settled = [
                s
                for s in playing
                if s.key != current.key and now - started(s) >= self.takeover
            ]
            if current.playing:
                newer = [s for s in settled if started(s) > started(current)]
                pick = max(newer, key=order) if newer else current
            else:
                pick = max(settled, key=order) if settled else current
        self._current = pick.key if pick else None
        return pick


# ---------------------------------------------------------------------------
# Song changes
# ---------------------------------------------------------------------------


def _identity(s: MediaSession) -> tuple[str, str, str]:
    return (s.key, s.title.strip(), s.artist.strip())


def same_song(a: Optional[MediaSession], b: Optional[MediaSession]) -> bool:
    if a is None or b is None:
        return a is b
    if _identity(a) != _identity(b):
        return False
    if a.duration is None or b.duration is None:
        return a.duration is None and b.duration is None
    return abs(a.duration - b.duration) <= LENGTH_CHANGE_SECONDS


@dataclass
class SongChange:
    """What ``SongTracker.update`` saw: the settled song, and whether it changed."""

    song: Optional[MediaSession]
    #: A different song (or none) is now settled.
    changed: bool = False
    #: The player moved off the settled song and the new one is still settling.
    leaving: bool = False


class SongTracker:
    """Tells a new song from the same one, once its metadata has settled.

    Firefox updates the title before the length, so a new song only counts
    once title, artist and length have stayed the same for
    ``SETTLE_SECONDS``. ``leaving`` is reported at once, so old lyrics can be
    cleared without waiting for that.
    """

    def __init__(self, settle: float = SETTLE_SECONDS) -> None:
        self.settle = settle
        self.song: Optional[MediaSession] = None
        self._pending: Optional[MediaSession] = None
        self._pending_since = 0.0
        self._started = False

    def update(self, session: Optional[MediaSession], now: float) -> SongChange:
        if self._started and same_song(session, self.song):
            self._pending = None
            if session is not None:
                self.song = session
            return SongChange(self.song)
        if self._pending is None or not same_song(session, self._pending):
            self._pending = session
            self._pending_since = now
        else:
            self._pending = session
        if session is None or now - self._pending_since >= self.settle:
            self.song = session
            self._pending = None
            self._started = True
            return SongChange(session, changed=True)
        return SongChange(self.song, leaving=self.song is not None)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


class SessionSource(Protocol):
    def read(self) -> list[MediaSession]: ...

    def close(self) -> None: ...


class SourceUnavailable(RuntimeError):
    """The Windows media session API cannot be used right now."""


def _seconds(value: Any) -> float:
    if value is None:
        return 0.0
    if hasattr(value, "total_seconds"):
        return float(value.total_seconds())
    return float(value)


def _epoch(value: Any) -> Optional[float]:
    try:
        stamp = value.timestamp()
    except Exception:  # noqa: BLE001 - a missing or default (1601) time
        return None
    return stamp if stamp > 946_684_800 else None  # after 2000


def _text(value: Any) -> str:
    """A metadata field as text; browsers report a missing artist as "null"."""
    text = str(value or "").strip()
    return "" if text.lower() in ("null", "undefined") else text


def session_from_values(
    *,
    app_id: str,
    title: str,
    artist: str,
    album: str,
    status: int,
    rate: Optional[float],
    playback_type: Optional[int],
    position: float,
    start: float,
    end: float,
    updated_at: Optional[float],
    is_current: bool,
) -> MediaSession:
    duration = end - start
    return MediaSession(
        app_id=app_id,
        title=_text(title),
        artist=_text(artist),
        album=_text(album),
        status=_STATUS.get(int(status), "stopped"),
        rate=float(rate) if rate else 1.0,
        position=max(0.0, position - start) if duration > 0 or position > 0 else None,
        duration=duration if duration > 0 else None,
        updated_at=updated_at,
        playback_type=_TYPES.get(int(playback_type or 0), "unknown"),
        is_current=is_current,
    )


# Cover art comes from whichever app is playing, so only the formats players
# actually use are decoded.
COVER_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP")


def shrink_cover(data: bytes, size: int = COVER_SIZE) -> tuple[bytes, str]:
    """Cover art shrunk to fit ``size`` pixels, as JPEG; unchanged without Pillow."""
    try:
        import io  # noqa: PLC0415

        from PIL import Image  # noqa: PLC0415
    except ImportError:
        return data, ""
    try:
        with Image.open(io.BytesIO(data), formats=COVER_FORMATS) as img:
            img.thumbnail((size, size))
            out = io.BytesIO()
            img.convert("RGB").save(out, "JPEG", quality=85)
            return out.getvalue(), "image/jpeg"
    except Exception:  # noqa: BLE001 - not a picture Pillow can read
        return data, ""


def image_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return ""


class CoverCache:
    """When to read each player's cover art, and the last picture read.

    A picture is read ``COVER_READ_AGES`` after the song's title, artist and
    album last changed, so a browser that sends the picture late, or keeps the
    old song's picture for a moment, still ends up with the right one.
    """

    def __init__(self, ages: tuple[float, ...] = COVER_READ_AGES) -> None:
        self.ages = ages
        self._seen: dict[str, tuple[tuple[str, ...], float, int, bytes, str]] = {}

    def due(self, app_id: str, identity: tuple[str, ...], now: float) -> bool:
        """Whether to read the picture now (and notes the song)."""
        seen = self._seen.get(app_id)
        if seen is None or seen[0] != identity:
            self._seen[app_id] = (identity, now, 0, b"", "")
            return False
        _, since, reads, _, _ = seen
        return reads < len(self.ages) and now - since >= self.ages[reads]

    def store(self, app_id: str, data: bytes, kind: str) -> None:
        identity, since, reads, old, old_kind = self._seen[app_id]
        if data:
            old, old_kind = data, kind
        self._seen[app_id] = (identity, since, reads + 1, old, old_kind)

    def get(self, app_id: str, identity: tuple[str, ...]) -> tuple[bytes, str]:
        seen = self._seen.get(app_id)
        if seen is None or seen[0] != identity:
            return b"", ""
        return seen[3], seen[4]

    def forget_except(self, app_ids: set[str]) -> None:
        for app_id in list(self._seen):
            if app_id not in app_ids:
                del self._seen[app_id]


class WinrtSource:
    """Windows media sessions through pywinrt, in the reader's own thread."""

    def __init__(self) -> None:
        from winrt.windows.media.control import (  # noqa: PLC0415
            GlobalSystemMediaTransportControlsSessionManager as Manager,
        )

        self._manager_type = Manager
        self._loop = asyncio.new_event_loop()
        self._manager: Any = None
        self._covers = CoverCache()

    async def _cover(self, props: Any) -> tuple[bytes, str]:
        ref = getattr(props, "thumbnail", None)
        if ref is None:
            return b"", ""
        try:
            from winrt.windows.storage.streams import (  # noqa: PLC0415
                Buffer,
                InputStreamOptions,
            )

            stream = await ref.open_read_async()
            try:
                size = int(stream.size)
                if size <= 0 or size > 8_000_000:
                    return b"", ""
                got = await stream.read_async(
                    Buffer(size), size, InputStreamOptions.READ_AHEAD
                )
                data = bytes(got)
            finally:
                stream.close()
        except Exception:  # noqa: BLE001 - no picture this time
            logger.debug("Cover art could not be read", exc_info=True)
            return b"", ""
        small, kind = shrink_cover(data)
        kind = kind or image_type(small)
        return (small, kind) if kind else (b"", "")

    async def _read(self) -> list[MediaSession]:
        if self._manager is None:
            self._manager = await self._manager_type.request_async()
        mgr = self._manager
        current = mgr.get_current_session()
        current_id = current.source_app_user_model_id if current is not None else None
        out: list[MediaSession] = []
        now = time.monotonic()
        for s in mgr.get_sessions():
            app_id = s.source_app_user_model_id or ""
            props = await s.try_get_media_properties_async()
            info = s.get_playback_info()
            tl = s.get_timeline_properties()
            ptype = info.playback_type
            session = session_from_values(
                app_id=app_id,
                title=props.title if props else "",
                artist=props.artist if props else "",
                album=props.album_title if props else "",
                status=int(info.playback_status),
                rate=info.playback_rate,
                playback_type=int(ptype) if ptype is not None else 0,
                position=_seconds(tl.position),
                start=_seconds(tl.start_time),
                end=_seconds(tl.end_time),
                updated_at=_epoch(tl.last_updated_time),
                is_current=app_id == current_id,
            )
            identity = (session.title, session.artist, session.album)
            if self._covers.due(app_id, identity, now):
                self._covers.store(app_id, *(await self._cover(props)))
            data, kind = self._covers.get(app_id, identity)
            if data:
                session = replace(session, cover=data, cover_type=kind)
            out.append(session)
        self._covers.forget_except({s.app_id for s in out})
        return out

    def read(self) -> list[MediaSession]:
        try:
            return self._loop.run_until_complete(self._read())
        except Exception as exc:
            self._manager = None
            raise SourceUnavailable(str(exc)) from exc

    def close(self) -> None:
        self._manager = None
        try:
            self._loop.close()
        except Exception:  # noqa: BLE001
            pass


_WATCH_SCRIPT = Path(__file__).parent / "data" / "media_watch.ps1"


class PowerShellSource:
    """Fallback: one long lived PowerShell that prints every session as JSON lines."""

    def __init__(self, script: Path = _WATCH_SCRIPT) -> None:
        from openjarvis.tools import _desktop_process as proc_util

        self._proc = subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=proc_util.hidden_flags(),
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        proc_util.bind_to_this_process(self._proc.pid)
        self._latest: Optional[list[MediaSession]] = None
        self._lock = threading.Lock()
        self._thread = threading.Thread(
            target=self._pump, name="jarvis-media-watch", daemon=True
        )
        self._thread.start()

    def _pump(self) -> None:
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            try:
                rows = json.loads(line)
            except ValueError:
                continue
            if isinstance(rows, dict):
                rows = [rows]
            sessions = [parse_watch_row(r) for r in rows if isinstance(r, dict)]
            with self._lock:
                self._latest = sessions

    def read(self) -> list[MediaSession]:
        if self._proc.poll() is not None:
            raise SourceUnavailable("The media watcher stopped.")
        with self._lock:
            return list(self._latest or [])

    def close(self) -> None:
        from openjarvis.tools import _desktop_process as proc_util

        proc_util.stop_popen(self._proc)


def parse_watch_row(row: dict[str, Any]) -> MediaSession:
    """One session as ``media_watch.ps1`` prints it (seconds, epoch milliseconds)."""
    updated = row.get("updated")
    return session_from_values(
        app_id=str(row.get("app") or ""),
        title=str(row.get("title") or ""),
        artist=str(row.get("artist") or ""),
        album=str(row.get("album") or ""),
        status=int(row.get("status") or 3),
        rate=row.get("rate"),
        playback_type=row.get("type"),
        position=float(row.get("pos") or 0),
        start=float(row.get("start") or 0),
        end=float(row.get("end") or 0),
        updated_at=float(updated) / 1000
        if updated and float(updated) > 946_684_800_000
        else None,
        is_current=bool(row.get("current")),
    )


def open_windows_source() -> Optional[SessionSource]:
    """pywinrt when installed, else the PowerShell watcher; None when neither works."""
    if not IS_WINDOWS:
        return None
    try:
        return WinrtSource()
    except ImportError:
        logger.info(
            "pywinrt is not installed; reading media sessions through PowerShell"
        )
    except Exception:  # noqa: BLE001
        logger.info(
            "pywinrt failed; reading media sessions through PowerShell", exc_info=True
        )
    try:
        return PowerShellSource()
    except Exception:  # noqa: BLE001
        logger.warning("Windows media sessions cannot be read", exc_info=True)
        return None


class JarvisMusicSource:
    """Jarvis's own background music: a record of what ffplay plays and since when."""

    def __init__(
        self, player: Any = None, clock: Callable[[], float] = time.time
    ) -> None:
        self._player = player
        self._clock = clock
        self._cached: Optional[dict[str, Any]] = None
        self._read_at = -1e9

    def _record(self) -> Optional[dict[str, Any]]:
        now = time.monotonic()
        if now - self._read_at >= MUSIC_READ_SECONDS:
            self._read_at = now
            try:
                if self._player is None:
                    from openjarvis.tools.music import get_player

                    self._player = get_player()
                self._cached = self._player.now_playing()
            except Exception:  # noqa: BLE001 - music is optional
                self._cached = None
        return self._cached

    def read(self) -> list[MediaSession]:
        record = self._record()
        if not record:
            return []
        now = self._clock()
        started = float(record.get("started_at") or now)
        duration = record.get("duration")
        return [
            MediaSession(
                app_id=JARVIS_MUSIC_APP,
                title=str(record.get("track") or record.get("title") or ""),
                artist=str(record.get("artist") or ""),
                status="playing",
                position=max(0.0, now - started),
                duration=float(duration) if duration else None,
                updated_at=now,
                playback_type="music",
                source="jarvis",
            )
        ]

    def close(self) -> None:
        pass


# ---------------------------------------------------------------------------
# Desktop checks
# ---------------------------------------------------------------------------

_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def foreground_fullscreen() -> bool:
    """Whether the window in front covers its whole monitor (a game, a film, F11)."""
    if not IS_WINDOWS:
        return False

    hwnd = ctypes.windll.user32.GetForegroundWindow()
    return bool(hwnd) and (window_covers_screen(hwnd) or _windows_says_fullscreen())


def window_covers_screen(hwnd: int) -> bool:
    """Whether this window fills its monitor the way a full screen app does."""
    if not IS_WINDOWS:
        return False
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, buf, 64)
    if buf.value in _SHELL_CLASSES:
        return False
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    user32.MonitorFromWindow.restype = wintypes.HANDLE
    monitor = user32.MonitorFromWindow(hwnd, 2)  # nearest
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return False
    m = info.rcMonitor
    covers = (
        rect.left <= m.left
        and rect.top <= m.top
        and rect.right >= m.right
        and rect.bottom >= m.bottom
    )
    # With an auto-hidden taskbar (or on a screen without one) a maximised window
    # covers the monitor too. It is not full screen: browsers and editors that draw
    # their own title bar have no caption style, but they are still maximised.
    # Real full screen windows (games, films, F11) are not, and Windows reports
    # them anyway (_windows_says_fullscreen).
    style = user32.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF
    has_caption = style & 0x00C00000 == 0x00C00000
    maximised = bool(user32.IsZoomed(hwnd))
    return covers and not has_caption and not maximised


def _windows_says_fullscreen() -> bool:
    """Windows' own view, the one that holds back notifications.

    2 busy, 3 D3D full screen, 4 presentation mode.
    """
    state = ctypes.c_int(0)
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
    except (AttributeError, OSError):
        return False
    return state.value in (2, 3, 4)


def window_titles() -> list[str]:
    """Titles of the visible top level windows."""
    if not IS_WINDOWS:
        return []
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    titles: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def collect(hwnd: Any, _param: Any) -> bool:
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, b, n + 1)
                titles.append(b.value)
        return True

    user32.EnumWindows(collect, 0)
    return titles


def site_from_window_titles(media_title: str, titles: list[str]) -> str:
    """Which site a browser's media comes from, by the tab title that names it.

    A browser reports every site under its own app id, but the window
    showing the tab is titled "<song> | YouTube Music", "<video> - YouTube"
    or "<video>_哔哩哔哩_bilibili". Returns "youtube_music", "youtube",
    "bilibili" or "" when no window says.
    """
    title = (media_title or "").strip()
    if not title:
        return ""
    for window in titles:
        idx = window.find(title)
        if idx < 0:
            continue
        rest = window[idx + len(title) :].lower()
        if "youtube music" in rest:
            return "youtube_music"
        if "bilibili" in rest or "哔哩哔哩" in rest:
            return "bilibili"
        if "youtube" in rest:
            return "youtube"
    # YouTube Music's tab is often titled just "YouTube Music" while it plays.
    if any(w.strip().lower().startswith("youtube music") for w in titles):
        return "youtube_music"
    return ""


def browser_site(media_title: str) -> str:
    try:
        return site_from_window_titles(media_title, window_titles())
    except Exception:  # noqa: BLE001 - a hint only
        return ""


# ---------------------------------------------------------------------------
# The reader
# ---------------------------------------------------------------------------


@dataclass
class ReaderState:
    """One reading: the session lyrics follow, and what else matters on screen."""

    session: Optional[MediaSession] = None
    #: Where the chosen session is, at ``read_at``.
    position: Optional[float] = None
    read_at: float = 0.0
    change: SongChange = field(default_factory=lambda: SongChange(None))
    fullscreen: bool = False
    #: False while Windows' media sessions cannot be read.
    available: bool = True


class NowPlayingReader:
    """Polls the sources every ``POLL_SECONDS`` in its own thread."""

    def __init__(
        self,
        on_state: Callable[[ReaderState], None],
        *,
        windows_source: Optional[Callable[[], Optional[SessionSource]]] = None,
        music_source: Optional[SessionSource] = None,
        interval: float = POLL_SECONDS,
        clock: Callable[[], float] = time.time,
        fullscreen: Callable[[], bool] = foreground_fullscreen,
    ) -> None:
        self._on_state = on_state
        self._open_windows = windows_source or open_windows_source
        self._music = music_source if music_source is not None else JarvisMusicSource()
        self._interval = interval
        self._clock = clock
        self._fullscreen = fullscreen
        self.chooser = SessionChooser()
        self.tracker = SongTracker()
        self._windows: Optional[SessionSource] = None
        self._windows_failed_at: Optional[float] = None
        self._full = False
        self._full_at = -1e9
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last: ReaderState = ReaderState()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="jarvis-now-playing", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        self._close_windows()

    def _close_windows(self) -> None:
        if self._windows is not None:
            try:
                self._windows.close()
            except Exception:  # noqa: BLE001
                pass
        self._windows = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                state = self.poll_once()
                self._on_state(state)
            except Exception:  # noqa: BLE001 - keep reading
                logger.debug("Now playing poll failed", exc_info=True)
            self._stop.wait(max(0.02, self._interval - (time.monotonic() - started)))
        self._close_windows()

    def _windows_sessions(self) -> tuple[list[MediaSession], bool]:
        mono = time.monotonic()
        if self._windows is None:
            if (
                self._windows_failed_at is not None
                and mono - self._windows_failed_at < RETRY_UNAVAILABLE_SECONDS
            ):
                return [], False
            self._windows = self._open_windows()
            if self._windows is None:
                self._windows_failed_at = mono
                return [], False
        try:
            sessions = self._windows.read()
        except SourceUnavailable:
            logger.info("Windows media sessions are unavailable; retrying in a minute")
            self._close_windows()
            self._windows_failed_at = mono
            return [], False
        self._windows_failed_at = None
        return sessions, True

    def poll_once(self) -> ReaderState:
        sessions, available = self._windows_sessions()
        try:
            sessions = sessions + self._music.read()
        except Exception:  # noqa: BLE001
            pass
        now = self._clock()
        chosen = self.chooser.choose(sessions, now)
        change = self.tracker.update(chosen, now)
        mono = time.monotonic()
        if mono - self._full_at >= FULLSCREEN_CHECK_SECONDS:
            self._full_at = mono
            try:
                self._full = bool(self._fullscreen())
            except Exception:  # noqa: BLE001
                self._full = False
        state = ReaderState(
            session=chosen,
            position=position_now(chosen, now) if chosen else None,
            read_at=now,
            change=change,
            fullscreen=self._full,
            available=available,
        )
        self.last = state
        return state


def with_position(session: MediaSession, position: float, now: float) -> MediaSession:
    """A copy anchored at ``position`` now (tests and the fixture use it)."""
    return replace(session, position=position, updated_at=now)


__all__ = [
    "CoverCache",
    "JARVIS_MUSIC_APP",
    "JarvisMusicSource",
    "MediaSession",
    "NowPlayingReader",
    "PowerShellSource",
    "ReaderState",
    "SessionChooser",
    "SongChange",
    "SongTracker",
    "WinrtSource",
    "browser_site",
    "foreground_fullscreen",
    "is_browser",
    "player_name",
    "position_now",
    "same_song",
    "site_from_window_titles",
]
