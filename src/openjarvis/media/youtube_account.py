"""The user's own YouTube playlists, through Google's YouTube Data API.

The sign-in is separate from the other Google connectors and may only manage
YouTube. It is kept in ``connectors/youtube.json``. It is used for playlists,
never for finding or playing audio.

YouTube allows 10,000 units a day: reading 50 entries costs 1, a change 50.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterator, Optional
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from openjarvis.connectors import google_auth, oauth
from openjarvis.media import youtube_music
from openjarvis.media.youtube_music import MAX_TRACKS, playlist_id, playlist_link

logger = logging.getLogger(__name__)

API = "https://www.googleapis.com/youtube/v3/"
SCOPE = "https://www.googleapis.com/auth/youtube"
TIMEOUT_S = 20.0
SIGN_IN_S = 600.0
_PAGE = 50
_MAX_LISTS = 200
# Changes made here are put into what is kept, so only changes made elsewhere wait.
_KEEP_S = 300.0
_LENGTH_RE = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")
_VIDEO_RE = re.compile(r"[A-Za-z0-9_-]{6,20}")


class AccountProblem(ValueError):
    """Something the user can read and act on."""


class SignInNeeded(AccountProblem):
    pass


class PlaylistGone(AccountProblem):
    pass


_PROBLEMS = {
    "quotaExceeded": "YouTube allows no more changes today. Try again tomorrow.",
    "playlistNotFound": "That playlist is no longer on YouTube.",
    "playlistItemNotFound": "That song is no longer in the playlist.",
    "videoNotFound": "YouTube no longer has that song.",
    "videoAlreadyInPlaylist": "That song is already in the playlist.",
    "playlistContainsMaximumNumberOfVideos": "That playlist is full.",
    "manualSortRequired": "YouTube sorts this playlist by itself. "
    "Set its order to Manual on YouTube to move songs.",
    "channelNotFound": "That Google account has no YouTube channel yet. "
    "Open YouTube once with it, then sign in again.",
    "youtubeSignupRequired": "That Google account has no YouTube channel yet. "
    "Open YouTube once with it, then sign in again.",
}
_NOT_ENABLED = {"accessNotConfigured", "SERVICE_DISABLED"}
NOT_ENABLED = "Switch on YouTube Data API v3 in your Google project, then try again."
_SCOPE_MISSING = {"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}


def _reasons(response: httpx.Response) -> list[str]:
    try:
        error = response.json()["error"]
        found = [*error.get("errors", []), *error.get("details", [])]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []
    return [str(e["reason"]) for e in found if isinstance(e, dict) and e.get("reason")]


def _seconds(length: str) -> Optional[int]:
    match = _LENGTH_RE.fullmatch(length or "")
    if not match:
        return None
    days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    # A live stream has no length.
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds or None


def _cover(snippet: dict[str, Any]) -> str:
    pictures = snippet.get("thumbnails") or {}
    for size in ("medium", "default", "high"):
        url = str((pictures.get(size) or {}).get("url") or "")
        # A playlist with nothing in it has a grey picture with three dots.
        if url.startswith("https://") and "no_thumbnail" not in url:
            return url
    return ""


def _video_id(page: str) -> str:
    parts = urlsplit(page)
    if parts.hostname == "youtu.be":
        found = parts.path[1:]
    elif parts.hostname and parts.hostname.endswith("youtube.com"):
        found = parse_qs(parts.query).get("v", [""])[0]
    else:
        found = ""
    if not _VIDEO_RE.fullmatch(found):
        raise AccountProblem("That is not the link of a song on YouTube.")
    return found


class _SignIn:
    """One visit to Google's page, until it sends the browser back here."""

    def __init__(self, client_id: str, done: Callable[["_SignIn", str], None]) -> None:
        self.state = secrets.token_urlsafe(24)
        self.verifier = secrets.token_urlsafe(48)
        self.over = threading.Event()
        self._used = threading.Lock()
        attempt = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                asked = parse_qs(urlsplit(self.path).query)
                right = asked.get("state") == [attempt.state]
                if (
                    not right
                    or attempt.over.is_set()
                    or not attempt._used.acquire(blocking=False)
                ):
                    self.send_error(404)
                    return
                code = asked.get("code", [""])[0]
                text = (
                    "Signed in. You can close this tab and go back to Koi."
                    if code
                    else "Not signed in. You can close this tab."
                )
                try:
                    done(attempt, code)
                except (AccountProblem, httpx.HTTPError, RuntimeError):
                    text = "The sign-in did not work. Koi's Music page says why."
                finally:
                    attempt.over.set()
                page = (
                    "<!doctype html><html lang=en><meta charset=utf-8>"
                    "<title>Koi</title>"
                    "<body style='font:18px system-ui;padding:3rem'><p>" + text
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

            def log_message(self, *args: Any) -> None:
                """The address holds the sign-in code, so nothing is logged."""

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._server.timeout = 0.5
        self.redirect = f"http://127.0.0.1:{self._server.server_port}/"
        challenge = hashlib.sha256(self.verifier.encode()).digest()
        self.url = (
            oauth.OAUTH_PROVIDERS["google"].auth_endpoint
            + "?"
            + urlencode(
                {
                    "client_id": client_id,
                    "redirect_uri": self.redirect,
                    "response_type": "code",
                    "scope": SCOPE,
                    "access_type": "offline",
                    "prompt": "consent",
                    "state": self.state,
                    "code_challenge": base64.urlsafe_b64encode(challenge)
                    .decode()
                    .rstrip("="),
                    "code_challenge_method": "S256",
                }
            )
        )
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        until = time.monotonic() + SIGN_IN_S
        with self._server:
            while not self.over.is_set() and time.monotonic() < until:
                self._server.handle_request()
        self.over.set()


class Account:
    def __init__(self, path: Optional[Path] = None) -> None:
        self._given_path = path
        self._lock = threading.RLock()
        self._refreshing = threading.Lock()
        self._attempt: Optional[_SignIn] = None
        self._problem = ""
        self._lists: Optional[tuple[float, list[dict[str, Any]]]] = None
        self._opened: dict[str, tuple[float, dict[str, Any]]] = {}

    @property
    def path(self) -> Path:
        if self._given_path is not None:
            return self._given_path
        from openjarvis.core.paths import get_config_dir

        return get_config_dir() / "connectors" / "youtube.json"

    # -- signing in --------------------------------------------------------

    def _client(self) -> Optional[tuple[str, str]]:
        return oauth.get_client_credentials(oauth.OAUTH_PROVIDERS["google"])

    def signed_in(self) -> bool:
        return bool((oauth.load_tokens(str(self.path)) or {}).get("refresh_token"))

    def status(self) -> dict[str, Any]:
        tokens = oauth.load_tokens(str(self.path)) or {}
        client = self._client()
        attempt = self._attempt
        return {
            # Without a Google project of the user's own there is nothing to sign in to.
            "configured": client is not None,
            "signedIn": bool(tokens.get("refresh_token")),
            "name": str(tokens.get("channel") or ""),
            "waiting": attempt is not None and not attempt.over.is_set(),
            "problem": self._problem,
            "project": client[0].split("-")[0] if client else "",
        }

    def sign_in(self) -> str:
        """Google's page to open in the browser. A newer call replaces an older one."""
        client = self._client()
        if client is None:
            raise AccountProblem(
                "Connect a Google source on Jarvis's Data Sources page first."
            )
        with self._lock:
            if self._attempt is not None:
                self._attempt.over.set()
            self._problem = ""
            self._attempt = _SignIn(client[0], self._come_back)
            return self._attempt.url

    def _come_back(self, attempt: _SignIn, code: str) -> None:
        try:
            if not code:
                raise AccountProblem("The sign-in was cancelled.")
            self._exchange(attempt, code)
        except AccountProblem as exc:
            self._problem = str(exc)
            raise
        except (httpx.HTTPError, RuntimeError):
            self._problem = "Google did not accept the sign-in. Try again."
            raise

    def _exchange(self, attempt: _SignIn, code: str) -> None:
        client_id, client_secret = self._client() or ("", "")
        answer = httpx.post(
            oauth.OAUTH_PROVIDERS["google"].token_endpoint,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": attempt.redirect,
                "grant_type": "authorization_code",
                "code_verifier": attempt.verifier,
            },
            timeout=TIMEOUT_S,
        )
        answer.raise_for_status()
        tokens = answer.json()
        access = oauth.require_access_token(tokens)
        if SCOPE not in str(tokens.get("scope") or SCOPE).split():
            raise AccountProblem(
                "Koi was not allowed to manage YouTube. "
                "Sign in again and tick the box for YouTube."
            )
        if not tokens.get("refresh_token"):
            raise RuntimeError("Google sent no refresh token")
        with self._lock:
            self._forget()
            oauth.save_tokens(
                str(self.path),
                {
                    "access_token": access,
                    "refresh_token": tokens["refresh_token"],
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
            )
        try:
            self.playlists()
        except (AccountProblem, RuntimeError):
            logger.info("Signed in, but the playlists could not be read yet")

    def _named(self, name: str) -> None:
        with self._refreshing:
            saved = oauth.load_tokens(str(self.path)) or {}
            if saved.get("refresh_token") and saved.get("channel") != name:
                oauth.save_tokens(str(self.path), {**saved, "channel": name})

    def sign_out(self) -> None:
        """Forget the sign-in here.

        Google is not told: it would end the Calendar and Gmail sign-ins too.
        """
        with self._lock:
            if self._attempt is not None:
                self._attempt.over.set()
            self._problem = ""
            self._forget()
            oauth.delete_tokens(str(self.path))

    def _forget(self) -> None:
        self._lists = None
        self._opened = {}

    # -- YouTube -----------------------------------------------------------

    def _ask(
        self,
        method: str,
        what: str,
        body: Optional[dict[str, Any]] = None,
        **query: Any,
    ) -> dict[str, Any]:
        path = str(self.path)
        token = google_auth.current_access_token(path)
        if not token:
            raise SignInNeeded("Sign in with Google to see your playlists.")
        for again in (True, False):
            try:
                answer = httpx.request(
                    method,
                    API + what,
                    params=query,
                    json=body,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=TIMEOUT_S,
                )
            except httpx.HTTPError as exc:
                raise RuntimeError(f"network: {type(exc).__name__}") from exc
            if answer.status_code != 401 or not again:
                break
            token = self._refresh(path, token)
        if answer.is_success:
            return answer.json() if answer.content else {}
        raise self._explain(answer)

    def _refresh(self, path: str, old: str) -> str:
        with self._refreshing:
            now = google_auth.current_access_token(path)
            if now and now != old:
                return now
            try:
                return google_auth.refresh_access_token(path)
            except httpx.HTTPError as exc:
                raise RuntimeError(f"network: {type(exc).__name__}") from exc
            except google_auth.GoogleAuthError as exc:
                if "invalid_grant" not in str(exc):
                    raise RuntimeError("Google: no new access token") from None
                self.sign_out()
                self._problem = "Your Google sign-in has run out. Sign in again."
                raise SignInNeeded(self._problem) from None

    @staticmethod
    def _explain(answer: httpx.Response) -> Exception:
        reasons = _reasons(answer)
        logger.info("YouTube answered %s %s", answer.status_code, reasons)
        if _NOT_ENABLED & set(reasons):
            return AccountProblem(NOT_ENABLED)
        if _SCOPE_MISSING & set(reasons) or answer.status_code == 401:
            return SignInNeeded("Sign in with Google again to manage your playlists.")
        for reason in reasons:
            if reason == "playlistNotFound":
                return PlaylistGone(_PROBLEMS[reason])
            if reason in _PROBLEMS:
                return AccountProblem(_PROBLEMS[reason])
        if answer.status_code == 403:
            return AccountProblem("YouTube does not allow that for this playlist.")
        return AccountProblem("YouTube could not do that. Try again in a moment.")

    def _pages(self, what: str, most: int, **query: Any) -> Iterator[dict[str, Any]]:
        got = 0
        while got < most:
            found = self._ask("GET", what, maxResults=_PAGE, **query)
            items = found.get("items") or []
            yield from items[: most - got]
            got += len(items)
            if not items or not found.get("nextPageToken"):
                return
            query["pageToken"] = found["nextPageToken"]

    # -- playlists ---------------------------------------------------------

    def playlists(self) -> list[dict[str, Any]]:
        """The user's playlists, with the videos they liked first."""
        with self._lock:
            if self._lists and time.monotonic() < self._lists[0]:
                return self._lists[1]
        out = []
        channel = self._ask(
            "GET", "channels", part="snippet,contentDetails", mine="true"
        )
        for item in channel.get("items") or []:
            self._named(str(item["snippet"].get("title") or "")[:200])
            likes = item["contentDetails"].get("relatedPlaylists", {}).get("likes")
            if likes:
                out.append(self._entry(likes, "Liked on YouTube", "", None, False))
        for item in self._pages(
            "playlists", _MAX_LISTS, part="snippet,contentDetails", mine="true"
        ):
            snippet = item["snippet"]
            count = item.get("contentDetails", {}).get("itemCount")
            name = str(snippet.get("title") or "Playlist")[:200]
            out.append(self._entry(item["id"], name, _cover(snippet), count, True))
        with self._lock:
            self._lists = (time.monotonic() + _KEEP_S, out)
            self._problem = ""
        return out

    @staticmethod
    def _entry(
        wanted: str, name: str, cover: str, count: Optional[int], editable: bool
    ) -> dict[str, Any]:
        return {
            "name": name,
            "link": playlist_link(wanted),
            "cover": cover,
            "count": count,
            "editable": editable,
        }

    def _own(self, link: str) -> Optional[dict[str, Any]]:
        wanted = playlist_id(link)
        return next(
            (p for p in self.playlists() if playlist_id(p["link"]) == wanted), None
        )

    def playlist(self, link: str) -> Optional[dict[str, Any]]:
        """One of the user's playlists with its songs, or None for anyone else's."""
        own = self._own(link)
        if own is None:
            return None
        wanted = playlist_id(link)
        with self._lock:
            until, kept = self._opened.get(wanted, (0.0, None))
            if kept is not None and time.monotonic() < until:
                return kept
        items = list(
            self._pages(
                "playlistItems",
                MAX_TRACKS,
                part="snippet,contentDetails",
                playlistId=wanted,
            )
        )
        found = {**own, "tracks": self._songs(items)}
        with self._lock:
            self._opened[wanted] = (time.monotonic() + _KEEP_S, found)
        return found

    def _songs(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The entries that can still be played; `position` counts the others too."""
        ids = [i["contentDetails"]["videoId"] for i in items]
        lengths: dict[str, Optional[int]] = {}
        for at in range(0, len(ids), _PAGE):
            found = self._ask(
                "GET",
                "videos",
                part="contentDetails",
                id=",".join(ids[at : at + _PAGE]),
            )
            for video in found.get("items") or []:
                lengths[video["id"]] = _seconds(video["contentDetails"].get("duration"))
        out = []
        for item, video in zip(items, ids):
            if video not in lengths:
                continue
            snippet = item["snippet"]
            artist = str(snippet.get("videoOwnerChannelTitle") or "")
            out.append(
                {
                    "title": str(snippet.get("title") or "")[:300],
                    "artist": artist.removesuffix(" - Topic")[:200],
                    "duration": lengths[video],
                    "page": f"https://music.youtube.com/watch?v={video}",
                    "cover": _cover(snippet),
                    "item": item["id"],
                    "position": int(snippet.get("position") or 0),
                }
            )
        return out

    def _tracks(self, entry: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            return (self.playlist(entry["link"]) or {}).get("tracks", [])
        except PlaylistGone:
            return []

    def find(self, words: str) -> list[dict[str, Any]]:
        """Songs in the user's playlists whose title or artist has all the words."""
        wanted = words.casefold().split()
        out: dict[str, dict[str, Any]] = {}
        lists = self.playlists()
        with ThreadPoolExecutor(4) as pool:
            opened = list(pool.map(self._tracks, lists))
        for entry, tracks in zip(lists, opened):
            for track in tracks:
                text = f"{track['title']} {track['artist']}".casefold()
                if all(word in text for word in wanted):
                    out.setdefault(track["page"], {**track, "playlist": entry["name"]})
        return list(out.values())[:100]

    # -- changes -----------------------------------------------------------

    def _to_change(self, link: str) -> dict[str, Any]:
        found = self.playlist(link)
        if found is None or not found["editable"]:
            raise AccountProblem("Only your own playlists can be changed.")
        return found

    def _changed(self, found: dict[str, Any], tracks: list[dict[str, Any]], more: int):
        """Keep the new order: YouTube can give the old one for a while."""
        tracks = sorted(tracks, key=lambda t: t["position"])
        count = found.get("count")
        new = {
            **found,
            "tracks": tracks,
            "count": None if count is None else max(0, count + more),
        }
        with self._lock:
            until = time.monotonic() + _KEEP_S
            self._opened[playlist_id(found["link"])] = (until, new)
            if self._lists:
                entry = {k: v for k, v in new.items() if k != "tracks"}
                lists = [
                    entry if p["link"] == new["link"] else p for p in self._lists[1]
                ]
                self._lists = (self._lists[0], lists)
        return new

    def add(
        self, link: str, page: str, position: Optional[int] = None
    ) -> dict[str, Any]:
        """Put a song at the end of a playlist, or back in its old place."""
        found = self._to_change(link)
        snippet: dict[str, Any] = {
            "playlistId": playlist_id(link),
            "resourceId": {"kind": "youtube#video", "videoId": _video_id(page)},
        }
        if position is not None:
            snippet["position"] = position
        item = self._ask(
            "POST",
            "playlistItems",
            {"snippet": snippet},
            part="snippet,contentDetails",
        )
        songs = self._songs([item])
        at = int(item["snippet"].get("position") or 0)
        rest = [
            {**t, "position": t["position"] + (t["position"] >= at)}
            for t in found["tracks"]
        ]
        return self._changed(found, rest + songs, 1)

    def remove(self, link: str, item: str) -> dict[str, Any]:
        found = self._to_change(link)
        track = self._track(found, item)
        self._ask("DELETE", "playlistItems", id=item)
        rest = [
            {**t, "position": t["position"] - (t["position"] > track["position"])}
            for t in found["tracks"]
            if t["item"] != item
        ]
        return self._changed(found, rest, -1)

    def move(self, link: str, item: str, to: int) -> dict[str, Any]:
        """Move a song to the place of another; *to* is that song's `position`."""
        found = self._to_change(link)
        track = self._track(found, item)
        at = track["position"]
        if to == at:
            return found
        self._ask(
            "PUT",
            "playlistItems",
            {
                "id": item,
                "snippet": {
                    "playlistId": playlist_id(link),
                    "resourceId": {
                        "kind": "youtube#video",
                        "videoId": _video_id(track["page"]),
                    },
                    "position": to,
                },
            },
            part="snippet",
        )
        step = -1 if to > at else 1
        low, high = min(at, to), max(at, to)
        tracks = []
        for t in found["tracks"]:
            place = t["position"]
            if t["item"] == item:
                place = to
            elif low <= place <= high:
                place += step
            tracks.append({**t, "position": place})
        return self._changed(found, tracks, 0)

    @staticmethod
    def _track(found: dict[str, Any], item: str) -> dict[str, Any]:
        for track in found["tracks"]:
            if track["item"] == item:
                return track
        raise AccountProblem(_PROBLEMS["playlistItemNotFound"])


_ACCOUNT = Account()


def get_account() -> Account:
    return _ACCOUNT


def open_playlist(link: str) -> dict[str, Any]:
    """A playlist with its songs: the user's own, or anyone's that is not private."""
    account = get_account()
    problem: Optional[Exception] = None
    if playlist_id(link) and account.signed_in():
        try:
            found = account.playlist(link)
            if found is not None:
                return found
        except (AccountProblem, RuntimeError) as exc:
            problem = exc
    try:
        return youtube_music.get_catalogue().playlist(link)
    except RuntimeError:
        if problem is not None:
            raise problem from None
        raise


__all__ = ["Account", "AccountProblem", "SignInNeeded", "get_account", "open_playlist"]
