"""The live lyrics service inside the Jarvis server.

It ties the now playing reader, the lookup (local folder, LRCLIB, then
YouTube Music) and
the cache together, and streams to subscribers (the desktop buddy):

* ``snapshot`` on connect and on every song change,
* ``playback`` anchors (status, position, rate) only when the player did
  something the subscriber's own clock would not predict, or every 15 s,
* ``lyrics`` when lyrics arrive or change (offset, wrong lyrics, hidden),
* ``display`` when lyrics are switched on or off, or a full screen app is
  in front,
* ``track`` when the player's cover art for the song arrives or changes.

Song details beyond what the player says (the album's year, the song's page
on YouTube Music) are looked up only when a subscriber asks (``details``).

The reader runs only while a subscriber wants lyrics (and they are on), and
stops 30 seconds after the last one leaves. Lookups run one at a time in
their own thread; a result for a song that is no longer playing is dropped.
"""

from __future__ import annotations

import hashlib
import logging
import queue
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Optional

from openjarvis.lyrics import lrc
from openjarvis.lyrics.choose import SAME_WORDS, UNSURE, alike, choose, grams
from openjarvis.lyrics.finder import LyricsFinder, usual_performers
from openjarvis.lyrics.language import language_of
from openjarvis.lyrics.match import GUESSED_REASONS, Candidate, SongQuery, gate
from openjarvis.lyrics.normalise import (
    script_lang,
    to_simplified,
    to_traditional,
)
from openjarvis.lyrics.providers import (
    LocalFolder,
    LookupOffline,
    LookupPaused,
    Lrclib,
    YoutubeMusic,
)
from openjarvis.lyrics.store import LyricsStore, StoredLyrics
from openjarvis.media.now_playing import (
    MediaSession,
    NowPlayingReader,
    ReaderState,
    browser_site,
    is_browser,
    player_name,
    same_song,
)

logger = logging.getLogger(__name__)

PROTOCOL = 1
HEARTBEAT_S = 15.0
ANCHOR_TOLERANCE_S = 0.25
IDLE_STOP_S = 30.0
PAST_END_S = 5.0
#: Corrections bigger than this, three times the same way within two minutes, mean the
#: player's speed is not reported: the strip is hidden for that song.
DRIFT_S = 1.0
DRIFT_WINDOW_S = 120.0
#: Two copies of the lyrics this close in time look the same on screen.
SAME_TIME_MS = 300
#: An offline lookup for the song still playing is tried again this long after
#: LRCLIB's pause (1, 5, then 30 minutes; 10 after a 429) ends.
RETRY_MARGIN_S = 1.0
MAX_RETRIES = 6
DEFAULT_PROVIDERS = ("local", "lrclib", "ytmusic")

Send = Callable[[dict[str, Any]], None]


def lyrics_config() -> dict[str, Any]:
    """``[lyrics]`` in config.toml: enabled, providers, folder."""
    try:
        from openjarvis.core.user_config import config_section

        return config_section("lyrics")
    except Exception:  # noqa: BLE001 - a broken config must not stop the server
        return {}


def default_folder() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir() / "lyrics"


@dataclass
class Subscriber:
    send: Send
    want: bool = False
    client: str = ""


@dataclass
class Anchor:
    status: str = "stopped"
    position: float = 0.0
    rate: float = 1.0
    at: float = 0.0  # wall clock

    def predict(self, now: float) -> float:
        if self.status != "playing":
            return self.position
        return self.position + max(0.0, now - self.at) * self.rate


@dataclass
class LyricsState:
    status: str = "idle"
    lines: list[lrc.LyricLine] = field(default_factory=list)
    plain: str = ""
    lang: str = ""
    provider: str = ""
    lyrics_ref: str = ""
    file_offset_ms: int = 0
    song_offset_ms: int = 0
    hidden: bool = False
    #: "romanised", or "other_recording" when only the words fit this song.
    note: str = ""


@dataclass
class _Job:
    seq: int
    query: SongQuery
    song_key: str
    duration_ms: Optional[int]
    attempt: int = 0
    #: Ask the sites again, whatever is saved.
    fresh: bool = False


