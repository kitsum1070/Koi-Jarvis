"""The lyrics cache: songs, fetched lyrics, the match per song, and live settings.

``~/.openjarvis/lyrics.db`` holds a listening history (song titles), so
"Clear saved lyrics" empties everything but the settings. A cache that
cannot be opened is moved aside and rebuilt.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from openjarvis.lyrics.match import Candidate
from openjarvis.lyrics.normalise import fold

logger = logging.getLogger(__name__)

#: A "none found" answer is trusted this long; user choices never expire.
NONE_FOUND_TTL_S = 7 * 24 * 3600
#: The same song: same folded title and artist, length within this.
SAME_SONG_MS = 2000

DEFAULT_SETTINGS: dict[str, Any] = {
    # Show the line being sung under the buddy.
    "show": True,
    # Decision D1: online lookup is off until switched on.
    "online": False,
    # Positive shows lyrics earlier; -1000 to 1000.
    "global_offset_ms": 0,
    "hide_fullscreen": True,
    # Chinese lyrics as found, or shown in Traditional or Simplified characters.
    "chinese": "as_found",
    # Follow one player only (part of its app id); used by the silent test player.
    "pin": "",
}
CHINESE_SCRIPTS = ("as_found", "traditional", "simplified")
GLOBAL_OFFSET_LIMIT_MS = 1000
SONG_OFFSET_LIMIT_MS = 10_000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    artist TEXT NOT NULL,
    album TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER,
    ftitle TEXT NOT NULL,
    fartist TEXT NOT NULL,
    last_played REAL
);
CREATE INDEX IF NOT EXISTS songs_folded ON songs (ftitle, fartist);
CREATE TABLE IF NOT EXISTS lyrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    song_key TEXT NOT NULL,
    rank INTEGER NOT NULL DEFAULT 0,
    provider TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    artist TEXT NOT NULL DEFAULT '',
    album TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER,
    synced TEXT,
    plain TEXT,
    lyricsfile TEXT,
    word_sync INTEGER NOT NULL DEFAULT 0,
    instrumental INTEGER NOT NULL DEFAULT 0,
    lang TEXT NOT NULL DEFAULT '',
    fetched_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS lyrics_song ON lyrics (song_key, rank);
CREATE TABLE IF NOT EXISTS matches (
    song_key TEXT PRIMARY KEY,
    lyrics_id INTEGER,
    status TEXT NOT NULL DEFAULT '',
    checked_at REAL,
    offset_ms INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    rejected_ids TEXT NOT NULL DEFAULT '[]',
    chosen TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS details (
    song_key TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS artists (
    fartist TEXT PRIMARY KEY,
    names TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
"""
#: Raised when the rules for choosing lyrics change (choose.py): lyrics chosen by
#: older rules are looked up again the next time their song plays.
RULES = 2
#: Song details found missing are asked for again after this long.
DETAILS_NONE_TTL_S = 7 * 24 * 3600.0
#: A performer's other names hardly ever change.
ARTIST_TTL_S = 90 * 24 * 3600.0
ARTIST_NONE_TTL_S = 7 * 24 * 3600.0


@dataclass
class Song:
    key: str
    title: str
    artist: str
    duration_ms: Optional[int]


@dataclass
class StoredLyrics:
    id: int
    song_key: str
    rank: int
    candidate: Candidate
    lang: str = ""

    @property
    def ref(self) -> str:
        return f"{self.candidate.provider}:{self.candidate.provider_id}"


@dataclass
class Match:
    song_key: str
    lyrics_id: Optional[int] = None
    status: str = ""
    checked_at: Optional[float] = None
    offset_ms: int = 0
    hidden: bool = False
    #: "provider:provider_id" of lyrics the user marked wrong for this song.
    rejected_ids: list[str] = field(default_factory=list)
    #: The lyrics the user picked for this song, over whatever ranks first.
    chosen: str = ""

    def expired(self, now: float) -> bool:
        if self.status in ("none", ""):
            return self.checked_at is None or now - self.checked_at > NONE_FOUND_TTL_S
        return False


def _default_path() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir() / "lyrics.db"


