"""Which songs to look up, and which lyrics can belong to the song playing.

Rules rather than scores, so every rejection has a reason that can be shown
or logged: a name in common, the same performer, the same version, and for
timed lyrics a length within 5 seconds. This only looks at what a result
calls itself. Anyone can file anything under a title on a lyrics site, so
the words of all results are compared as well before one is shown
(choose.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

from openjarvis.lyrics.names import (
    TitleNames,
    fold_title,
    named_in,
    names_meet,
    read_artist,
    read_title,
)
from openjarvis.lyrics.normalise import (
    CleanSong,
    clean_song,
    has_han,
    has_hangul,
    has_kana,
    is_advert,
    is_latin,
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
    #: Everything the title can be read as (names.py).
    names: TitleNames = field(default_factory=TitleNames)
    performers: frozenset[str] = frozenset()
    #: Other names of the performer, found out while looking (finder.py).
    aliases: frozenset[str] = frozenset()

    @property
    def video(self) -> bool:
        """An upload: its title holds the artist, and its artist is a channel."""
        return self.site in _VIDEO_SITES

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
        if site == "youtube" and artist.lower().endswith("- topic"):
            site = "youtube_music"  # the label's own upload: plain title, real artist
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
            names=read_title(title, video=site in _VIDEO_SITES, album=album or ""),
            performers=read_artist(artist)
            | frozenset(n for a in c.artists for n in read_artist(a)),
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
    #: "romanised", or "other_recording" when only the words are right (choose.py).
    note: str = ""

    @property
    def has_end_times(self) -> bool:
        return bool(self.lyricsfile)


#: Said of what music apps play besides music.
_NOT_MUSIC = re.compile(
    r"\bpodcast\b|\baudiobook\b|\bepisode\s+\d|\bep\.\s*\d|\bchapter\s+\d",
    re.IGNORECASE,
)


NOT_A_SONG = "not a song"
NO_MARKERS = "video without song markers"
NOTHING_SUNG = "nothing is sung"
#: Guesses from the title alone: the user may ask for lyrics all the same.
GUESSED_REASONS = frozenset({NOT_A_SONG, NO_MARKERS, NOTHING_SUNG})


def _names_channel(title: str, channel: str) -> bool:
    """The channel's own name is one part of the title: 【Ado】うっせぇわ by Ado."""
    parts = read_title(title, video=True).names
    own = read_artist(channel)
    return len(parts) > 1 and any(read_artist(p) & own for p in parts)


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
    video = site in _VIDEO_SITES
    if _NOT_MUSIC.search(title) or (video and c.non_song):
        return NOT_A_SONG
    if video and not c.song_evidence and not _names_channel(title, artist):
        return NO_MARKERS
    if read_title(title, video=video).played:
        return NOTHING_SUNG
    if not c.title:
        return "no title"
    return None


@dataclass(frozen=True)
class Verdict:
    """What one set of lyrics is to the song playing."""

    ok: bool
    reason: str
    #: The time stamps fit this recording. Without it only the words are right,
    #: as those of the studio version are for a live take.
    timed: bool = False
    #: How sure the performer is: 3 named the same, 1 could be (another writing
    #: system, or an upload that names nobody), 0 somebody else.
    artist: int = 0
    #: 2 for the same title, 1 when a subtitle was left out to match.
    title: int = 0
    gap: float = 99.0


#: Versions with the words of the studio recording, but not its timing.
_SAME_WORDS = frozenset(
    {"live", "acoustic", "sped up", "slowed", "nightcore", "karaoke"}
)


def _performer(song: SongQuery, cand_names: frozenset[str]) -> int:
    if not cand_names:
        return 1
    if song.video:
        if named_in(cand_names, f"{song.raw_title} | {song.raw_artist}"):
            return 3
        if names_meet(song.aliases, cand_names):
            return 3
        # An upload may name nobody at all; whether that is good enough is
        # decided when all results are in (choose.py).
        return 1
    if not song.performers:
        return 1
    if names_meet(song.performers | song.aliases, cand_names):
        return 3
    ours = "".join(song.performers)
    theirs = "".join(cand_names)
    return 1 if is_latin(ours) != is_latin(theirs) else 0


def _names_itself(title: TitleNames, artist: frozenset[str]) -> bool:
    return bool(title.full) and title.full <= {fold_title(n) for n in artist}


def same_title(song: TitleNames, cand: TitleNames) -> int:
    if song.full & cand.full:
        return 2
    if (song.full | song.loose) & (cand.full | cand.loose):
        return 1
    return 1 if _nearly(song.full, cand.full) else 0