class LyricsService:
    def __init__(
        self,
        store: Optional[LyricsStore] = None,
        *,
        local: Optional[LocalFolder] = None,
        lrclib: Optional[Lrclib] = None,
        ytmusic: Optional[YoutubeMusic] = None,
        reader_factory: Optional[Callable[[Callable[[ReaderState], None]], Any]] = None,
        site_of: Callable[[str], str] = browser_site,
        clock: Callable[[], float] = time.time,
        idle_stop_s: float = IDLE_STOP_S,
    ) -> None:
        cfg = lyrics_config()
        self.enabled = cfg.get("enabled", True) is not False
        providers = cfg.get("providers") or list(DEFAULT_PROVIDERS)
        folder = cfg.get("folder")
        self._store = store
        self.local = (
            local
            if local is not None
            else (
                LocalFolder(Path(folder).expanduser() if folder else default_folder())
                if "local" in providers
                else None
            )
        )
        self.lrclib = (
            lrclib
            if lrclib is not None
            else (Lrclib() if "lrclib" in providers else None)
        )
        self.ytmusic = (
            ytmusic
            if ytmusic is not None
            else (_youtube_music() if "ytmusic" in providers else None)
        )
        self.finder = LyricsFinder(
            self.lrclib,
            self.ytmusic,
            known_names=lambda artist: self.store.artist_names(artist),
            remember_names=lambda a, names: self.store.save_artist_names(a, names),
        )
        self._reader_factory = reader_factory or (lambda cb: NowPlayingReader(cb))
        self._site_of = site_of
        self._clock = clock
        self._idle_stop_s = idle_stop_s
        self._retry_timer: Optional[threading.Timer] = None
        self._lock = threading.RLock()
        self._subs: list[Subscriber] = []
        self._reader: Any = None
        self._stop_timer: Optional[threading.Timer] = None
        self._transient_until = 0.0
        # Current song
        self._seq = 0
        self._session: Optional[MediaSession] = None
        self._track: Optional[dict[str, Any]] = None
        self._cover: tuple[bytes, str] = (b"", "")
        self._details_lock = threading.Lock()
        self._query: Optional[SongQuery] = None
        self._song_key = ""
        self._lyrics = LyricsState()
        #: Why the playing song was not looked up ("" when it was).
        self._skipped = ""
        self._leaving = False
        # Playback
        self._anchor = Anchor()
        self._pseq = 0
        self._drift: list[tuple[float, int]] = []
        self._drifting = False
        # Screen
        self._fullscreen = False
        self._available = True
        # Lookups
        self._jobs: "queue.Queue[_Job]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._lookup_done = threading.Event()
        self.requests_last_song = 0

    # ------------------------------------------------------------------
    # Store and settings
    # ------------------------------------------------------------------

    @property
    def store(self) -> LyricsStore:
        if self._store is None:
            self._store = LyricsStore()
        return self._store

    def settings(self) -> dict[str, Any]:
        s = self.store.settings()
        s["enabled"] = self.enabled
        s["folder"] = str(self.local.folder) if self.local and self.local.folder else ""
        return s

    def update_settings(self, **changes: Any) -> dict[str, Any]:
        before = self.store.settings()
        after = self.store.update_settings(**changes)
        with self._lock:
            if (
                after["show"] != before["show"]
                or after["hide_fullscreen"] != before["hide_fullscreen"]
            ):
                self._broadcast(self._display_msg())
            if (
                after["global_offset_ms"] != before["global_offset_ms"]
                or after["chinese"] != before["chinese"]
            ):
                self._broadcast(self._lyrics_msg())
            if after["pin"] != before["pin"] and self._reader is not None:
                self._reader.chooser.pin = after["pin"]
            if (
                after["online"]
                and not before["online"]
                and self._lyrics.status == "lookup_off"
            ):
                self._relookup()
        self._update_reader()
        return self.settings()

    # ------------------------------------------------------------------
    # Subscribers
    # ------------------------------------------------------------------

    def subscribe(self, send: Send) -> Subscriber:
        sub = Subscriber(send)
        with self._lock:
            self._subs.append(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            if sub in self._subs:
                self._subs.remove(sub)
        self._update_reader()

    def hello(self, sub: Subscriber, *, want: bool, client: str = "") -> None:
        sub.want = bool(want)
        sub.client = client[:60]
        self._update_reader()
        self.resync(sub)

    def resync(self, sub: Subscriber) -> None:
        with self._lock:
            msg = self.snapshot()
        try:
            sub.send(msg)
        except Exception:  # noqa: BLE001
            pass

    def _broadcast(self, msg: dict[str, Any]) -> None:
        for sub in list(self._subs):
            try:
                sub.send(msg)
            except Exception:  # noqa: BLE001 - a gone client is removed by its route
                pass

    # ------------------------------------------------------------------
    # Reader lifecycle
    # ------------------------------------------------------------------

    @property
    def reader_running(self) -> bool:
        return self._reader is not None and bool(
            getattr(self._reader, "running", False)
        )

    def _wanted(self) -> bool:
        if not self.enabled:
            return False
        if self._clock() < self._transient_until:
            return True
        return self.store.settings()["show"] and any(s.want for s in self._subs)

    def _update_reader(self) -> None:
        with self._lock:
            if self._wanted():
                if self._stop_timer is not None:
                    self._stop_timer.cancel()
                    self._stop_timer = None
                if self._reader is None:
                    self._reader = self._reader_factory(self._on_state)
                    self._reader.chooser.pin = self.store.settings()["pin"]
                if not self._reader.running:
                    self._reader.start()
                    logger.info("Lyrics: now playing reader started")
                self._ensure_worker()
            elif self._reader is not None and self._stop_timer is None:
                delay = self._idle_stop_s
                recently_read = (
                    self._clock() - self._transient_until < self._idle_stop_s
                )
                if (
                    not self.store.settings()["show"] or not self.enabled
                ) and not recently_read:
                    delay = 0.0
                self._stop_timer = threading.Timer(delay, self._stop_if_unwanted)
                self._stop_timer.daemon = True
                self._stop_timer.start()

    def _stop_if_unwanted(self) -> None:
        with self._lock:
            self._stop_timer = None
            if self._wanted() or self._reader is None:
                return
            reader = self._reader
            self._reader = None
            self._new_song(None, None)
        reader.stop()
        logger.info("Lyrics: now playing reader stopped")

    def shutdown(self) -> None:
        with self._lock:
            if self._stop_timer is not None:
                self._stop_timer.cancel()
            if self._retry_timer is not None:
                self._retry_timer.cancel()
            reader, self._reader = self._reader, None
        if reader is not None:
            reader.stop()
        self._jobs.put(_Job(-1, SongQuery("", "", None), "", None))
        if self.lrclib is not None:
            self.lrclib.close()

    # ------------------------------------------------------------------
    # Reader updates (reader thread)
    # ------------------------------------------------------------------

    def _on_state(self, state: ReaderState) -> None:
        with self._lock:
            change = state.change
            if change.leaving and not self._leaving:
                # The player moved on: clear the old song's lines at once.
                self._leaving = True
                if self._lyrics.lines or self._lyrics.status not in ("loading", "idle"):
                    self._lyrics = LyricsState(status="loading")
                    self._broadcast(self._lyrics_msg())
            if change.changed:
                self._leaving = False
                self._new_song(change.song, state)
            elif not change.leaving:
                self._leaving = False
            self._update_playback(state, force=change.changed)
            self._update_cover(state.session)
            full = bool(state.fullscreen)
            available = bool(state.available)
            if full != self._fullscreen or available != self._available:
                self._fullscreen = full
                self._available = available
                self._broadcast(self._display_msg())

    def _update_cover(self, s: Optional[MediaSession]) -> None:
        """The player's picture for the song often arrives after the song itself."""
        track = self._track
        if s is None or not s.cover or track is None or self._session is None:
            return
        if s.key != self._session.key or not same_song(s, self._session):
            return
        cover_id = _cover_id(s.cover)
        if cover_id == track.get("cover"):
            return
        self._cover = (s.cover, s.cover_type)
        track["cover"] = cover_id
        self._broadcast({"type": "track", "track": dict(track)})

    def cover(self) -> tuple[bytes, str]:
        """The playing song's cover art and its type; empty without one."""
        with self._lock:
            return self._cover

    def details(self) -> dict[str, Any]:
        """The playing song's year, album and YouTube Music page, when known.

        Looked up once per song (two requests), only with online lookup on,
        and kept with the song's lyrics until the cache is cleared.
        """
        with self._lock:
            key, query = self._song_key, self._query
            not_song = self._lyrics.status == "not_song"
        if not key or query is None:
            raise LookupError("Nothing is playing.")
        with self._details_lock:
            saved = self.store.details(key)
            if saved is not None:
                return {"key": key, **saved}
            if (
                not_song
                or self.ytmusic is None
                or not self.enabled
                or not self.store.settings()["online"]
            ):
                return {"key": key}
            try:
                found = self.ytmusic.details(query)
            except (LookupOffline, LookupPaused):
                return {"key": key}
            self.store.save_details(key, found)
            return {"key": key, **found}

    def _site(self, s: MediaSession) -> str:
        if s.source == "jarvis":
            return "" if s.artist else "youtube"
        if is_browser(s.app_id):
            return self._site_of(s.title) or "browser"
        return ""

    def _new_song(
        self, session: Optional[MediaSession], state: Optional[ReaderState]
    ) -> None:
        self._seq += 1
        self._session = session
        self._drift = []
        self._drifting = False
        self._anchor = Anchor()
        self.requests_last_song = 0
        self._cover = (session.cover, session.cover_type) if session else (b"", "")
        if session is None:
            self._track = None
            self._query = None
            self._song_key = ""
            self._lyrics = LyricsState(status="idle")
            self._broadcast(self.snapshot())
            self._lookup_done.set()
            return
        site = self._site(session)
        query = SongQuery.from_player(
            session.title,
            session.artist,
            session.duration,
            site=site,
            album=session.album,
            player=player_name(session.app_id),
        )
        self._query = query
        duration_ms = int(session.duration * 1000) if session.duration else None
        song = self.store.song_for(
            query.title or session.title, query.artist, duration_ms, session.album
        )
        self._song_key = song.key
        self._track = {
            "key": song.key,
            "title": query.title or session.title,
            "artist": query.artist or session.artist,
            "durationMs": duration_ms,
            "player": query.player,
            "source": session.source,
            "album": session.album,
            "cover": _cover_id(session.cover),
            # Where a browser plays it: "youtube_music", "youtube", "browser"...
            "site": site,
        }
        match = self.store.match(song.key)
        reason = None
        self._skipped = ""
        if session.position is None and session.duration is None:
            status = "no_timing"
        else:
            reason = gate(
                title=session.title,
                artist=session.artist,
                duration=session.duration,
                playing=True,  # a paused song is still worth its lyrics
                site=site,
                clean=query.clean,
            )
            if reason in GUESSED_REASONS and match and match.lyrics_id:
                reason = None  # the user asked for its lyrics before
            self._skipped = reason or ""
            status = "not_song" if reason else "loading"
        if reason:
            logger.debug("Lyrics: not looked up (%s)", reason)
        self._lyrics = LyricsState(
            status=status,
            song_offset_ms=match.offset_ms if match else 0,
            hidden=bool(match and match.hidden),
        )
        self._broadcast(self.snapshot())
        if status == "loading":
            self._lookup_done.clear()
            self._ensure_worker()
            self._jobs.put(_Job(self._seq, query, song.key, duration_ms))
        else:
            self._lookup_done.set()

    def _relookup(self, *, fresh: bool = False) -> None:
        if self._query is None or not self._song_key:
            return
        self._seq += 1
        self._lyrics = LyricsState(
            status="loading",
            song_offset_ms=self._lyrics.song_offset_ms,
            hidden=self._lyrics.hidden,
        )
        self._broadcast(self._lyrics_msg())
        duration_ms = self._track["durationMs"] if self._track else None
        self._lookup_done.clear()
        self._ensure_worker()
        self._jobs.put(
            _Job(self._seq, self._query, self._song_key, duration_ms, fresh=fresh)
        )

    def _update_playback(self, state: ReaderState, *, force: bool) -> None:
        s = self._session
        if s is None:
            return
        now = state.read_at or self._clock()
        status = {
            "playing": "playing",
            "paused": "paused",
            "changing": self._anchor.status,
        }.get(
            state.session.status if state.session is not None else "stopped", "stopped"
        )
        if state.session is None or state.session.key != s.key:
            status = "stopped"
        pos = state.position
        dur = s.duration
        if pos is None or pos < 0 or (dur is not None and pos > dur + PAST_END_S):
            status, pos = "unknown", 0.0
        rate = (
            state.session.rate
            if state.session is not None and state.session.rate > 0
            else 1.0
        )
        a = self._anchor
        predicted = a.predict(now)
        diff = (pos or 0.0) - predicted
        due = (
            force
            or status != a.status
            or abs(rate - a.rate) > 1e-3
            or abs(diff) > ANCHOR_TOLERANCE_S
            or now - a.at >= HEARTBEAT_S
        )
        if not due:
            return
        if status == "playing" and a.status == "playing" and DRIFT_S < abs(diff) < 5.0:
            sign = 1 if diff > 0 else -1
            self._drift = [d for d in self._drift if now - d[0] < DRIFT_WINDOW_S] + [
                (now, sign)
            ]
            if (
                len([d for d in self._drift if d[1] == sign]) >= 3
                and not self._drifting
            ):
                self._drifting = True
                logger.info(
                    "Lyrics: the player's timing keeps drifting; hiding for this song"
                )
                self._broadcast(self._lyrics_msg())
        self._anchor = Anchor(status, pos or 0.0, rate, now)
        self._pseq += 1
        self._broadcast(self._playback_msg())

    # ------------------------------------------------------------------
    # Lookup (worker thread)
    # ------------------------------------------------------------------

    def _ensure_worker(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(
                target=self._work, name="jarvis-lyrics-lookup", daemon=True
            )
            self._worker.start()

    def _work(self) -> None:
        while True:
            job = self._jobs.get()
            # Only the newest job matters (fast skipping through a playlist).
            try:
                while True:
                    job = self._jobs.get_nowait()
            except queue.Empty:
                pass
            if job.seq < 0:
                return
            with self._lock:
                if job.seq != self._seq:
                    continue
            try:
                result = self._find(job)
            except Exception:  # noqa: BLE001 - a lookup must never kill the service
                logger.exception("Lyrics lookup failed")
                result = LyricsState(status="none")
            with self._lock:
                if job.seq != self._seq:
                    continue
                match = self.store.match(job.song_key)
                result.song_offset_ms = match.offset_ms if match else 0
                result.hidden = bool(match and match.hidden)
                self._lyrics = result
                self._broadcast(self._lyrics_msg())
                self._lookup_done.set()
                if result.status == "offline":
                    self._retry_later(job)

    def _retry_later(self, job: _Job) -> None:
        """Look the song up again later while it is still playing (lock held)."""
        sites = [p for p in (self.lrclib, self.ytmusic) if p is not None]
        if job.attempt >= MAX_RETRIES or not sites:
            return
        if self._retry_timer is not None:
            self._retry_timer.cancel()
        retry = replace(job, attempt=job.attempt + 1)
        paused_until = min(p.paused_until for p in sites)
        wait = max(0.0, paused_until - time.time()) + RETRY_MARGIN_S
        self._retry_timer = threading.Timer(wait, self._retry, args=(retry,))
        self._retry_timer.daemon = True
        self._retry_timer.start()

    def _retry(self, job: _Job) -> None:
        with self._lock:
            if job.seq != self._seq or self._lyrics.status != "offline":
                return
            self._lookup_done.clear()
            self._jobs.put(job)

    def _find(self, job: _Job) -> LyricsState:
        """Local folder, the cache, then LRCLIB and YouTube Music (when allowed)."""
        query = job.query
        key = job.song_key
        store = self.store
        match = store.match(key)
        now = time.time()
        stored = store.candidates(key)
        local: list[Candidate] = []
        if self.local is not None:
            try:
                local = choose(query, self.local.lookup(query)).ranked
            except Exception:  # noqa: BLE001
                logger.debug("Local lyrics lookup failed", exc_info=True)
        if local:
            known = {(s.candidate.provider, s.candidate.provider_id) for s in stored}
            if any((c.provider, c.provider_id) not in known for c in local) or any(
                s.candidate.provider == "local"
                and s.candidate.provider_id not in {c.provider_id for c in local}
                for s in stored
            ):
                online = [
                    s.candidate for s in stored if s.candidate.provider != "local"
                ]
                cands = local + online
                store.save_candidates(key, cands, [_lang_of(c) for c in cands])
                stored = store.candidates(key)
        else:
            if any(s.candidate.provider == "local" for s in stored):
                online = [
                    s.candidate for s in stored if s.candidate.provider != "local"
                ]
                store.save_candidates(key, online, [_lang_of(c) for c in online])
                stored = store.candidates(key)
        if not job.fresh:
            known_words = any(s.candidate.note != UNSURE for s in stored)
            if known_words or (match and match.chosen):
                return self._choose(key, stored, job.duration_ms)
            if match and match.status == "none" and not match.expired(now):
                return LyricsState(status="none")
        if not self.store.settings()["online"]:
            return LyricsState(status="lookup_off")
        if self.lrclib is None and self.ytmusic is None:
            return LyricsState(status="none")
        found = self.finder.find(query)
        self.requests_last_song = found.requests
        if job.fresh:
            if found.offline and stored:  # nothing better to put in their place
                return self._choose(key, stored, job.duration_ms)
            store.forget_lyrics(key)
        cands = local + found.ranked + found.others
        store.save_candidates(key, cands, [_lang_of(c) for c in cands])
        if not local and not found.ranked:
            if found.offline:
                return LyricsState(status="offline")
            if "instrumental" in query.names.variants:
                return LyricsState(status="instrumental")
            store.set_match(key, None, "none")
            return LyricsState(status="none")
        return self._choose(key, store.candidates(key), job.duration_ms)

    def _choose(
        self, key: str, stored: list[StoredLyrics], duration_ms: Optional[int]
    ) -> LyricsState:
        match = self.store.match(key)
        rejected = set(match.rejected_ids) if match else set()
        usable = [
            s for s in stored if s.ref not in rejected and s.candidate.note != UNSURE
        ]
        # Picked by hand, so there is nothing left to warn about.
        picked = [
            replace(s, candidate=replace(s.candidate, note=""))
            for s in stored
            if match and s.ref == match.chosen
        ]
        chosen = {s.ref for s in picked}
        usable = picked + [s for s in usable if s.ref not in chosen]
        if not usable:
            self.store.set_match(key, None, "none")
            return LyricsState(status="none")
        for s in usable:
            state = self._state_of(s, duration_ms)
            if state is not None:
                self.store.set_match(key, s.id, state.status)
                return state
        self.store.set_match(key, None, "none")
        return LyricsState(status="none")

    @staticmethod
    def _state_of(s: StoredLyrics, duration_ms: Optional[int]) -> Optional[LyricsState]:
        """One set of lyrics ready to show, or None when nothing in it can be."""
        c = s.candidate
        parsed = None
        if c.lyricsfile:
            parsed = lrc.parse_lyricsfile(c.lyricsfile, duration_ms=duration_ms)
        if (parsed is None or not parsed.lines) and c.synced:
            try:
                parsed = lrc.parse_lrc(c.synced, duration_ms=duration_ms)
            except lrc.LyricsTooLarge:
                parsed = None
        common = {"provider": c.provider, "lyrics_ref": s.ref, "note": c.note}
        if parsed is not None and parsed.lines:
            plain = lrc.own_words(c.plain) if c.plain else lrc.plain_text(parsed)
            return LyricsState(
                status="synced",
                lines=parsed.lines,
                plain=plain,
                lang=s.lang or script_lang(plain),
                file_offset_ms=parsed.offset_ms,
                **common,
            )
        if c.plain:
            return LyricsState(
                status="plain", plain=lrc.own_words(c.plain), lang=s.lang, **common
            )
        if c.instrumental:
            return LyricsState(status="instrumental", **common)
        return None

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    def _shown_status(self) -> str:
        st = self._lyrics.status
        if st == "synced" and self._lyrics.hidden:
            return "hidden"
        if st == "synced" and self._drifting:
            return "no_timing"
        return st

    def _offset_ms(self) -> int:
        settings = self.store.settings()
        return (
            int(settings["global_offset_ms"])
            + self._lyrics.song_offset_ms
            + self._lyrics.file_offset_ms
        )

    def _lyrics_msg(self) -> dict[str, Any]:
        st = self._shown_status()
        lines = [ln.to_json() for ln in self._lyrics.lines] if st == "synced" else []
        lang, shown = self._chinese()
        for ln in lines:
            ln["text"] = shown(ln["text"])
        return {
            "type": "lyrics",
            "status": st,
            "lines": lines,
            "lang": lang,
            "offsetMs": self._offset_ms(),
            "songOffsetMs": self._lyrics.song_offset_ms,
            "provider": self._lyrics.provider,
            "hasPlain": bool(self._lyrics.plain),
            "hidden": self._lyrics.hidden,
            "note": self._lyrics.note,
            "choices": self.choices(),
        }

    def _chinese(self, lang: Optional[str] = None) -> tuple[str, Callable[[str], str]]:
        """The lyrics' ``lang`` as shown, and how to show a line of them.

        Chinese lyrics are converted to the reader's script when they chose
        one, stray characters of the other script in mostly Traditional (or
        Simplified) lyrics included; Japanese and everything else stay as
        written.
        """
        lang = (self._lyrics.lang if lang is None else lang) or ""
        want = self.store.settings().get("chinese", "as_found")
        chinese = lang.startswith("zh") or lang == "yue"
        if want == "traditional" and chinese:
            return ("zh-Hant" if lang.startswith("zh") else lang), to_traditional
        if want == "simplified" and chinese:
            return ("zh-Hans" if lang.startswith("zh") else lang), to_simplified
        return lang, lambda text: text

    def _playback_msg(self) -> dict[str, Any]:
        a = self._anchor
        return {
            "type": "playback",
            "status": a.status,
            "positionMs": int(round(a.position * 1000)),
            "rate": a.rate,
            "seq": self._pseq,
        }

    def _display_msg(self) -> dict[str, Any]:
        settings = self.store.settings()
        return {
            "type": "display",
            "show": bool(settings["show"]) and self.enabled,
            "fullscreen": bool(self._fullscreen and settings["hide_fullscreen"]),
            "available": self._available,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            display = self._display_msg()
            playback = self._playback_msg()
            # The anchor moves on to now, so a late subscriber starts in the right
            # place.
            if self._anchor.status == "playing":
                playback["positionMs"] = int(
                    round(self._anchor.predict(self._clock()) * 1000)
                )
            lyrics = self._lyrics_msg()
            return {
                "type": "snapshot",
                "v": PROTOCOL,
                "show": display["show"],
                "fullscreen": display["fullscreen"],
                "available": display["available"],
                "track": dict(self._track) if self._track else None,
                "playback": {k: v for k, v in playback.items() if k != "type"},
                "lyrics": {k: v for k, v in lyrics.items() if k != "type"},
            }

    # ------------------------------------------------------------------
    # Actions (HTTP routes, chat tool, quick commands)
    # ------------------------------------------------------------------

    def set_display(self, show: bool) -> dict[str, Any]:
        self.update_settings(show=bool(show))
        return self.snapshot()

    def nudge_offset(self, delta_ms: int) -> dict[str, Any]:
        with self._lock:
            if not self._song_key:
                raise LookupError("Nothing is playing.")
            m = self.store.set_offset(
                self._song_key, self._lyrics.song_offset_ms + int(delta_ms)
            )
            self._lyrics.song_offset_ms = m.offset_ms
            self._broadcast(self._lyrics_msg())
            return self.snapshot()

    def reset_offset(self) -> dict[str, Any]:
        with self._lock:
            if not self._song_key:
                raise LookupError("Nothing is playing.")
            self.store.set_offset(self._song_key, 0)
            self._lyrics.song_offset_ms = 0
            self._broadcast(self._lyrics_msg())
            return self.snapshot()

    def hide_song(self, hidden: bool) -> dict[str, Any]:
        with self._lock:
            if not self._song_key:
                raise LookupError("Nothing is playing.")
            self.store.set_hidden(self._song_key, hidden)
            self._lyrics.hidden = bool(hidden)
            self._broadcast(self._lyrics_msg())
            return self.snapshot()

    def wrong(self) -> dict[str, Any]:
        """Rejects the lyrics shown now; the next best show, if there are any.

        Copies with the same words at the same times go too. One with the same
        words at other times stays, as the timing may be what was wrong.
        """
        with self._lock:
            if not self._song_key:
                raise LookupError("Nothing is playing.")
            if not self._lyrics.lyrics_ref:
                raise LookupError("No lyrics are showing for this song.")
            stored = self.store.candidates(self._song_key)
            shown = self._lyrics
            for s in stored:
                if s.ref == shown.lyrics_ref or (
                    s.candidate.note != UNSURE and _same_lyrics(shown, s)
                ):
                    self.store.reject(self._song_key, s.ref)
            self._show(stored)
            return self.snapshot()

    def choices(self) -> list[dict[str, Any]]:
        """All lyrics found for the playing song, for choosing by hand."""
        with self._lock:
            if not self._song_key or self._lyrics.status in ("idle", "loading"):
                return []
            shown = self._lyrics.lyrics_ref
            out = []
            for s in self.store.candidates(self._song_key):
                c = s.candidate
                out.append(
                    {
                        "ref": s.ref,
                        "title": c.title,
                        "artist": c.artist,
                        "durationMs": int(c.duration * 1000) if c.duration else None,
                        "lang": language_of(
                            lrc.own_words(c.plain or c.synced or "")
                        ).code,
                        "timed": bool(c.synced or c.lyricsfile),
                        "note": c.note,
                        "shown": s.ref == shown,
                    }
                )
            return out

    def choose(self, ref: str) -> dict[str, Any]:
        """Shows lyrics picked from ``choices``, now and whenever this song plays."""
        with self._lock:
            if not self._song_key:
                raise LookupError("Nothing is playing.")
            stored = self.store.candidates(self._song_key)
            if ref not in {s.ref for s in stored}:
                raise LookupError("Those lyrics are not among the ones found.")
            self.store.choose(self._song_key, ref)
            self._show(stored)
            return self.snapshot()

    def look_again(self) -> dict[str, Any]:
        """Asks the sites once more, and forgets what was rejected or picked.

        Also for a video that does not look like a song: the user says it is.
        """
        with self._lock:
            if not self._song_key:
                raise LookupError("Nothing is playing.")
            if self._skipped and self._skipped not in GUESSED_REASONS:
                raise LookupError("This does not look like a song.")
            if not self.store.settings()["online"]:
                raise LookupError("Finding lyrics online is switched off.")
            self._relookup(fresh=True)
            return self.snapshot()

    def lookup(self, title: str, artist: str = "") -> dict[str, Any]:
        """The words of any song by name, playing or not (nothing is saved).

        ``status`` is "found", "none", "ambiguous" (with the ``performers`` who
        have a song of that title), "lookup_off" or "offline".
        """
        if not self.enabled or not self.store.settings()["online"]:
            return {"status": "lookup_off"}
        if not artist and " by " in title.lower():
            # "Yellow by Coldplay", unless the title itself says so: "Stand by Me".
            at = title.lower().rindex(" by ")
            split = self.lookup(title[:at], title[at + 4 :])
            if split["status"] in ("found", "instrumental", "offline"):
                return split
        query = SongQuery.from_player(title, artist, None)
        found = self.finder.find(query)
        performers: list[str] = []
        if not found.ranked and not query.performers:
            performers = usual_performers(query, found.seen)
            performers = performers or self.finder.performers(title)
            if len(performers) == 1:
                query = SongQuery.from_player(title, performers[0], None)
                found = self.finder.find(query)
        if not found.ranked:
            if found.offline:
                return {"status": "offline"}
            if performers:
                return {"status": "ambiguous", "performers": performers[:6]}
            return {"status": "none"}
        best = found.ranked[0]
        text = lrc.own_words(best.plain or best.synced or "")
        if not text:
            return {
                "status": "instrumental",
                "title": best.title,
                "artist": best.artist,
            }
        lang = _lang_of(best)
        return {
            "status": "found",
            "title": best.title,
            "artist": best.artist,
            "text": self._chinese(lang)[1](text),
            "note": best.note if best.note == "romanised" else "",
            "provider": best.provider,
        }

    def _show(self, stored: list[StoredLyrics]) -> None:
        """Puts up the best of ``stored`` for the playing song (lock held)."""
        duration_ms = self._track["durationMs"] if self._track else None
        result = self._choose(self._song_key, stored, duration_ms)
        match = self.store.match(self._song_key)
        result.song_offset_ms = match.offset_ms if match else 0
        result.hidden = bool(match and match.hidden)
        self._lyrics = result
        self._broadcast(self._lyrics_msg())

    def clear_cache(self) -> None:
        with self._lock:
            self.store.clear_cache()
            if self._session is not None:
                # The song playing now gets a fresh entry.
                session, self._session = self._session, None
                self._new_song(session, None)

    def position_ms(self) -> Optional[int]:
        """Where the song is now, with every offset applied (positive is earlier)."""
        with self._lock:
            if self._anchor.status not in ("playing", "paused"):
                return None
            return int(self._anchor.predict(self._clock()) * 1000) + self._offset_ms()

    def current(self, context: int = 2) -> dict[str, Any]:
        """The line being sung, with ``context`` lines either side."""
        with self._lock:
            track = dict(self._track) if self._track else None
            status = self._shown_status()
            lines = list(self._lyrics.lines)
            _lang, shown = self._chinese()
        pos = self.position_ms()
        idx = None
        if lines and pos is not None:
            for i, ln in enumerate(lines):
                if ln.start_ms <= pos:
                    idx = i
                else:
                    break
        out: dict[str, Any] = {
            "track": track,
            "status": status,
            "line": None,
            "before": [],
            "after": [],
        }
        if lines and idx is not None:
            out["line"] = shown(lines[idx].text)
            out["before"] = [
                shown(ln.text) for ln in lines[max(0, idx - context) : idx]
            ]
            out["after"] = [shown(ln.text) for ln in lines[idx + 1 : idx + 1 + context]]
        elif lines:
            out["after"] = [shown(ln.text) for ln in lines[:context]]
        return out

    def full_text(self) -> dict[str, Any]:
        with self._lock:
            track = dict(self._track) if self._track else None
            text = self._lyrics.plain or "\n".join(ln.text for ln in self._lyrics.lines)
            text = self._chinese()[1](text)
            return {
                "track": track,
                "status": self._lyrics.status,
                "note": self._lyrics.note,
                "text": text,
            }

    def read_now(self, timeout: float = 6.0) -> None:
        """Makes sure the playing song and its lyrics are known (for the chat tool)."""
        with self._lock:
            running = self.reader_running
            self._transient_until = self._clock() + timeout + 1.0
        if not running:
            self._lookup_done.clear()
        self._update_reader()
        deadline = time.monotonic() + timeout
        # Let the reader see the song (it settles after 0.6 s), then wait for its
        # lookup.
        while time.monotonic() < deadline:
            with self._lock:
                settled = (
                    self._reader is not None
                    and getattr(self._reader, "tracker", None) is not None
                    and (self._reader.tracker._started)
                )
            if settled:
                break
            time.sleep(0.1)
        self._lookup_done.wait(max(0.0, deadline - time.monotonic()))
        with self._lock:
            self._transient_until = self._clock()
        # Stops 30 s from now unless the buddy wants lyrics too.
        self._update_reader()


def _same_lyrics(shown: LyricsState, other: StoredLyrics) -> bool:
    """The same words, starting and ending at the same moments."""
    state = LyricsService._state_of(other, None)
    if state is None or alike(grams(shown.plain), grams(state.plain)) < SAME_WORDS:
        return False
    if not state.lines or not shown.lines:
        return not state.lines
    return all(
        abs(shown.lines[i].start_ms - state.lines[i].start_ms) < SAME_TIME_MS
        for i in (0, -1)
    )


def _youtube_music() -> Optional[YoutubeMusic]:
    """None when ``ytmusicapi`` is not installed (the ``lyrics`` extra has it)."""
    try:
        import ytmusicapi  # noqa: F401, PLC0415
    except ImportError:
        return None
    return YoutubeMusic()


def _cover_id(data: bytes) -> str:
    """A short name for a picture, so clients fetch it only when it changes."""
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()[:12] if data else ""


def _lang_of(c: Candidate) -> str:
    return script_lang((c.plain or c.synced or "")[:2000])


_SERVICE: Optional[LyricsService] = None
_SERVICE_LOCK = threading.Lock()


def get_service() -> LyricsService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = LyricsService()
        return _SERVICE


def service_if_started() -> Optional[LyricsService]:
    return _SERVICE


def shutdown_service() -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        svc, _SERVICE = _SERVICE, None
    if svc is not None:
        svc.shutdown()


__all__ = [
    "LyricsService",
    "PROTOCOL",
    "get_service",
    "lyrics_config",
    "service_if_started",
    "shutdown_service",
]
