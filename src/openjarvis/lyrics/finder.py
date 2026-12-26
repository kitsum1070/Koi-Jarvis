"""Finds a song's lyrics: who is asked, for what, and when to stop.

lrclib.net first, by the likeliest title and artist, then by the other names
the song goes by. As soon as the answers agree on the words and their timing
the search ends, usually after one or two requests. YouTube Music is asked
when nothing timed was found, or when the answers disagree or could belong to
somebody else (choose.py says so).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

from openjarvis.lyrics.choose import (
    ROMANISED,
    UNMENTIONED,
    Choice,
    choose,
    other_texts,
)
from openjarvis.lyrics.match import Candidate, SongQuery, judge
from openjarvis.lyrics.names import (
    fold_title,
    named_in,
    names_meet,
    read_artist,
    read_title,
    split_scripts,
)
from openjarvis.lyrics.normalise import clean_artist, fold, other_script, split_artists
from openjarvis.lyrics.providers import (
    LookupOffline,
    LookupPaused,
    Lrclib,
    YoutubeMusic,
)

logger = logging.getLogger(__name__)

#: Requests to lrclib.net for one song.
MAX_LRCLIB_REQUESTS = 5
MAX_OTHERS = 6
#: Words of a messy upload title used for a free search.
MAX_SEARCH_WORDS = 10


@dataclass
class Found:
    #: What to show, best first; empty when nothing reliable was found.
    ranked: list[Candidate] = field(default_factory=list)
    #: Some site could not be asked, so "nothing" may only mean "not now".
    offline: bool = False
    #: Why nothing is shown although something was found.
    doubt: str = ""
    #: Other words found under this title, for choosing by hand.
    others: list[Candidate] = field(default_factory=list)
    #: Everything the sites answered.
    seen: list[Candidate] = field(default_factory=list)
    requests: int = 0


class _Out(Exception):
    """No requests left for this song."""


class LyricsFinder:
    def __init__(
        self,
        lrclib: Optional[Lrclib],
        ytmusic: Optional[YoutubeMusic],
        *,
        known_names: Optional[Callable[[str], Optional[list[str]]]] = None,
        remember_names: Optional[Callable[[str, list[str]], None]] = None,
    ) -> None:
        self.lrclib = lrclib
        self.ytmusic = ytmusic
        self._known = known_names or (lambda _artist: None)
        self._remember = remember_names or (lambda _artist, _names: None)

    def find(self, song: SongQuery) -> Found:
        found = Found()
        choice = Choice()
        if self.lrclib is not None:
            try:
                choice = self._ask_lrclib(song, found)
            except (LookupOffline, LookupPaused):
                found.offline = True
                choice = choose(song, found.seen)
        if self.ytmusic is not None and not _settled(song, choice):
            try:
                song, choice = self._ask_youtube(song, found, choice)
            except (LookupOffline, LookupPaused):
                found.offline = True
            except Exception:  # noqa: BLE001 - LRCLIB's answer still counts
                logger.debug("YouTube Music lookup failed", exc_info=True)
        found.doubt = choice.doubt
        if choice.doubt == "performer unknown" and (
            song.video or self.ytmusic is not None
        ):
            choice = Choice(doubt=choice.doubt)
        found.ranked = choice.ranked
        found.others = other_texts(song, found.seen, choice.ranked)[:MAX_OTHERS]
        return found

    def performers(self, title: str) -> list[str]:
        """Who has a well known song of this title, by YouTube Music's own order."""
        if self.ytmusic is None:
            return []
        song = SongQuery.from_player(title, "", None)
        try:
            results = self.ytmusic.search_songs(title)
        except (LookupOffline, LookupPaused):
            return []
        same = [c.artist for c, _r in results if judge(song, c).title == 2]
        return list(dict.fromkeys(a for a in same if a))

    # -- lrclib.net -------------------------------------------------------

    def _ask_lrclib(self, song: SongQuery, found: Found) -> Choice:
        lib = self.lrclib
        assert lib is not None

        def ask(answer: Callable[[], list[Candidate]]) -> Choice:
            if found.requests >= MAX_LRCLIB_REQUESTS:
                raise _Out
            found.requests += 1
            found.seen.extend(answer())
            return choose(song, found.seen)

        choice = Choice()
        try:
            for title, artist in _searches(song):
                choice = ask(lambda t=title, a=artist: lib.search(t, a))
                if _settled(song, choice) or choice.doubt == UNMENTIONED:
                    return choice
            if song.video:
                words = _free_words(song)
                if words:
                    choice = ask(lambda: lib.search_words(words))
            elif song.artist and song.duration:
                # A search holds twenty records at most; asked for one length,
                # the site also finds the ones further down.
                choice = ask(lambda: _one(lib, song))
        except _Out:
            pass
        return choice

    # -- YouTube Music ----------------------------------------------------

    def _ask_youtube(
        self, song: SongQuery, found: Found, choice: Choice
    ) -> tuple[SongQuery, Choice]:
        yt = self.ytmusic
        assert yt is not None
        if not song.video and song.performers:
            aliases = (
                self._names_of(song)
                if choice.doubt == "performer unknown" or not choice.ranked
                else frozenset()
            )
            if aliases - song.aliases:
                song = replace(song, aliases=song.aliases | aliases)
                choice = choose(song, found.seen)
                if _settled(song, choice):
                    return song, choice
        words = (
            _free_words(song) or song.title
            if song.video
            else f"{song.title} {song.artist}".strip()
        )
        probe: Optional[Candidate] = None
        words_only: Optional[Candidate] = None
        for cand, _result in yt.search_songs(words):
            verdict = judge(song, cand)
            if song.names.cover and verdict.artist < 3:
                # The song somebody covers: nearly everyone files it under the same
                # performer, or it stays unknown.
                if verdict.title == 2 and _usual(song, cand, found.seen):
                    probe = cand
                    break
                continue
            if not verdict.ok:
                continue
            if not verdict.timed:
                # The video is often longer than the album's recording.
                if words_only is None and verdict.artist == 3 and verdict.title == 2:
                    words_only = cand
                continue
            if verdict.artist == 3:
                probe = cand
                break
            if song.video and probe is None and verdict.gap <= 2.0:
                probe = cand
        if probe is None and (choice.doubt or not choice.ranked):
            probe = words_only
        if probe is not None:
            names = read_artist(probe.artist)
            if song.video:
                # The upload names nobody, but this is the song of that name and length.
                song = replace(song, aliases=song.aliases | names)
            again = choose(song, found.seen)
            if _settled(song, again):
                return song, again
            found.seen.extend(yt.words_of(probe))
        return song, choose(song, found.seen, second_opinion=True)

    def _names_of(self, song: SongQuery) -> frozenset[str]:
        """The performer's name as the other results write it, looked up once."""
        assert self.ytmusic is not None
        artist = song.artist
        known = self._known(artist)
        if known is None:
            known = self.ytmusic.artist_names(artist)
            self._remember(artist, known)
        return frozenset(n for name in known for n in read_artist(name))


