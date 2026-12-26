"""Jarvis's background music player: yt-dlp finds a track, ffplay plays it.

Only one player runs at a time, across every Jarvis process: the current
player is recorded in ``<OPENJARVIS_HOME>/music/player.json`` and a new
``play`` stops whatever that file points at first. Players are tied to the
Jarvis process that started them (a Windows Job Object plus an exit hook),
so stopping Jarvis also stops the music and nothing is left running.

What played last stays in ``last.json``, with the place it was paused at, so
it can be carried on or played again later. The volume, the usual background
music and the user's own list of music are in ``settings.json``.

Both programs must be installed: yt-dlp (``pip install yt-dlp``) and ffplay
(part of FFmpeg). Their locations can be set with ``OPENJARVIS_YTDLP`` and
``OPENJARVIS_FFPLAY`` when they are not on ``PATH``.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

from openjarvis.media import app_volume, youtube_account, youtube_music
from openjarvis.platform import processes as proc_util

logger = logging.getLogger(__name__)

DEFAULT_QUERY = "lofi hip hop beats to relax study to"
DEFAULT_VOLUME = 50
YTDLP_TIMEOUT = 40.0
_MAX_QUERY_LENGTH = 300
MAX_SAVED = 50
_MAX_NAME_LENGTH = 200
_MAX_COVER_LENGTH = 600
SEARCH_RESULTS = 6
# YouTube's audio links last about six hours; one older than this is looked up again.
_STREAM_SECONDS = 3600.0
# YouTube hands out audio links that it then refuses (403), one lookup in five or
# so; ffplay would end at once without a word. Another lookup gives a good one.
_LOOKUPS = 4
# Starting again takes a moment that the clock counts as played.
_RESUME_OVERLAP = 2.0
# Raises quiet passages by up to four times, to just under full level, so peaks do
# not clip and loud tracks stay as they are; b=1 does so from the first second. A
# larger window (g) starts live streams several seconds late. ffplay quits while its
# last block still plays, so the blocks are small and end in silence.
_LEVELLING = "dynaudnorm=p=0.95:m=4:g=15:b=1,apad=pad_dur=0.5,asetnsamples=n=1024:p=0"
# The next song of a playlist is looked up this long before the current one ends.
_AHEAD = 25.0
# Songs in a row that may fail before a playlist gives up.
_FAILURES = 3
SAMPLE_SECONDS = 30
# An ffplay this big has its libraries inside, so it also runs under another name.
_WHOLE_FFPLAY = 20_000_000
# How long a player may take to open its sound, or to move to another device.
_OPENING_SECONDS = 3.0


def _now() -> float:
    return time.time()


_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_LIVE_STAMP_RE = re.compile(r" \d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
# What a track keeps when its player is started again.
_KEPT = ("duration", "track", "artist", "page", "live", "index", "found_at", "cover")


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


class Superseded(RuntimeError):
    """The user asked for other music, or none, while this was being looked up."""


class NothingFound(RuntimeError):
    """YouTube has nothing (more) for a search."""


class PlaylistOver(NothingFound):
    """There is no song that way in the playlist."""


def is_link(text: str) -> bool:
    return bool(_URL_RE.match(text.strip()))


def has_more(query: str) -> bool:
    """Whether *query* leads to more than one track: a search or a playlist."""
    return bool(query) and (not is_link(query) or "/playlist?" in query)


def build_ytdlp_args(query: str, index: int = 1) -> list[str]:
    """yt-dlp arguments that print the *index*-th match's details and audio URL."""
    text = query.strip()
    target = text if is_link(text) else f"ytsearch{index}:{text}"
    return [
        "--no-playlist",
        "--playlist-items",
        str(index),
        "--no-warnings",
        "--quiet",
        "-f",
        "bestaudio[ext=m4a]/bestaudio/best",
        "--print",
        "title",
        "--print",
        "%(.{title,duration,track,artist,webpage_url,is_live})j",
        "--print",
        "urls",
        target,
    ]


