"""Songs and public playlists on YouTube Music, through ``ytmusicapi``.

No account is used. Every song is a plain dict: title, artist, duration in
seconds (or None), page (its link) and cover (a picture's link, or empty).
"""

from __future__ import annotations

import functools
import re
import threading
import time
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

TIMEOUT_S = 15.0
RESULTS = 20
MAX_TRACKS = 1000
# Opening a playlist and then playing it asks once.
_KEEP_S = 300.0
_COVER_WIDTH = 120
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
_LIST_ID_RE = re.compile(r"[A-Za-z0-9_-]{2,100}")


def playlist_link(playlist_id: str) -> str:
    return f"https://music.youtube.com/playlist?list={playlist_id}"


def playlist_id(link: str) -> str:
    """The id in a playlist's link, or empty when *link* is something else."""
    try:
        parts = urlsplit(link.strip())
    except ValueError:
        return ""
    if parts.hostname not in _HOSTS or parts.path != "/playlist":
        return ""
    found = parse_qs(parts.query).get("list", [""])[0]
    return found if _LIST_ID_RE.fullmatch(found) else ""


def _cover(item: dict[str, Any]) -> str:
    pictures = [
        p
        for p in item.get("thumbnails") or []
        if isinstance(p, dict) and str(p.get("url")).startswith("https://")
    ]
    if not pictures:
        return ""
    return min(pictures, key=lambda p: abs(int(p.get("width") or 0) - _COVER_WIDTH))[
        "url"
    ]


def song(item: dict[str, Any]) -> Optional[dict[str, Any]]:
    """One song of an answer, or None when it cannot be played."""
    video = item.get("videoId")
    title = item.get("title")
    if not video or not title or item.get("isAvailable") is False:
        return None
    names = [str(a.get("name") or "") for a in item.get("artists") or []]
    length = item.get("duration_seconds")
    return {
        "title": str(title)[:300],
        "artist": ", ".join(name for name in names if name)[:200],
        "duration": int(length) if isinstance(length, (int, float)) else None,
        "page": f"https://music.youtube.com/watch?v={video}",
        "cover": _cover(item),
    }


class Catalogue:
    """Looks things up; nothing plays from here."""

    def __init__(self, client: Any = None) -> None:
        self._client = client
        self._lock = threading.Lock()
        self._recent: tuple[str, float, dict[str, Any]] = ("", 0.0, {})

    def _api(self) -> Any:
        with self._lock:
            if self._client is None:
                try:
                    import requests
                    from ytmusicapi import YTMusic
                except ImportError:
                    raise FileNotFoundError(
                        "YouTube Music search is not installed. "
                        "Run scripts\\setup.ps1 to add it."
                    ) from None
                session = requests.Session()
                session.request = functools.partial(  # type: ignore[method-assign]
                    session.request, timeout=TIMEOUT_S
                )
                self._client = YTMusic(requests_session=session)
            return self._client

    def _ask(self, name: str, *args: Any, **kwargs: Any) -> Any:
        api = self._api()
        try:
            return getattr(api, name)(*args, **kwargs)
        except OSError as exc:
            raise RuntimeError(f"network: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - answers change without notice
            raise RuntimeError(f"YouTube Music: {exc}") from exc

    def songs(self, words: str) -> list[dict[str, Any]]:
        found = self._ask("search", words, filter="songs", limit=RESULTS)
        return [s for s in map(song, found[:RESULTS]) if s]

    def playlists(self, words: str) -> list[dict[str, Any]]:
        out = []
        found = self._ask("search", words, filter="playlists", limit=RESULTS)
        for item in found[:RESULTS]:
            browse = str(item.get("browseId") or "")
            if not browse.startswith("VL") or not item.get("title"):
                continue
            out.append(
                {
                    "name": str(item["title"])[:200],
                    "by": str(item.get("author") or "")[:200],
                    "link": playlist_link(browse[2:]),
                    "cover": _cover(item),
                }
            )
        return out

    def playlist(self, link: str) -> dict[str, Any]:
        """A public or unlisted playlist with its songs."""
        wanted = playlist_id(link)
        if not wanted:
            raise ValueError("That is not a link to a YouTube Music playlist.")
        recent, until, kept = self._recent
        if recent == wanted and time.monotonic() < until:
            return kept
        found = self._ask("get_playlist", wanted, limit=MAX_TRACKS)
        playlist = {
            "name": str(found.get("title") or "Playlist")[:200],
            "link": playlist_link(wanted),
            "cover": _cover(found),
            "tracks": [s for s in map(song, found.get("tracks") or []) if s],
        }
        self._recent = (wanted, time.monotonic() + _KEEP_S, playlist)
        return playlist


_CATALOGUE = Catalogue()


def get_catalogue() -> Catalogue:
    return _CATALOGUE


__all__ = [
    "Catalogue",
    "get_catalogue",
    "playlist_id",
    "playlist_link",
    "song",
]
