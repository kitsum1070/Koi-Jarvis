"""Where lyrics come from: a ``.lrc`` folder, lrclib.net, then YouTube Music.

Neither site needs an account or key. Only the cleaned title, artist, album
(when known) and length are sent to LRCLIB, over HTTPS, with a generic
User-Agent and no cookies; YouTube Music gets the title and artist as a
search, and once per performer the name alone. finder.py decides who is asked what.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from openjarvis.lyrics.lrc import MAX_BYTES
from openjarvis.lyrics.match import Candidate, SongQuery, check, same_title
from openjarvis.lyrics.names import names_meet, read_artist, read_title

logger = logging.getLogger(__name__)

LRCLIB_URL = "https://lrclib.net"
USER_AGENT = "OpenJarvis/1.0 (desktop lyrics)"
TIMEOUT_S = 5.0
#: After a 429, no lookups for this long.
RATE_LIMIT_PAUSE_S = 600.0
#: After network failures in a row: 1, 5, then 30 minutes.
OFFLINE_BACKOFF_S = (60.0, 300.0, 1800.0)
#: The local folder is indexed again at most this often.
INDEX_REFRESH_S = 30.0


class LookupOffline(RuntimeError):
    """The lyrics site could not be reached (or answered with a server error)."""


class LookupPaused(RuntimeError):
    """Lookups are paused after a rate limit or repeated network failures."""


# ---------------------------------------------------------------------------
# Local folder
# ---------------------------------------------------------------------------


@dataclass
class LocalEntry:
    path: Path
    title: str
    artist: str
    duration: Optional[float]


_TAG_LINE = re.compile(r"^\[(ti|ar|al|length):(.*)\]\s*$", re.IGNORECASE)


def _read_lrc(path: Path) -> Optional[str]:
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    for enc in ("utf-8-sig", "gb18030", "shift_jis", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def _length_seconds(value: str) -> Optional[float]:
    value = value.strip()
    m = re.match(r"^(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.:](\d+))?$", value)
    if m:
        hours = int(m.group(1) or 0)
        return hours * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    try:
        return float(value)
    except ValueError:
        return None


class LocalFolder:
    """``.lrc`` files under one folder, matched by their tags or file names.

    File names may be "Artist - Title.lrc" or "Title.lrc"; ``[ti:]`` and
    ``[ar:]`` tags win when present. Paths are never built from song
    metadata: the folder is listed, and only files inside it are read.
    """

    name = "local"

    def __init__(self, folder: Optional[Path]) -> None:
        self.folder = folder
        self._entries: list[LocalEntry] = []
        self._indexed_at = -1e9
        self._indexed_mtime: Optional[float] = None
        self._lock = threading.Lock()

    def _mtime(self) -> Optional[float]:
        try:
            return self.folder.stat().st_mtime if self.folder is not None else None
        except OSError:
            return None

    def _index(self) -> list[LocalEntry]:
        with self._lock:
            now = time.monotonic()
            mtime = self._mtime()
            if (
                now - self._indexed_at < INDEX_REFRESH_S
                and mtime == self._indexed_mtime
            ):
                return self._entries
            self._indexed_at = now
            self._indexed_mtime = mtime
            entries: list[LocalEntry] = []
            folder = self.folder
            if folder is None or not folder.is_dir():
                self._entries = []
                return []
            root = folder.resolve()
            for dirpath, _dirs, files in os.walk(root):
                for name in files:
                    if not name.lower().endswith(".lrc"):
                        continue
                    path = Path(dirpath, name)
                    try:
                        if not path.resolve().is_relative_to(root):
                            continue
                    except OSError:
                        continue
                    text = _read_lrc(path)
                    if text is None:
                        continue
                    tags: dict[str, str] = {}
                    for line in text.splitlines()[:40]:
                        m = _TAG_LINE.match(line.strip())
                        if m:
                            tags[m.group(1).lower()] = m.group(2).strip()
                    stem = path.stem
                    artist, title = "", stem
                    if " - " in stem:
                        artist, title = (p.strip() for p in stem.split(" - ", 1))
                    entries.append(
                        LocalEntry(
                            path=path,
                            title=tags.get("ti") or title,
                            artist=tags.get("ar") or artist,
                            duration=_length_seconds(tags["length"])
                            if tags.get("length")
                            else None,
                        )
                    )
                    if len(entries) >= 5000:
                        break
            self._entries = entries
            return entries

    def lookup(self, query: SongQuery) -> list[Candidate]:
        """Files whose title fits; choose.py checks artist, version and length."""
        out = []
        for entry in self._index():
            if not same_title(query.names, read_title(entry.title)):
                continue
            if entry.artist and query.performers and not query.video:
                if not names_meet(read_artist(entry.artist), query.performers):
                    continue
            text = _read_lrc(entry.path)
            if not text:
                continue
            out.append(
                Candidate(
                    provider="local",
                    provider_id=str(entry.path),
                    title=entry.title,
                    artist=entry.artist or query.raw_artist,
                    duration=entry.duration,
                    synced=text if re.search(r"\[\d{1,3}:\d{1,2}", text) else None,
                    plain=None if re.search(r"\[\d{1,3}:\d{1,2}", text) else text,
                )
            )
        return out


# ---------------------------------------------------------------------------
# LRCLIB
# ---------------------------------------------------------------------------


def candidate_from_lrclib(entry: dict[str, Any]) -> Optional[Candidate]:
    """One LRCLIB record; None when it does not have the expected shape."""
    if not isinstance(entry, dict) or "id" not in entry:
        return None
    try:
        duration = entry.get("duration")
        return Candidate(
            provider="lrclib",
            provider_id=str(int(entry["id"])),
            title=str(entry.get("trackName") or entry.get("name") or ""),
            artist=str(entry.get("artistName") or ""),
            album=str(entry.get("albumName") or ""),
            duration=float(duration) if isinstance(duration, (int, float)) else None,
            instrumental=bool(entry.get("instrumental")),
            synced=entry.get("syncedLyrics")
            if isinstance(entry.get("syncedLyrics"), str)
            else None,
            plain=entry.get("plainLyrics")
            if isinstance(entry.get("plainLyrics"), str)
            else None,
            lyricsfile=entry.get("lyricsfile")
            if isinstance(entry.get("lyricsfile"), str)
            else None,
            has_word_sync=bool(entry.get("hasWordSync")),
        )
    except (TypeError, ValueError):
        return None


def _retry_after(res: Any) -> float:
    try:
        return max(0.0, float(res.headers.get("Retry-After") or 0))
    except (TypeError, ValueError):
        return 0.0


class Lrclib:
    """lrclib.net's ``/api/get`` and ``/api/search``."""

    name = "lrclib"

    def __init__(self, client: Any = None, base_url: str = LRCLIB_URL) -> None:
        self._client = client
        self.base_url = base_url.rstrip("/")
        self.requests = 0
        self._paused_until = 0.0
        self._failures = 0
        self._lock = threading.Lock()

    def _http(self) -> Any:
        if self._client is None:
            import httpx  # noqa: PLC0415

            self._client = httpx.Client(
                timeout=TIMEOUT_S,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                follow_redirects=False,
                verify=True,
            )
        return self._client

    @property
    def paused_until(self) -> float:
        return self._paused_until

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        now = time.time()
        if now < self._paused_until:
            raise LookupPaused("Lyrics lookups are paused for a while.")
        import httpx  # noqa: PLC0415

        client = self._http()
        with self._lock:
            self.requests += 1
        try:
            res = client.get(f"{self.base_url}{path}", params=params)
            if res.status_code == 503 and 0 < _retry_after(res) <= 2:
                # Busy for a moment, and it says for how long.
                time.sleep(_retry_after(res))
                res = client.get(f"{self.base_url}{path}", params=params)
        except httpx.HTTPError as exc:
            self._offline()
            raise LookupOffline(str(exc)) from exc
        finally:
            try:
                client.cookies.clear()
            except Exception:  # noqa: BLE001
                pass
        if res.status_code == 429:
            self._paused_until = time.time() + max(
                RATE_LIMIT_PAUSE_S, _retry_after(res)
            )
            raise LookupPaused("lrclib.net asked to slow down.")
        if res.status_code >= 500:
            self._offline()
            raise LookupOffline(f"lrclib.net answered {res.status_code}.")
        self._failures = 0
        if res.status_code == 404:
            return None
        if res.status_code != 200:
            return None
        try:
            return res.json()
        except ValueError:
            return None

    def _offline(self) -> None:
        delay = OFFLINE_BACKOFF_S[min(self._failures, len(OFFLINE_BACKOFF_S) - 1)]
        self._failures += 1
        self._paused_until = time.time() + delay

    def get(
        self, title: str, artist: str, duration: Optional[float], album: str = ""
    ) -> Optional[Candidate]:
        params: dict[str, Any] = {"track_name": title, "artist_name": artist}
        if album:
            params["album_name"] = album
        if duration:
            params["duration"] = int(round(duration))
        data = self._get("/api/get", params)
        return candidate_from_lrclib(data) if data else None

    def search(self, title: str, artist: str = "") -> list[Candidate]:
        params: dict[str, Any] = {"track_name": title}
        if artist:
            params["artist_name"] = artist
        return self._search(params)

    def search_words(self, words: str) -> list[Candidate]:
        """Records holding all these words in their title, artist or album."""
        return self._search({"q": words})

    def _search(self, params: dict[str, Any]) -> list[Candidate]:
        data = self._get("/api/search", params)
        if not isinstance(data, list):
            return []
        out = []
        for entry in data[:30]:
            cand = candidate_from_lrclib(entry)
            if cand is not None:
                out.append(cand)
        return out

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None


