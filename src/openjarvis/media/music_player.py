"""Jarvis's background music player: yt-dlp finds a track, ffplay plays it.

Only one player runs at a time, across every Jarvis process: the current
player is recorded in ``<OPENJARVIS_HOME>/music/player.json`` and a new
``play`` stops whatever that file points at first. Players are tied to the
Jarvis process that started them (a Windows Job Object plus an exit hook),
so stopping Jarvis also stops the music and nothing is left running.

Both programs must be installed: yt-dlp (``pip install yt-dlp``) and ffplay
(part of FFmpeg). Their locations can be set with ``OPENJARVIS_YTDLP`` and
``OPENJARVIS_FFPLAY`` when they are not on ``PATH``.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

from openjarvis.platform import processes as proc_util

logger = logging.getLogger(__name__)

DEFAULT_QUERY = "lofi hip hop beats to relax study to"
DEFAULT_VOLUME = 50
YTDLP_TIMEOUT = 40.0
_MAX_QUERY_LENGTH = 300


def _now() -> float:
    return time.time()


_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def _music_dir() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir() / "music"


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def clamp_volume(volume: Any) -> int:
    """Return *volume* as an int from 0 to 100."""
    try:
        value = round(float(volume))
    except (TypeError, ValueError):
        raise ValueError("Volume must be a number from 0 to 100.") from None
    return max(0, min(100, value))


def build_ytdlp_args(query: str) -> list[str]:
    """yt-dlp arguments that print the title, length, track, artist and an audio URL."""
    text = query.strip()
    target = text if _URL_RE.match(text) else f"ytsearch1:{text}"
    return [
        "--no-playlist",
        "--no-warnings",
        "--quiet",
        "-f",
        "bestaudio[ext=m4a]/bestaudio/best",
        "--print",
        "title",
        "--print",
        "%(.{duration,track,artist})j",
        "--print",
        "urls",
        target,
    ]


def parse_ytdlp_output(stdout: str) -> tuple[str, str]:
    """``--print title`` then ``--print urls`` give one line each."""
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    url = next((line for line in lines if _URL_RE.match(line)), None)
    title = next(
        (ln for ln in lines if not _URL_RE.match(ln) and not ln.startswith("{")),
        None,
    )
    if not url:
        raise RuntimeError("No playable stream came back.")
    return title or "Unknown track", url


def parse_ytdlp_details(stdout: str) -> dict[str, Any]:
    """Length (seconds), track and artist from the JSON line, when yt-dlp knew them.

    Synced lyrics use them: the length to tell versions apart, and the track
    and artist, which are cleaner than a video title.
    """
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        out: dict[str, Any] = {}
        duration = data.get("duration")
        if (
            isinstance(duration, (int, float))
            and not isinstance(duration, bool)
            and duration > 0
        ):
            out["duration"] = float(duration)
        for key in ("track", "artist"):
            value = data.get(key)
            if isinstance(value, str) and value.strip() and value.strip() != "NA":
                out[key] = value.strip()[:300]
        return out
    return {}


def build_ffplay_args(url: str, volume: int, start_seconds: float = 0.0) -> list[str]:
    """ffplay arguments for audio only, no window, quiet, exit at the end."""
    args = ["-nodisp", "-autoexit", "-loglevel", "quiet"]
    if start_seconds >= 1:
        args += ["-ss", str(int(start_seconds))]
    args += ["-volume", str(clamp_volume(volume)), url]
    return args


def _known_locations(name: str) -> list[Path]:
    exe = f"{name}.exe" if proc_util.IS_WINDOWS else name
    home = Path.home()
    places = [
        Path(sys.executable).parent / exe,
        Path(sys.executable).parent / "Scripts" / exe,
    ]
    if name == "yt-dlp":
        places += [
            home / "anaconda3" / "Scripts" / exe,
            home / "miniconda3" / "Scripts" / exe,
        ]
    else:
        places += [Path("C:/ffmpeg/bin") / exe, home / "ffmpeg" / "bin" / exe]
    return places


def resolve_exe(name: str) -> str:
    """Find yt-dlp or ffplay: env override, then ``PATH``, then common installs."""
    env_key = "OPENJARVIS_YTDLP" if name == "yt-dlp" else "OPENJARVIS_FFPLAY"
    configured = os.environ.get(env_key, "").strip()
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which(name)
    if found:
        return found
    for candidate in _known_locations(name):
        if candidate.is_file():
            return str(candidate)
    hint = "pip install yt-dlp" if name == "yt-dlp" else "install FFmpeg"
    raise FileNotFoundError(
        f"{name} was not found. Run '{hint}' or set {env_key} to its full path."
    )


# ---------------------------------------------------------------------------
# Player
# ---------------------------------------------------------------------------


class MusicPlayer:
    """Plays one stream at a time and remembers it on disk."""

    def __init__(self, state_dir: Optional[Path] = None) -> None:
        self._state_dir = state_dir
        self._lock = threading.RLock()
        self._child: Optional[subprocess.Popen] = None
        self._details: dict[str, Any] = {}

    # -- files -------------------------------------------------------------

    @property
    def state_dir(self) -> Path:
        return self._state_dir or _music_dir()

    @property
    def _record(self) -> proc_util.ProcessRecord:
        return proc_util.ProcessRecord(self.state_dir / "player.json")

    def preferences(self) -> dict[str, Any]:
        try:
            data = json.loads((self.state_dir / "settings.json").read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        try:
            volume = clamp_volume(data.get("volume", DEFAULT_VOLUME))
        except ValueError:
            volume = DEFAULT_VOLUME
        query = data.get("default_query")
        if not isinstance(query, str) or not query.strip():
            query = DEFAULT_QUERY
        return {"volume": volume, "default_query": query.strip()}

    def save_preferences(
        self, *, volume: Any = None, default_query: Optional[str] = None
    ) -> dict[str, Any]:
        prefs = self.preferences()
        if volume is not None:
            prefs["volume"] = clamp_volume(volume)
        if default_query is not None:
            text = default_query.strip()
            if len(text) > _MAX_QUERY_LENGTH:
                raise ValueError("The default search is too long.")
            prefs["default_query"] = text or DEFAULT_QUERY
        path = self.state_dir / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(prefs), encoding="utf-8")
        return prefs

    # -- state -------------------------------------------------------------

    def now_playing(self) -> Optional[dict[str, Any]]:
        """The current track, or ``None``. Clears records of ended players."""
        with self._lock:
            if self._child is not None and self._child.poll() is not None:
                self._child = None
            record = self._record.read()
            if record is None:
                return None
            if not proc_util.matches_record(record, "ffplay"):
                self._record.clear()
                return None
            return record

    # -- actions -----------------------------------------------------------

    def _find_stream(self, query: str) -> tuple[str, str]:
        title, url, details = self._find_stream_details(query)
        self._details = details
        return title, url

    def _find_stream_details(self, query: str) -> tuple[str, str, dict[str, Any]]:
        exe = resolve_exe("yt-dlp")
        try:
            done = subprocess.run(
                [exe, *build_ytdlp_args(query)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=YTDLP_TIMEOUT,
                stdin=subprocess.DEVNULL,
                creationflags=proc_util.hidden_flags(),
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("yt-dlp took too long to find that.") from None
        if done.returncode != 0:
            message = (done.stderr or "").strip().splitlines()
            raise RuntimeError(
                message[-1] if message else f"yt-dlp exited with {done.returncode}"
            )
        title, url = parse_ytdlp_output(done.stdout)
        return title, url, parse_ytdlp_details(done.stdout)

    def _launch(
        self,
        title: str,
        url: str,
        query: str,
        volume: int,
        start: float = 0.0,
        details: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        exe = resolve_exe("ffplay")
        child = subprocess.Popen(
            [exe, *build_ffplay_args(url, volume, start)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=proc_util.hidden_flags(),
        )
        proc_util.bind_to_this_process(child.pid)
        self._child = child
        record = {
            "pid": child.pid,
            "create_time": proc_util.process_create_time(child.pid),
            "title": title,
            "url": url,
            "query": query,
            "volume": volume,
            "started_at": _now() - start,
            "owner_pid": os.getpid(),
        }
        for key in ("duration", "track", "artist"):
            if details and details.get(key):
                record[key] = details[key]
        self._record.write(record)
        return record

    def play(self, query: str = "", volume: Any = None) -> dict[str, Any]:
        """Find *query* (search text or a link) and play it, replacing any track."""
        prefs = self.preferences()
        text = (query or "").strip() or prefs["default_query"]
        if len(text) > _MAX_QUERY_LENGTH:
            raise ValueError("That search is too long.")
        if any(ord(ch) < 32 for ch in text):
            raise ValueError("The search must not contain control characters.")
        level = prefs["volume"] if volume is None else clamp_volume(volume)
        self._details = {}
        title, url = self._find_stream(text)
        details = dict(self._details)
        with self._lock:
            self.stop()
            return self._launch(title, url, text, level, details=details)

    def stop(self) -> bool:
        """Stop the current track, wherever it was started. Returns if one played."""
        with self._lock:
            stopped = False
            if self._child is not None:
                if self._child.poll() is None:
                    proc_util.stop_popen(self._child)
                    stopped = True
                self._child = None
            record = self._record.read()
            if record is not None:
                if proc_util.matches_record(record, "ffplay"):
                    stopped = proc_util.terminate_tree(int(record["pid"])) or stopped
                self._record.clear()
            return stopped

    def set_volume(self, volume: Any) -> tuple[int, Optional[dict[str, Any]]]:
        """Save the volume; a playing track restarts at the same point to apply it."""
        level = clamp_volume(volume)
        self.save_preferences(volume=level)
        with self._lock:
            current = self.now_playing()
            if current is None:
                return level, None
            started = float(current.get("started_at") or _now())
            position = max(0.0, _now() - started)
            self.stop()
            record = self._launch(
                str(current.get("title") or "Unknown track"),
                str(current["url"]),
                str(current.get("query") or ""),
                level,
                position,
                details={k: current.get(k) for k in ("duration", "track", "artist")},
            )
            return level, record

    def shutdown(self) -> None:
        """Stop a player this process started (used at exit)."""
        with self._lock:
            child = self._child
            if child is None:
                return
            record = self._record.read()
            proc_util.stop_popen(child)
            self._child = None
            if record and record.get("pid") == child.pid:
                self._record.clear()


_PLAYER: Optional[MusicPlayer] = None
_PLAYER_LOCK = threading.Lock()


def get_player() -> MusicPlayer:
    """The process-wide player used by the tools and the buddy routes."""
    global _PLAYER
    with _PLAYER_LOCK:
        if _PLAYER is None:
            _PLAYER = MusicPlayer()
            atexit.register(_PLAYER.shutdown)
        return _PLAYER


__all__ = [
    "DEFAULT_QUERY",
    "DEFAULT_VOLUME",
    "YTDLP_TIMEOUT",
    "MusicPlayer",
    "build_ffplay_args",
    "build_ytdlp_args",
    "clamp_volume",
    "get_player",
    "parse_ytdlp_details",
    "parse_ytdlp_output",
    "resolve_exe",
]