def build_search_args(query: str, count: int = SEARCH_RESULTS) -> list[str]:
    """yt-dlp arguments that list *count* matches without looking each one up."""
    text = query.strip()
    return [
        "--flat-playlist",
        "--no-playlist",
        "--playlist-items",
        f"1:{count}",
        "--no-warnings",
        "--quiet",
        "--print",
        "%(.{title,channel,duration,url,webpage_url,live_status})j",
        text if is_link(text) else f"ytsearch{count}:{text}",
    ]


def parse_search_output(stdout: str) -> list[dict[str, Any]]:
    """The matches as title, channel, length in seconds (or None), link and live."""
    found = []
    for line in stdout.splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        url = data.get("webpage_url") or data.get("url")
        title = data.get("title")
        if not isinstance(url, str) or not is_link(url) or not title:
            continue
        length = data.get("duration")
        live = data.get("live_status") == "is_live"
        found.append(
            {
                "title": str(title)[:300],
                "channel": str(data.get("channel") or "")[:200],
                "duration": int(length)
                if isinstance(length, (int, float)) and not live
                else None,
                "url": url,
                "live": live,
            }
        )
    return found


_NETWORK_RE = re.compile(
    r"getaddrinfo|resolve host|unable to download|transporterror|connection|"
    r"timed out|took too long|network",
    re.IGNORECASE,
)
_GONE_RE = re.compile(
    r"unavailable|not available|private|removed|terminated|sign in|age.restricted",
    re.IGNORECASE,
)


def plain_problem(exc: BaseException) -> str:
    """What went wrong, for someone who has never heard of yt-dlp."""
    text = str(exc)
    if isinstance(exc, PlaylistOver):
        return text
    if isinstance(exc, NothingFound):
        return "Nothing more on YouTube matches that."
    if isinstance(exc, (ValueError, FileNotFoundError)):
        return text
    # A missing video can also mention the download, so it is checked first.
    if _GONE_RE.search(text):
        return "YouTube will not play that one. Try another."
    if _NETWORK_RE.search(text):
        return "Could not reach YouTube. Check the internet connection."
    return "YouTube could not play that. Try another, or update yt-dlp."


def parse_ytdlp_output(stdout: str) -> tuple[str, str]:
    """``--print title`` then ``--print urls`` give one line each."""
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    url = next((line for line in lines if _URL_RE.match(line)), None)
    title = next(
        (ln for ln in lines if not _URL_RE.match(ln) and not ln.startswith("{")),
        None,
    )
    if not url:
        raise NothingFound("No playable stream came back.")
    return title or "Unknown track", url