# ---------------------------------------------------------------------------
# YouTube Music
# ---------------------------------------------------------------------------

#: Search results checked for the playing song (title, artist and length).
YTMUSIC_RESULTS = 5


def _stamp(ms: int) -> str:
    ms = max(0, int(ms))
    return f"[{ms // 60000:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}]"


def lrc_from_timed(rows: list[Any]) -> Optional[str]:
    """LRC text from YouTube Music's timed lines (``text``, ``start_time``, ``end_time``
    in ms).

    A line that ends before the next one starts gets an empty stamp at its
    end, so it is not shown through the silence after it.
    """
    timed: list[tuple[int, int, str]] = []
    for row in rows:
        text = getattr(row, "text", None)
        start = getattr(row, "start_time", None)
        end = getattr(row, "end_time", None)
        if isinstance(row, dict):
            text, start, end = (
                row.get("text"),
                row.get("start_time"),
                row.get("end_time"),
            )
        if not isinstance(start, int) or not isinstance(text, str):
            return None
        timed.append((start, end if isinstance(end, int) else start, text))
    if not timed:
        return None
    timed.sort(key=lambda t: t[0])
    out: list[str] = []
    for i, (start, end, text) in enumerate(timed):
        out.append(f"{_stamp(start)}{text.strip()}")
        nxt = timed[i + 1][0] if i + 1 < len(timed) else None
        if end > start and (nxt is None or end < nxt):
            out.append(_stamp(end))
    return "\n".join(out)


