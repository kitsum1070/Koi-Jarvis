"""Which songs to look up, and which lyrics belong to the song playing.

Rules rather than scores, so every rejection has a reason that can be shown
or logged: length within 5 seconds, the same title after folding, a shared
artist name (unless the artist was only an uploader), and the same version
(live, sped up...). Uploads are crowd sourced and noisy, so the first result
is never trusted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from openjarvis.lyrics.normalise import (
    CleanSong,
    clean_song,
    fold,
    is_advert,
    is_latin,
    split_artists,
)

MAX_LENGTH_GAP_S = 5.0
#: When the artist names are in different scripts (Kenshi Yonezu, 米津玄師), the
#: length must be closer.
MAX_LENGTH_GAP_OTHER_SCRIPT_S = 2.0
MIN_SONG_S = 30.0
MAX_SONG_S = 15 * 60.0

_VIDEO_SITES = ("youtube", "bilibili", "browser")


@dataclass
class SongQuery:
    """The song as it will be looked up: cleaned, with what the player said."""

    title: str
    artist: str
    duration: Optional[float]
    artists: list[str] = field(default_factory=list)
    album: str = ""
    artist_from_uploader: bool = False
    variants: frozenset[str] = frozenset()
    site: str = ""
    player: str = ""
    raw_title: str = ""
    raw_artist: str = ""
    clean: Optional[CleanSong] = None

    @classmethod
    def from_player(
        cls,
        title: str,
        artist: str,
        duration: Optional[float],
        *,
        site: str = "",
        album: str = "",
        player: str = "",
    ) -> "SongQuery":
        c = clean_song(title, artist, site=site)
        return cls(
            title=c.title,
            artist=c.artist,
            duration=duration,
            artists=c.artists,
            album=album or "",
            artist_from_uploader=c.artist_from_uploader,
            variants=c.variants,
            site=site,
            player=player,
            raw_title=title,
            raw_artist=artist,
            clean=c,
        )


@dataclass
class Candidate:
    """One set of lyrics a provider offered."""

    provider: str
    provider_id: str
    title: str
    artist: str
    album: str = ""
    duration: Optional[float] = None
    instrumental: bool = False
    synced: Optional[str] = None
    plain: Optional[str] = None
    lyricsfile: Optional[str] = None
    has_word_sync: bool = False

    @property
    def has_end_times(self) -> bool:
        return bool(self.lyricsfile)


def gate(
    *,
    title: str,
    artist: str,
    duration: Optional[float],
    playing: bool,
    site: str,
    clean: Optional[CleanSong] = None,
) -> Optional[str]:
    """Why a session must not be looked up (None when it may be).

    Never for something not playing, without a sensible song length, an
    advert, or (decision D3) a video whose title does not look like a song.
    """
    if not playing:
        return "not playing"
    if not (title or "").strip():
        return "no title"
    if duration is None or duration <= 0:
        return "no length"
    if duration < MIN_SONG_S:
        return "too short"
    if duration > MAX_SONG_S:
        return "too long"
    if is_advert(title, artist):
        return "advert"
    c = clean or clean_song(title, artist, site=site)
    if c.non_song:
        return "not a song"
    if site in _VIDEO_SITES and not c.song_evidence:
        return "video without song markers"
    if not c.title:
        return "no title"
    return None


def _names(artist: str, artists: list[str]) -> set[str]:
    names = {fold(a) for a in (artists or split_artists(artist))}
    if artist:
        names.add(fold(artist))
    return {n for n in names if n}


def artists_overlap(song_names: set[str], cand_names: set[str]) -> bool:
    if song_names & cand_names:
        return True
    return any(
        a in b or b in a
        for a in song_names
        for b in cand_names
        if min(len(a), len(b)) >= 2
    )


def check(song: SongQuery, cand: Candidate) -> tuple[bool, str]:
    """(accepted, reason) for one candidate."""
    c = clean_song(cand.title, cand.artist, album=cand.album)
    if song.duration is not None and cand.duration is not None:
        gap = abs(song.duration - cand.duration)
        if gap > MAX_LENGTH_GAP_S:
            return False, f"length differs by {gap:.0f} s"
    elif cand.provider != "local":
        return False, "length unknown"
    if fold(c.title) != fold(song.title) or not fold(song.title):
        return False, "title differs"
    if not song.artist_from_uploader and song.artist:
        song_names = _names(song.artist, song.artists)
        cand_names = _names(c.artist, c.artists)
        if cand_names and not artists_overlap(song_names, cand_names):
            other_script = is_latin(song.artist) != is_latin(c.artist or cand.artist)
            close = (
                song.duration is not None
                and cand.duration is not None
                and abs(song.duration - cand.duration) <= MAX_LENGTH_GAP_OTHER_SCRIPT_S
            )
            if not (other_script and close):
                return False, "artist differs"
    if set(song.variants) != set(c.variants):
        return False, "another version"
    if not (cand.synced or cand.plain or cand.instrumental):
        return False, "no lyrics"
    return True, "accepted"


def rank_key(song: SongQuery, cand: Candidate) -> tuple:
    gap = (
        abs(song.duration - cand.duration)
        if song.duration is not None and cand.duration is not None
        else 99.0
    )
    c = clean_song(cand.title, cand.artist, album=cand.album)
    artist_match = (
        0
        if song.artist
        and artists_overlap(
            _names(song.artist, song.artists), _names(c.artist, c.artists)
        )
        else 1
    )
    return (
        0 if cand.provider == "local" else 1,
        0 if cand.synced else 1,
        round(gap, 1),
        artist_match,
        0 if cand.has_end_times else 1,
        0 if cand.has_word_sync else 1,
    )


def accept_and_rank(song: SongQuery, cands: list[Candidate]) -> list[Candidate]:
    """The accepted candidates, best first (local files win over online ones)."""
    seen: set[tuple[str, str]] = set()
    accepted = []
    for cand in cands:
        key = (cand.provider, cand.provider_id)
        if key in seen:
            continue
        seen.add(key)
        ok, _reason = check(song, cand)
        if ok:
            accepted.append(cand)
    return sorted(accepted, key=lambda c: rank_key(song, c))


__all__ = [
    "Candidate",
    "SongQuery",
    "accept_and_rank",
    "artists_overlap",
    "check",
    "gate",
    "rank_key",
]