def parse_ytdlp_details(stdout: str) -> dict[str, Any]:
    """Length (seconds), track and artist from the JSON line, when yt-dlp knew them.

    Synced lyrics use them: the length to tell versions apart, and the track
    and artist, which are cleaner than a video title. The title is here too, as
    yt-dlp drops the Chinese from a title it prints by itself on Windows.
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
        for key in ("title", "track", "artist"):
            value = data.get(key)
            if isinstance(value, str) and value.strip() and value.strip() != "NA":
                out[key] = value.strip()[:300]
        page = data.get("webpage_url")
        if isinstance(page, str) and is_link(page):
            out["page"] = page
        if data.get("is_live") is True:
            out["live"] = True
            # yt-dlp ends the title of a live stream with the time it was asked.
            if "title" in out:
                out["title"] = _LIVE_STAMP_RE.sub("", out["title"])
        return out
    return {}


def stream_answers(url: str) -> bool:
    """False when the server refuses *url*. Any other trouble is left to ffplay.

    YouTube serves a few bytes of some links and refuses the open-ended range
    that ffplay asks for, so this asks for the same range.
    """
    request = urllib.request.Request(url, headers={"Range": "bytes=0-"})
    try:
        with urllib.request.urlopen(request, timeout=5):
            return True
    except urllib.error.HTTPError as exc:
        return exc.code not in (403, 404, 410)
    except (OSError, ValueError):
        return True


def build_ffplay_args(
    url: str, volume: int, start_seconds: float = 0.0, seconds: int = 0
) -> list[str]:
    """ffplay arguments for audio only, no window, quiet, exit at the end.

    *seconds* plays only that much of it. The levelling is part of the input: as
    an ordinary ffplay filter it would lose the last seconds of every song.
    """
    args = ["-nodisp", "-autoexit", "-loglevel", "quiet"]
    if seconds:
        args += ["-t", str(seconds)]
    source = f"amovie=filename={_in_filter(url)}"
    if start_seconds >= 1:
        source += f":seek_point={int(start_seconds)}"
    args += ["-volume", str(clamp_volume(volume))]
    return [*args, "-f", "lavfi", f"{source},{_LEVELLING}"]


def _in_filter(value: str) -> str:
    """*value* escaped for an FFmpeg filter: first as an option, then in the graph."""
    option = re.sub(r"([\\':])", r"\\\1", value)
    return re.sub(r"([\\'\[\],;])", r"\\\1", option)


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


def clean_saved(items: Any) -> list[dict[str, str]]:
    """The user's list of music, no link twice.

    Each has a name, a search or link, and a cover when one is known.
    """
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        query = item.get("query")
        if not isinstance(query, str) or not query.strip():
            continue
        query = query.strip()
        if len(query) > _MAX_QUERY_LENGTH or query in seen:
            continue
        seen.add(query)
        name = item.get("name")
        name = name.strip() if isinstance(name, str) else ""
        entry = {"name": (name or query)[:_MAX_NAME_LENGTH], "query": query}
        cover = item.get("cover")
        if isinstance(cover, str) and cover.startswith("https://"):
            entry["cover"] = cover[:_MAX_COVER_LENGTH]
        out.append(entry)
    return out[:MAX_SAVED]


# ---------------------------------------------------------------------------
# Player
# ---------------------------------------------------------------------------


class MusicPlayer:
    """Plays one stream at a time and remembers it on disk."""

    def __init__(self, state_dir: Optional[Path] = None) -> None:
        self._state_dir = state_dir
        self._lock = threading.RLock()
        self._child: Optional[subprocess.Popen] = None
        # Counts what the user asked for, so a search that finishes after a newer
        # request, or after a stop, does not start playing.
        self._asked = 0
        self._finding = ""
        # Changes whenever a player is started or stopped on purpose, so a watcher
        # can tell a song that ended by itself.
        self._run = 0
        self._ready: Optional[tuple[str, tuple[str, str, dict[str, Any]]]] = None
        self._sample: Optional[subprocess.Popen] = None
        self._sample_page = ""
        self._sample_ends: Optional[float] = None
        self._sample_asked = 0
        self._carry_on_at: Optional[int] = None
        # Where the volume slider is while it moves; it is saved once it rests.
        self._moving: Optional[int] = None

    # -- files -------------------------------------------------------------

    @property
    def state_dir(self) -> Path:
        return self._state_dir or _music_dir()

    @property
    def _record(self) -> proc_util.ProcessRecord:
        return proc_util.ProcessRecord(self.state_dir / "player.json")

    @property
    def _last(self) -> proc_util.ProcessRecord:
        return proc_util.ProcessRecord(self.state_dir / "last.json")

    @property
    def _queue(self) -> proc_util.ProcessRecord:
        return proc_util.ProcessRecord(self.state_dir / "queue.json")

    def queue(self) -> Optional[dict[str, Any]]:
        """The playlist being played: name, link, tracks, order, at and shuffle."""
        data = self._queue.read()
        if not data or not isinstance(data.get("tracks"), list):
            return None
        order, at = data.get("order"), data.get("at")
        size = len(data["tracks"])
        if not isinstance(order, list) or sorted(order) != list(range(size)):
            return None
        return data if isinstance(at, int) and 0 <= at < size else None

    def _queue_of(self, track: dict[str, Any]) -> Optional[dict[str, Any]]:
        """The playlist *track* was started from, or None."""
        queue = self.queue()
        return queue if queue and queue.get("link") == track.get("query") else None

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
        query = query.strip()
        saved = clean_saved(data.get("saved"))
        # The usual music is always on the list, whichever way it was set.
        if all(item["query"] != query for item in saved):
            saved.insert(0, {"name": query[:_MAX_NAME_LENGTH], "query": query})
        return {
            "volume": volume,
            "default_query": query,
            "saved": saved,
            "shuffle": data.get("shuffle") is True,
        }

    def save_preferences(
        self,
        *,
        volume: Any = None,
        default_query: Optional[str] = None,
        saved: Optional[list[dict[str, str]]] = None,
        shuffle: Optional[bool] = None,
    ) -> dict[str, Any]:
        prefs = self.preferences()
        if shuffle is not None:
            prefs["shuffle"] = shuffle
        if saved is not None:
            prefs["saved"] = clean_saved(saved)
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
        return self.preferences()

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

    def status(self) -> dict[str, Any]:
        """Whether music is playing, paused or stopped, which track, and any search.

        The track is the last one played when nothing is playing.
        """
        with self._lock:
            record = self.now_playing()
            finding = self._finding
            sample = self._sample_page
            sample_left = None
            if self._sample_ends is not None:
                sample_left = max(0.0, self._sample_ends - _now())
            if record is not None:
                state, track = "playing", record
                position = _now() - float(record.get("started_at") or _now())
            else:
                track = self._last.read()
                state = "paused" if track and track.get("paused") else "stopped"
                position = float((track or {}).get("position") or 0)
            return {
                "state": state,
                "track": track,
                "finding": finding,
                "position": max(0.0, position),
                "queue": self._queue_of(track or {}),
                "sample": sample,
                "sample_left": sample_left,
            }

    # -- actions -----------------------------------------------------------

    def _run_ytdlp(self, args: list[str]) -> str:
        exe = resolve_exe("yt-dlp")
        try:
            done = subprocess.run(
                [exe, *args],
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
        return done.stdout

    def _find_stream(
        self, query: str, index: int = 1
    ) -> tuple[str, str, dict[str, Any]]:
        for _ in range(_LOOKUPS):
            out = self._run_ytdlp(build_ytdlp_args(query, index))
            title, url = parse_ytdlp_output(out)
            if stream_answers(url):
                details = parse_ytdlp_details(out)
                return details.pop("title", title), url, details
        raise RuntimeError("YouTube refused every audio link: not available.")

    def search(self, query: str) -> list[dict[str, Any]]:
        """A few matches for *query* to choose from. Nothing starts playing."""
        text = self._check_query(query)
        if not text:
            return []
        return parse_search_output(self._run_ytdlp(build_search_args(text)))

    def _own_ffplay(self) -> str:
        """ffplay under a name of its own, or nothing where that cannot be.

        Windows keeps a volume for each program file. With this one, changing the
        music leaves everything else that plays through ffplay alone.
        """
        if sys.platform != "win32" or not app_volume.output_device():
            return ""
        own = self.state_dir / "koi-ffplay.exe"
        try:
            source = Path(resolve_exe("ffplay")).resolve()
            if source.stat().st_size < _WHOLE_FFPLAY:
                return ""
            if not own.exists() or not own.samefile(source):
                own.unlink(missing_ok=True)
                own.parent.mkdir(parents=True, exist_ok=True)
                os.link(source, own)
        except OSError:
            return ""
        return str(own)

    def _open_ffplay(
        self, url: str, volume: int, start: float, seconds: int = 0
    ) -> tuple[subprocess.Popen, bool]:
        """Start a player. Returns it and whether its volume can change as it plays."""
        own = self._own_ffplay()
        args = build_ffplay_args(url, 100 if own else volume, start, seconds)
        child = subprocess.Popen(
            [own or resolve_exe("ffplay"), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=proc_util.hidden_flags(),
        )
        proc_util.bind_to_this_process(child.pid)
        if own:
            threading.Thread(
                target=self._keep_level, args=(child,), daemon=True
            ).start()
        return child, bool(own)

    def _keep_level(self, child: subprocess.Popen) -> None:
        """Give *child* the saved volume on each device it plays on.

        A device it was never heard on before, such as headphones plugged in
        during a song, would have it at full volume.
        """
        device, until, heard = None, 0.0, False
        while child.poll() is None:
            now = app_volume.output_device()
            if now != device:
                device, until = now, time.monotonic() + _OPENING_SECONDS
            if time.monotonic() < until:
                level = self._moving
                if level is None:
                    level = self.preferences()["volume"]
                heard = app_volume.set_app_volume(child.pid, level) or heard
            time.sleep(0.2 if heard else 0.02)

    def _launch(
        self,
        title: str,
        url: str,
        query: str,
        volume: int,
        start: float = 0.0,
        details: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        self._drop_preview("")
        child, adjustable = self._open_ffplay(url, volume, start)
        self._child = child
        self._run += 1
        record = {
            "pid": child.pid,
            "create_time": proc_util.process_create_time(child.pid),
            "title": title,
            "url": url,
            "query": query,
            "volume": volume,
            "adjustable": adjustable,
            "started_at": _now() - start,
            "owner_pid": os.getpid(),
        }
        for key in _KEPT:
            if details and details.get(key):
                record[key] = details[key]
        self._record.write(record)
        self._last.write({k: v for k, v in record.items() if not k.endswith("pid")})
        if self._queue_of(record):
            threading.Thread(
                target=self._watch, args=(child, self._run, record), daemon=True
            ).start()
        return record

    @staticmethod
    def _check_query(query: str) -> str:
        text = (query or "").strip()
        if len(text) > _MAX_QUERY_LENGTH:
            raise ValueError("That search is too long.")
        if any(ord(ch) < 32 for ch in text):
            raise ValueError("The search must not contain control characters.")
        return text

    def play(
        self,
        query: str = "",
        volume: Any = None,
        *,
        index: int = 1,
        page: str = "",
        start: float = 0.0,
    ) -> dict[str, Any]:
        """Find *query* (search text or a link) and play it, replacing any track.

        *page* is the link of the match to play when the user picked the
        *index*-th one themselves; the search is kept, so ``skip`` goes on from it.
        A *volume* is saved, so the volume shown is always the one playing.
        """
        prefs = self.preferences()
        text = self._check_query(query) or prefs["default_query"]
        page = self._check_query(page)
        if not page and youtube_music.playlist_id(text):
            return self.play_list(text, start=index - 1, volume=volume)
        if volume is not None:
            self.save_preferences(volume=volume)
        with self._lock:
            self._asked += 1
            ticket = self._asked
            self._finding = text
        try:
            if page:
                title, url, details = self._find_page(page)
            else:
                title, url, details = self._find_stream(text, index)
        finally:
            with self._lock:
                if ticket == self._asked:
                    self._finding = ""
        details |= {"index": index, "found_at": _now()}
        details |= self._from_queue(text, page)
        with self._lock:
            if ticket != self._asked:
                raise Superseded("Something else was asked for in the meantime.")
            self._end()
            if details.get("live"):
                start = 0.0
            level = self.preferences()["volume"]
            return self._launch(title, url, text, level, start, details)

    def _from_queue(self, link: str, page: str) -> dict[str, Any]:
        """The cover of a playlist's song, which yt-dlp was not asked for."""
        for track in (self._queue_of({"query": link}) or {}).get("tracks", []):
            if track["page"] == page and track.get("cover"):
                return {"cover": track["cover"]}
        return {}

    def _find_page(self, page: str) -> tuple[str, str, dict[str, Any]]:
        ready, self._ready = self._ready, None
        if ready and ready[0] == page and stream_answers(ready[1][1]):
            title, url, details = ready[1]
            return title, url, dict(details)
        return self._find_stream(page)

    # -- playlists ---------------------------------------------------------

    def play_list(
        self,
        link: str,
        *,
        start: Optional[int] = None,
        shuffle: Optional[bool] = None,
        volume: Any = None,
        found: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Play a playlist through, from its song number *start* (0 is the first).

        *found* is the playlist when the caller has it already. Shuffle stays as it
        was last set unless *shuffle* says otherwise.
        """
        with self._lock:
            self._asked += 1
            ticket = self._asked
            self._finding = self._check_query(link)
        try:
            found = found or youtube_account.open_playlist(link)
        finally:
            with self._lock:
                if ticket == self._asked:
                    self._finding = ""
        tracks = found["tracks"]
        if not tracks:
            raise PlaylistOver("That playlist has no songs that can be played.")
        if shuffle is None:
            shuffle = self.preferences()["shuffle"]
        first = start if start is not None and 0 <= start < len(tracks) else None
        with self._lock:
            if ticket != self._asked:
                raise Superseded("Something else was asked for in the meantime.")
            self.save_preferences(volume=volume, shuffle=shuffle)
            order = self._order(len(tracks), shuffle, first)
            self._queue.write(
                {
                    "name": found["name"],
                    "link": found["link"],
                    "cover": found.get("cover") or "",
                    "tracks": tracks,
                    "order": order,
                    "at": 0 if shuffle else first or 0,
                    "shuffle": shuffle,
                }
            )
        return self._play_queued(0)

    @staticmethod
    def _order(size: int, shuffle: bool, first: Optional[int]) -> list[int]:
        order = list(range(size))
        if shuffle:
            random.shuffle(order)
            if first is not None:
                order.remove(first)
                order.insert(0, first)
        return order

    def _play_queued(self, step: int) -> dict[str, Any]:
        """Play the song *step* places on, passing over songs that will not play."""
        for failures in range(_FAILURES):
            with self._lock:
                queue = self.queue()
                if queue is None:
                    raise ValueError("There is no playlist to go on with.")
                at = queue["at"] + step
                if not 0 <= at < len(queue["order"]):
                    raise PlaylistOver("That was the end of the playlist.")
                queue["at"] = at
                self._queue.write(queue)
                number = queue["order"][at]
                track = queue["tracks"][number]
            try:
                return self.play(queue["link"], index=number + 1, page=track["page"])
            except Superseded:
                raise
            except RuntimeError as exc:
                gone = isinstance(exc, NothingFound) or _GONE_RE.search(str(exc))
                if not gone or failures == _FAILURES - 1:
                    raise
                step = step or 1
        raise RuntimeError("not available")

    def _upcoming(self) -> str:
        queue = self.queue()
        if queue is None or queue["at"] + 1 >= len(queue["order"]):
            return ""
        return queue["tracks"][queue["order"][queue["at"] + 1]]["page"]

    def _watch(self, child: Any, run: int, record: dict[str, Any]) -> None:
        """Go on to the next song of the playlist when this one ends by itself."""
        length = float(record.get("duration") or 0)
        left = float(record["started_at"]) + length - _now() - _AHEAD
        if left > 0:
            try:
                child.wait(timeout=left)
            except subprocess.TimeoutExpired:
                page = self._upcoming()
                if run == self._run and page:
                    try:
                        self._ready = (page, self._find_stream(page))
                    except RuntimeError as exc:
                        logger.info("Music: %s", exc)
        child.wait()
        self._ended(run)

    def _ended(self, run: int) -> None:
        with self._lock:
            if run != self._run:
                return
            self._end()
        try:
            self._play_queued(1)
        except (Superseded, NothingFound):
            pass
        except (RuntimeError, ValueError, OSError) as exc:
            logger.warning("The playlist stopped: %s", exc)

    def set_shuffle(self, shuffle: bool) -> None:
        """Shuffle or put back in order what comes after the current song."""
        with self._lock:
            self.save_preferences(shuffle=shuffle)
            queue = self.queue()
            if queue is None:
                return
            current = queue["order"][queue["at"]]
            queue["order"] = self._order(len(queue["order"]), shuffle, current)
            queue["at"] = 0 if shuffle else current
            queue["shuffle"] = shuffle
            self._queue.write(queue)
            self._ready = None

    def previous(self) -> dict[str, Any]:
        """The song before this one in the playlist, or this one from its start."""
        status = self.status()
        queue = status["queue"]
        if queue and queue["at"] > 0 and status["position"] < 5:
            return self._play_queued(-1)
        return self.seek(0)

    def seek(self, seconds: float) -> dict[str, Any]:
        """Go to a place in the song playing or paused."""
        with self._lock:
            current = self.now_playing()
            track = current or self._last.read()
            if not track or track.get("live"):
                raise ValueError("There is nothing to move through.")
            length = float(track.get("duration") or 0)
            place = max(0.0, min(float(seconds), length - 1 if length else 0.0))
            if current is None:
                self._last.write({**track, "paused": True, "position": place})
                return track
            return self._again(current, place)

    # -- previews ----------------------------------------------------------

    def preview(self, page: str) -> None:
        """Play part of one song, with the music paused until it is over."""
        page = self._check_query(page)
        if not is_link(page):
            raise ValueError("A preview needs the link of a song.")
        ticket = self._drop_preview(page)
        try:
            _, url, details = self._find_stream(page)
            with self._lock:
                if ticket != self._sample_asked:
                    return
                if self.now_playing() is not None:
                    self.pause()
                    self._carry_on_at = self._asked
                start = min(45.0, float(details.get("duration") or 0) * 0.3)
                level = self.preferences()["volume"]
                child, _ = self._open_ffplay(url, level, start, SAMPLE_SECONDS)
                self._sample = child
                self._sample_ends = _now() + SAMPLE_SECONDS
        except (RuntimeError, ValueError, OSError):
            self._preview_over(ticket)
            raise
        threading.Thread(
            target=lambda: (child.wait(), self._preview_over(ticket)), daemon=True
        ).start()

    def stop_preview(self) -> None:
        """End the preview; music it paused carries on."""
        self._preview_over(self._drop_preview(""))

    def _drop_preview(self, page: str) -> int:
        """End any preview to make way for one of *page*, and return its number."""
        with self._lock:
            child, self._sample = self._sample, None
            self._sample_ends = None
            self._sample_asked += 1
            self._sample_page = page
            ticket = self._sample_asked
        if child is not None:
            proc_util.stop_popen(child)
        return ticket

    def _preview_over(self, ticket: int) -> None:
        with self._lock:
            if ticket != self._sample_asked:
                return
            self._sample = None
            self._sample_page = ""
            self._sample_ends = None
            paused_at, self._carry_on_at = self._carry_on_at, None
            # Anything asked for since the music was paused stands.
            if paused_at is None or paused_at != self._asked:
                return
        try:
            self.resume()
        except (RuntimeError, ValueError, OSError) as exc:
            logger.info("Music: %s", exc)

    def pause(self) -> bool:
        """Stop the track but remember the place. Returns whether one was playing."""
        with self._lock:
            current = self.now_playing()
            self._forget_search()
            if current is None:
                return False
            started = float(current.get("started_at") or _now())
            position = max(0.0, _now() - started - _RESUME_OVERLAP)
            self._end()
            last = self._last.read() or {}
            self._last.write({**last, "paused": True, "position": position})
            return True

    def resume(self) -> dict[str, Any]:
        """Carry on with the paused track, or play the last one again."""
        with self._lock:
            current = self.now_playing()
            if current is not None:
                return current
            last = self._last.read()
            if not last or not (last.get("page") or last.get("query")):
                last = None
            elif last.get("paused"):
                age = _now() - float(last.get("found_at") or 0)
                start = float(last.get("position") or 0)
                url = str(last.get("url") or "")
                if url and 0 <= age < _STREAM_SECONDS and stream_answers(url):
                    self._forget_search()
                    return self._launch(
                        str(last.get("title") or "Unknown track"),
                        url,
                        str(last.get("query") or ""),
                        self.preferences()["volume"],
                        0.0 if last.get("live") else start,
                        last,
                    )
            else:
                start = 0.0
        if last is None:
            return self.play()
        if not last.get("paused") and self._queue_of(last):
            return self._play_queued(0)
        return self.play(
            str(last.get("query") or ""),
            index=int(last.get("index") or 1),
            page=str(last.get("page") or ""),
            start=start,
        )

    def skip(self) -> dict[str, Any]:
        """The next song of the playlist, or the next match for the search."""
        track = self.status()["track"] or {}
        if self._queue_of(track):
            return self._play_queued(1)
        query = str(track.get("query") or "")
        if not has_more(query):
            raise ValueError("There is nothing to skip to after a single video.")
        index = int(track.get("index") or 1)
        try:
            return self.play(query, index=index + 1)
        except (Superseded, NothingFound):
            raise
        except RuntimeError as exc:
            # One video that will not play should not end the list.
            if not _GONE_RE.search(str(exc)):
                raise
            return self.play(query, index=index + 2)

    def _forget_search(self) -> None:
        self._asked += 1
        self._finding = ""

    def stop(self) -> bool:
        """Stop the current track, wherever it was started. Returns if one played."""
        with self._lock:
            self._forget_search()
            sampling = self._sample is not None
            self._drop_preview("")
            last = self._last.read()
            if last and last.get("paused"):
                self._last.write({**last, "paused": False, "position": 0})
            return self._end() or sampling

    def _end(self) -> bool:
        with self._lock:
            self._run += 1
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

    def set_volume(
        self, volume: Any, *, moving: bool = False
    ) -> tuple[int, Optional[dict[str, Any]]]:
        """Apply the volume to what is playing, and save it.

        A player that cannot change its volume starts again at the same point.
        While the user is still *moving* the slider, neither that nor saving is due.
        """
        level = clamp_volume(volume)
        self._moving = level if moving else None
        if not moving:
            self.save_preferences(volume=level)
        with self._lock:
            if self._sample is not None:
                app_volume.set_app_volume(self._sample.pid, level)
            current = self.now_playing()
            if current is None:
                return level, None
            if current.get("adjustable"):
                app_volume.set_app_volume(int(current["pid"]), level)
                if not moving:
                    current["volume"] = level
                    self._record.write(current)
                return level, current
            if moving or current.get("volume") == level:
                return level, current
            started = float(current.get("started_at") or _now())
            return level, self._again(current, max(0.0, _now() - started))

    def _again(self, current: dict[str, Any], position: float) -> dict[str, Any]:
        """Start the current track again at *position*, with the volume as it is now."""
        self._end()
        return self._launch(
            str(current.get("title") or "Unknown track"),
            str(current["url"]),
            str(current.get("query") or ""),
            self.preferences()["volume"],
            position,
            details=current,
        )

    def shutdown(self) -> None:
        """Stop a player this process started (used at exit)."""
        self._drop_preview("")
        with self._lock:
            self._run += 1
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
    "NothingFound",
    "PlaylistOver",
    "Superseded",
    "build_ffplay_args",
    "build_search_args",
    "build_ytdlp_args",
    "clamp_volume",
    "get_player",
    "has_more",
    "parse_search_output",
    "parse_ytdlp_details",
    "parse_ytdlp_output",
    "plain_problem",
    "resolve_exe",
    "SAMPLE_SECONDS",
]