def song_key(ftitle: str, fartist: str, duration_ms: Optional[int]) -> str:
    raw = f"{ftitle}|{fartist}|{duration_ms or 0}"
    return hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]


class LyricsStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or _default_path()
        self._lock = threading.RLock()
        self._conn = self._open()

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            conn = sqlite3.connect(str(self.path), check_same_thread=False)
            conn.executescript(_SCHEMA)
            conn.execute("SELECT count(*) FROM songs").fetchone()
            self._upgrade(conn)
            return conn
        except sqlite3.DatabaseError:
            logger.warning("The lyrics cache was unreadable; starting a new one")
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            broken = self.path.with_suffix(f".corrupt-{int(time.time())}")
            try:
                self.path.replace(broken)
            except OSError:
                self.path.unlink(missing_ok=True)
            conn = sqlite3.connect(str(self.path), check_same_thread=False)
            conn.executescript(_SCHEMA)
            self._upgrade(conn)
            return conn

    @staticmethod
    def _upgrade(conn: sqlite3.Connection) -> None:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(lyrics)")}
        if "note" not in columns:
            conn.execute("ALTER TABLE lyrics ADD COLUMN note TEXT NOT NULL DEFAULT ''")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(matches)")}
        if "chosen" not in columns:
            conn.execute(
                "ALTER TABLE matches ADD COLUMN chosen TEXT NOT NULL DEFAULT ''"
            )
        row = conn.execute("SELECT value FROM meta WHERE key = 'rules'").fetchone()
        if row is None or int(row[0]) < RULES:
            # A song whose timing was set, or whose lyrics were corrected by hand,
            # keeps what it has: the timing belongs to those very lyrics.
            conn.execute(
                "DELETE FROM lyrics WHERE song_key NOT IN (SELECT song_key FROM "
                "matches WHERE offset_ms != 0 OR rejected_ids != '[]' "
                "OR chosen != '')"
            )
            conn.execute("UPDATE matches SET status = '' WHERE status = 'none'")
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('rules', ?)",
                (str(RULES),),
            )
        conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- settings ---------------------------------------------------------

    def settings(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM meta").fetchall()
        out = dict(DEFAULT_SETTINGS)
        for key, value in rows:
            if key in DEFAULT_SETTINGS:
                try:
                    out[key] = json.loads(value)
                except ValueError:
                    pass
        return out

    def update_settings(self, **changes: Any) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in changes.items():
            if key not in DEFAULT_SETTINGS or value is None:
                continue
            if key == "global_offset_ms":
                value = max(
                    -GLOBAL_OFFSET_LIMIT_MS, min(GLOBAL_OFFSET_LIMIT_MS, int(value))
                )
            elif key == "pin":
                value = str(value)[:200]
            elif key == "chinese":
                if value not in CHINESE_SCRIPTS:
                    continue
            else:
                value = bool(value)
            clean[key] = value
        with self._lock:
            for key, value in clean.items():
                self._conn.execute(
                    "INSERT INTO meta (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, json.dumps(value)),
                )
            self._conn.commit()
        return self.settings()

    # -- songs ------------------------------------------------------------

    def song_for(
        self, title: str, artist: str, duration_ms: Optional[int], album: str = ""
    ) -> Song:
        """The stored song with this title, artist and length (2 s), or a new one."""
        ft, fa = fold(title), fold(artist)
        with self._lock:
            rows = self._conn.execute(
                "SELECT key, title, artist, duration_ms FROM songs "
                "WHERE ftitle = ? AND fartist = ?",
                (ft, fa),
            ).fetchall()
            best = None
            for key, t, a, d in rows:
                if duration_ms is None or d is None:
                    if duration_ms is None and d is None:
                        best = (key, t, a, d)
                    continue
                gap = abs(d - duration_ms)
                if gap <= SAME_SONG_MS and (
                    best is None or gap < abs((best[3] or 0) - duration_ms)
                ):
                    best = (key, t, a, d)
            now = time.time()
            if best:
                self._conn.execute(
                    "UPDATE songs SET last_played = ? WHERE key = ?", (now, best[0])
                )
                self._conn.commit()
                return Song(best[0], best[1], best[2], best[3])
            key = song_key(ft, fa, duration_ms)
            self._conn.execute(
                "INSERT OR REPLACE INTO songs (key, title, artist, album, duration_ms, "
                "ftitle, fartist, last_played) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (key, title, artist, album, duration_ms, ft, fa, now),
            )
            self._conn.commit()
            return Song(key, title, artist, duration_ms)

    # -- lyrics -----------------------------------------------------------

    def save_candidates(
        self, key: str, cands: list[Candidate], langs: list[str]
    ) -> list[int]:
        """Replaces the candidates kept for a song; returns their ids in rank order."""
        now = time.time()
        ids: list[int] = []
        with self._lock:
            self._conn.execute("DELETE FROM lyrics WHERE song_key = ?", (key,))
            for rank, (c, lang) in enumerate(zip(cands, langs)):
                cur = self._conn.execute(
                    "INSERT INTO lyrics (song_key, rank, provider, provider_id, title, "
                    "artist, album, duration_ms, synced, plain, lyricsfile, word_sync, "
                    "instrumental, lang, fetched_at, note) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        key,
                        rank,
                        c.provider,
                        c.provider_id,
                        c.title,
                        c.artist,
                        c.album,
                        int(c.duration * 1000) if c.duration is not None else None,
                        c.synced,
                        c.plain,
                        c.lyricsfile,
                        1 if c.has_word_sync else 0,
                        1 if c.instrumental else 0,
                        lang,
                        now,
                        c.note,
                    ),
                )
                ids.append(int(cur.lastrowid))
            self._conn.commit()
        return ids

    def candidates(self, key: str) -> list[StoredLyrics]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, song_key, rank, provider, provider_id, title, artist, "
                "album, duration_ms, "
                "synced, plain, lyricsfile, word_sync, instrumental, lang, note "
                "FROM lyrics "
                "WHERE song_key = ? ORDER BY rank",
                (key,),
            ).fetchall()
        return [self._row(r) for r in rows]

    def lyrics(self, lyrics_id: int) -> Optional[StoredLyrics]:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, song_key, rank, provider, provider_id, title, artist, "
                "album, duration_ms, "
                "synced, plain, lyricsfile, word_sync, instrumental, lang, note "
                "FROM lyrics "
                "WHERE id = ?",
                (lyrics_id,),
            ).fetchone()
        return self._row(row) if row else None

    @staticmethod
    def _row(r: tuple) -> StoredLyrics:
        return StoredLyrics(
            id=r[0],
            song_key=r[1],
            rank=r[2],
            candidate=Candidate(
                provider=r[3],
                provider_id=r[4],
                title=r[5],
                artist=r[6],
                album=r[7],
                duration=r[8] / 1000 if r[8] is not None else None,
                synced=r[9],
                plain=r[10],
                lyricsfile=r[11],
                has_word_sync=bool(r[12]),
                instrumental=bool(r[13]),
                note=r[15],
            ),
            lang=r[14],
        )

    # -- matches ----------------------------------------------------------

    def match(self, key: str) -> Optional[Match]:
        with self._lock:
            row = self._conn.execute(
                "SELECT song_key, lyrics_id, status, checked_at, offset_ms, hidden, "
                "rejected_ids, chosen "
                "FROM matches WHERE song_key = ?",
                (key,),
            ).fetchone()
        if not row:
            return None
        try:
            rejected = [str(x) for x in json.loads(row[6] or "[]")]
        except (ValueError, TypeError):
            rejected = []
        return Match(
            row[0],
            row[1],
            row[2],
            row[3],
            int(row[4] or 0),
            bool(row[5]),
            rejected,
            row[7],
        )

    def _save_match(self, m: Match) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO matches (song_key, lyrics_id, status, checked_at, "
                "offset_ms, hidden, rejected_ids, chosen) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(song_key) DO UPDATE SET "
                "lyrics_id = excluded.lyrics_id, status = excluded.status, "
                "checked_at = excluded.checked_at, offset_ms = excluded.offset_ms, "
                "hidden = excluded.hidden, rejected_ids = excluded.rejected_ids, "
                "chosen = excluded.chosen",
                (
                    m.song_key,
                    m.lyrics_id,
                    m.status,
                    m.checked_at,
                    m.offset_ms,
                    1 if m.hidden else 0,
                    json.dumps(m.rejected_ids),
                    m.chosen,
                ),
            )
            self._conn.commit()

    def set_match(self, key: str, lyrics_id: Optional[int], status: str) -> Match:
        m = self.match(key) or Match(key)
        m.lyrics_id = lyrics_id
        m.status = status
        m.checked_at = time.time()
        self._save_match(m)
        return m

    def set_offset(self, key: str, offset_ms: int) -> Match:
        m = self.match(key) or Match(key)
        m.offset_ms = max(
            -SONG_OFFSET_LIMIT_MS, min(SONG_OFFSET_LIMIT_MS, int(offset_ms))
        )
        self._save_match(m)
        return m

    def set_hidden(self, key: str, hidden: bool) -> Match:
        m = self.match(key) or Match(key)
        m.hidden = bool(hidden)
        self._save_match(m)
        return m

    def reject(self, key: str, ref: str) -> Match:
        m = self.match(key) or Match(key)
        if ref not in m.rejected_ids:
            m.rejected_ids.append(str(ref))
        if m.chosen == ref:
            m.chosen = ""
        self._save_match(m)
        return m

    def choose(self, key: str, ref: str) -> Match:
        """The user's own pick; it stands until they pick again or reject it."""
        m = self.match(key) or Match(key)
        m.chosen = ref
        m.rejected_ids = [r for r in m.rejected_ids if r != ref]
        self._save_match(m)
        return m

    def forget_lyrics(self, key: str) -> None:
        """Drops what was found for a song, so it is looked up again; timing stays."""
        with self._lock:
            self._conn.execute("DELETE FROM lyrics WHERE song_key = ?", (key,))
            self._conn.execute(
                "UPDATE matches SET status = '', lyrics_id = NULL, chosen = '', "
                "rejected_ids = '[]' WHERE song_key = ?",
                (key,),
            )
            self._conn.commit()

    def artist_names(self, artist: str) -> Optional[list[str]]:
        """A performer's other names, once looked up; None when not (or long ago)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT names, fetched_at FROM artists WHERE fartist = ?",
                (fold(artist),),
            ).fetchone()
        if not row:
            return None
        try:
            names = [str(n) for n in json.loads(row[0])]
        except (ValueError, TypeError):
            return None
        ttl = ARTIST_TTL_S if names else ARTIST_NONE_TTL_S
        return names if time.time() - float(row[1]) <= ttl else None

    def save_artist_names(self, artist: str, names: list[str]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO artists (fartist, names, fetched_at) "
                "VALUES (?, ?, ?)",
                (fold(artist), json.dumps(names, ensure_ascii=False), time.time()),
            )
            self._conn.commit()

    def details(
        self, key: str, now: Optional[float] = None
    ) -> Optional[dict[str, Any]]:
        """Saved song details (year, album, page); None when worth asking again."""
        with self._lock:
            row = self._conn.execute(
                "SELECT data, fetched_at FROM details WHERE song_key = ?", (key,)
            ).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row[0])
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        if not data and (now or time.time()) - float(row[1]) > DETAILS_NONE_TTL_S:
            return None
        return data

    def save_details(self, key: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO details (song_key, data, fetched_at) "
                "VALUES (?, ?, ?)",
                (key, json.dumps(data, ensure_ascii=False), time.time()),
            )
            self._conn.commit()

    def clear_cache(self) -> None:
        """Forget every song, lyrics and choice; settings stay."""
        with self._lock:
            self._conn.execute("DELETE FROM details")
            self._conn.execute("DELETE FROM matches")
            self._conn.execute("DELETE FROM lyrics")
            self._conn.execute("DELETE FROM songs")
            self._conn.execute("DELETE FROM artists")
            self._conn.commit()
            try:
                self._conn.execute("VACUUM")
            except sqlite3.DatabaseError:
                pass

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {
                t: int(self._conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0])  # noqa: S608
                for t in ("songs", "lyrics", "matches")
            }


__all__ = [
    "DEFAULT_SETTINGS",
    "GLOBAL_OFFSET_LIMIT_MS",
    "LyricsStore",
    "Match",
    "NONE_FOUND_TTL_S",
    "Song",
    "StoredLyrics",
    "song_key",
]