def usual_performers(song: SongQuery, seen: list[Candidate]) -> list[str]:
    """Who sings a song of this title, by how often it is filed under them.

    One name when nearly everyone means the same performer.
    """
    groups: list[tuple[frozenset[str], list[Candidate]]] = []
    same = [c for c in seen if judge(song, c).title == 2 and (c.synced or c.plain)]
    for cand in same:
        names = read_artist(cand.artist)
        if fold(cand.artist) == "variousartists":
            continue
        for known, members in groups:
            if names_meet(known, names):
                members.append(cand)
                break
        else:
            groups.append((names, [cand]))
    groups.sort(key=lambda g: -len(g[1]))
    if not groups:
        return []
    if len(groups[0][1]) >= max(3, 0.7 * len(same)):
        groups = groups[:1]
    return [min((c.artist for c in m), key=len) for _names, m in groups]


def _usual(song: SongQuery, probe: Candidate, seen: list[Candidate]) -> bool:
    same = [c for c in seen if judge(song, c).title == 2]
    theirs = read_artist(probe.artist)
    agree = sum(1 for c in same if names_meet(read_artist(c.artist), theirs))
    return agree >= 3 and agree >= 0.6 * len(same)


def _settled(song: SongQuery, choice: Choice) -> bool:
    """The words are certain and timed (or there are none to sing)."""
    if choice.doubt or not choice.ranked:
        return False
    best = choice.ranked[0]
    if song.duration is None:  # asked for by name: there is nothing to time
        return best.instrumental or best.note != ROMANISED
    return bool(best.synced or best.lyricsfile or best.instrumental) and not best.note