class YoutubeMusic:
    """Lyrics from music.youtube.com (licensed, often timed), through ``ytmusicapi``.

    Asked when lrclib.net has no timed lyrics for the song, or has several that
    disagree: these come from the publishers, so they settle it. No account
    is used: the song's title and artist go to the search, and the lyrics of
    the one result whose title, artist and length match are fetched.
    """

    name = "ytmusic"

    def __init__(self, client: Any = None) -> None:
        self._client = client
        self.requests = 0
        self._paused_until = 0.0
        self._failures = 0
        self._lock = threading.Lock()

    @property
    def paused_until(self) -> float:
        return self._paused_until

    def _api(self) -> Any:
        if self._client is None:
            import functools  # noqa: PLC0415

            import requests  # noqa: PLC0415
            from ytmusicapi import YTMusic  # noqa: PLC0415

            session = requests.Session()
            session.request = functools.partial(  # type: ignore[method-assign]
                session.request, timeout=TIMEOUT_S
            )
            self._client = YTMusic(requests_session=session)
        return self._client

    def _call(self, name: str, *args: Any, **kwargs: Any) -> Any:
        if time.time() < self._paused_until:
            raise LookupPaused("Lyrics lookups are paused for a while.")
        try:
            import requests  # noqa: PLC0415
        except ImportError as exc:  # ytmusicapi needs it; neither is installed
            raise LookupOffline("YouTube Music lookups are not installed.") from exc
        with self._lock:
            self.requests += 1
        try:
            result = getattr(self._api(), name)(*args, **kwargs)
        except requests.RequestException as exc:
            delay = OFFLINE_BACKOFF_S[min(self._failures, len(OFFLINE_BACKOFF_S) - 1)]
            self._failures += 1
            self._paused_until = time.time() + delay
            raise LookupOffline(str(exc)) from exc
        self._failures = 0
        return result

    def search_songs(self, words: str) -> list[tuple[Candidate, dict[str, Any]]]:
        """Songs for a search, as candidates without words yet (one request)."""
        try:
            results = self._call("search", words, filter="songs", limit=10)
        except (LookupOffline, LookupPaused):
            raise
        except Exception:  # noqa: BLE001 - the site changed shape: nothing found
            logger.debug("YouTube Music search failed", exc_info=True)
            return []
        out = []
        for result in results[:YTMUSIC_RESULTS] if isinstance(results, list) else []:
            if not isinstance(result, dict) or not result.get("videoId"):
                continue
            names = [
                str(a.get("name") or "")
                for a in result.get("artists") or []
                if isinstance(a, dict)
            ]
            duration = result.get("duration_seconds")
            album = result.get("album")
            probe = Candidate(
                provider=self.name,
                provider_id=str(result["videoId"]),
                title=str(result.get("title") or ""),
                artist=", ".join(n for n in names if n),
                album=str(album.get("name") or "") if isinstance(album, dict) else "",
                duration=float(duration)
                if isinstance(duration, (int, float))
                else None,
                plain="?",
            )
            out.append((probe, result))
        return out

    def artist_names(self, artist: str) -> list[str]:
        """What YouTube Music calls this performer: "Jay Chou" for 周杰倫."""
        try:
            results = self._call("search", artist, filter="artists", limit=3)
        except (LookupOffline, LookupPaused):
            raise
        except Exception:  # noqa: BLE001
            logger.debug("YouTube Music artist search failed", exc_info=True)
            return []
        first = results[0] if isinstance(results, list) and results else None
        name = first.get("artist") if isinstance(first, dict) else None
        return [name] if isinstance(name, str) and name else []

    def _find(self, query: Any) -> Optional[tuple[Candidate, dict[str, Any]]]:
        """The first search result that is this very recording."""
        artist = "" if query.artist_from_uploader else query.artist
        for probe, result in self.search_songs(f"{query.title} {artist}".strip()):
            if check(query, probe)[0]:
                return probe, result
        return None

    def details(self, query: Any) -> dict[str, Any]:
        """The song's page and album on YouTube Music, and the album's year.

        Two requests at most (the search, then the album). Empty when no
        result matches the song.
        """
        found = self._find(query)
        if not found:
            return {}
        probe, result = found
        album = result.get("album") if isinstance(result.get("album"), dict) else {}
        album_id = str(album.get("id") or "")
        year = str(result.get("year") or "")
        if album_id and not year:
            try:
                info = self._call("get_album", album_id)
                year = str(info.get("year") or "") if isinstance(info, dict) else ""
            except (LookupOffline, LookupPaused):
                raise
            except Exception:  # noqa: BLE001
                logger.debug("YouTube Music album failed", exc_info=True)
        return {
            "videoId": probe.provider_id,
            "album": probe.album,
            "albumId": album_id,
            "year": year if year.isdigit() and len(year) == 4 else "",
        }

    def words_of(self, probe: Candidate) -> list[Candidate]:
        """The lyrics of one search result (two requests)."""
        try:
            watch = self._call("get_watch_playlist", probe.provider_id, limit=1)
            browse_id = watch.get("lyrics") if isinstance(watch, dict) else None
            if not browse_id:
                return []
            found = self._call("get_lyrics", browse_id, timestamps=True)
        except (LookupOffline, LookupPaused):
            raise
        except Exception:  # noqa: BLE001
            logger.debug("YouTube Music lyrics failed", exc_info=True)
            return []
        if not isinstance(found, dict):
            return []
        body = found.get("lyrics")
        synced = plain = None
        if found.get("hasTimestamps") and isinstance(body, list):
            synced = lrc_from_timed(body)
        elif isinstance(body, str) and body.strip():
            plain = body
        if not (synced or plain):
            return []
        probe.synced, probe.plain = synced, plain
        return [probe]


__all__ = [
    "LRCLIB_URL",
    "LocalFolder",
    "LookupOffline",
    "LookupPaused",
    "Lrclib",
    "USER_AGENT",
    "YoutubeMusic",
    "candidate_from_lrclib",
    "lrc_from_timed",
]