def _nearly(ours: frozenset[str], theirs: frozenset[str]) -> bool:
    """A typing slip apart; never when a number differs ("Part 1", "Part 2")."""
    for a in ours:
        for b in theirs:
            if min(len(a), len(b)) < 8 or abs(len(a) - len(b)) > 3:
                continue
            if [c for c in a if c.isdigit()] != [c for c in b if c.isdigit()]:
                continue
            if SequenceMatcher(None, a, b).ratio() >= 0.9:
                return True
    return False


def _versions(song: SongQuery, theirs: TitleNames) -> tuple[bool, bool]:
    """(the words are the same, the timing may be too)."""
    ours = song.names.variants
    if ours == theirs.variants:
        return True, True
    if "remix" in ours or "remix" in theirs.variants:
        return False, False
    stage = {"live", "acoustic"}
    if (
        ours & stage
        and theirs.variants & stage
        and not (ours ^ theirs.variants) - stage
    ):
        return True, True
    if ours <= _SAME_WORDS and not theirs.variants:
        return True, False
    return False, False


def judge(song: SongQuery, cand: Candidate) -> Verdict:
    """Whether these lyrics belong to the song, and how sure that is."""
    names = read_title(cand.title, album=cand.album)
    title = same_title(song.names, names)
    if not title:
        return Verdict(False, "title differs")
    cand_names = read_artist(cand.artist)
    artist = _performer(song, cand_names)
    if song.video and artist == 3 and _names_itself(names, cand_names):
        others = song.names.full - {fold_title(n) for n in cand_names}
        if others:  # 五月天 by 五月天, for an upload of another song of theirs
            return Verdict(False, "title differs")
    if not artist:
        return Verdict(False, "artist differs", title=title)
    gap = (
        abs(song.duration - cand.duration)
        if song.duration is not None and cand.duration is not None
        else None
    )
    same_words, same_timing = _versions(song, names)
    if cand.instrumental and not (cand.synced or cand.plain):
        # Nothing is sung in it: that has to be this very recording.
        if artist < 3 or gap is None or gap > MAX_LENGTH_GAP_S:
            return Verdict(False, "another recording", title=title, artist=artist)
        same_words = not (names.variants - song.names.variants)
        same_timing = True
    elif not (cand.synced or cand.plain):
        return Verdict(False, "no lyrics")
    elif "instrumental" in song.names.variants or song.names.played:
        return Verdict(False, NOTHING_SUNG)
    if not same_words:
        return Verdict(False, "another version", title=title, artist=artist)
    if names.language and names.language != song.names.language:
        if names.language != _title_language(song.names):
            return Verdict(False, "another language", title=title, artist=artist)
    if names.cover and not song.names.cover:
        return Verdict(False, "a cover", title=title, artist=artist)
    if cand.provider == "local" and gap is None:
        return Verdict(True, "accepted", True, artist, title, 0.0)
    limit = MAX_LENGTH_GAP_S if artist == 3 else MAX_LENGTH_GAP_OTHER_SCRIPT_S
    timed = same_timing and gap is not None and gap <= limit
    if song.names.cover and not names.cover:
        # The words are those of the original, sung by somebody else.
        timed = timed and named_in(cand_names, song.raw_artist)
    if timed:
        return Verdict(True, "accepted", True, artist, title, gap or 0.0)
    if "remix" in song.names.variants:
        return Verdict(False, "another recording", title=title, artist=artist)
    if title < 2 or (artist < 3 and not song.names.cover):
        why = f"length differs by {gap:.0f} s" if gap is not None else "length unknown"
        return Verdict(False, why, title=title, artist=artist)
    return Verdict(True, "words only", False, artist, title, gap or 99.0)


def _title_language(names: TitleNames) -> str:
    """The language a title gives away by its writing system."""
    text = " ".join(names.names)
    if has_kana(text):
        return "ja"
    if has_hangul(text):
        return "ko"
    return "zh" if has_han(text) else ""


def check(song: SongQuery, cand: Candidate) -> tuple[bool, str]:
    """(the lyrics fit this recording, or why not)."""
    verdict = judge(song, cand)
    return verdict.ok and verdict.timed, verdict.reason


__all__ = [
    "Candidate",
    "GUESSED_REASONS",
    "SongQuery",
    "Verdict",
    "check",
    "gate",
    "judge",
    "same_title",
]