def _one(lib: Lrclib, song: SongQuery) -> list[Candidate]:
    got = lib.get(song.title, song.artist, song.duration, song.album)
    return [got] if got is not None else []


def _searches(song: SongQuery) -> list[tuple[str, str]]:
    """Titles and artists to search for, the likeliest first."""
    out: list[tuple[str, str]] = []
    artists = song.clean.artists if song.clean else []
    first = "" if song.artist_from_uploader else (artists or [song.artist])[0]
    titles = [song.title]
    if song.video:
        # Every part of an upload's title could be the song, except the part
        # that is the artist.
        channel = read_artist(song.raw_artist)
        if named_in(channel, song.raw_title):
            first = _channel(song)
        performer = read_artist(first)
        said = [n for n in song.names.names if names_meet(read_artist(n), performer)]
        said += [n for n in song.names.names if names_meet(read_artist(n), channel)]
        halves = {half for n in said for half in split_scripts(n)}
        parts = [n for n in song.names.names if n not in said and n not in halves]
        if parts and fold_title(song.title) not in {fold_title(p) for p in parts}:
            titles = []
        titles = [*titles, *parts][:2]
        if not first and (named_in(channel, song.raw_title) or len(parts) < 2):
            first = _channel(song)  # "Hello" by Adele's channel
    else:
        titles += [
            n for n in song.names.names if fold_title(n) != fold_title(titles[0])
        ]
        head = read_title(song.title).names
        if head:
            titles = [n for n in dict.fromkeys([*head, *titles]) if " - " not in n]
    # Sites file a bilingual name under one of its halves, and find all words asked for.
    first = _one_script(first)
    titles = list(dict.fromkeys(_one_script(t) for t in titles))
    version = _version_word(song)
    if version:
        out.append((f"{titles[0]} {version}", first))
    for title in dict.fromkeys(titles[:3]):
        out.append((title, first))
    title = titles[0] if titles else song.title
    alt = other_script(title) or title, other_script(first) or first
    if alt != (title, first):
        out.append(alt)
    if first:
        out.append((title, ""))
    return list(dict.fromkeys(out))[: MAX_LRCLIB_REQUESTS - 1]


def _channel(song: SongQuery) -> str:
    return (split_artists(clean_artist(song.raw_artist)[0]) or [""])[0]


def _one_script(name: str) -> str:
    """ "梁靜茹" for "梁靜茹 Fish Leong"."""
    return split_scripts(name)[0] or name


_LANGUAGE_WORD = {"ja": "Japanese", "en": "English", "ko": "Korean"}


def _version_word(song: SongQuery) -> str:
    """How sites name a version whose words differ from the well known one."""
    if "remix" in song.names.variants:
        return "remix"
    return _LANGUAGE_WORD.get(song.names.language, "")


def _free_words(song: SongQuery) -> str:
    """What is left of an upload's title without remarks, for a free search."""
    words: list[str] = []
    names = song.names.names
    if len(names) == 1 and not song.names.cover:
        names = (*names, _channel(song))
    for name in dict.fromkeys(_one_script(n) for n in names):
        if any(name == split_scripts(n)[1] for n in names):
            continue  # said already, by the other half of the same name
        words.extend(w for w in name.split() if w.casefold() not in words)
    return " ".join(words[:MAX_SEARCH_WORDS])


__all__ = ["Found", "LyricsFinder", "MAX_LRCLIB_REQUESTS", "usual_performers"]
