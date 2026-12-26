"""Which of the results are the song's own words.

A lyrics site holds many copies of a popular song. Most agree. The odd ones
are a romanisation, a translation, the Japanese version filed under the Korean
title, or another song altogether, and nothing in their title says so. So the
words of all results are compared: copies with the same words form a group,
and the groups are weighed against each other. When groups disagree about the
language, a second source is asked (``Choice.doubt``) instead of trusting
whichever came first.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Optional

from openjarvis.lyrics import lrc
from openjarvis.lyrics.language import Language, language_of
from openjarvis.lyrics.match import Candidate, SongQuery, Verdict, judge
from openjarvis.lyrics.names import read_artist
from openjarvis.lyrics.normalise import fold, has_han, has_hangul, has_kana

#: Only shown when chosen by hand: found under the title, but not known to be the song.
UNSURE = "unsure"
#: A doubt: few copies, and the title is nowhere in them. Perhaps a translation.
UNMENTIONED = "the title is not in the words"
#: What a site holds in place of words.
_PLACEHOLDER = re.compile(
    r"^\W*(?:instrumental|no lyrics?(?: available| found)?"
    r"|lyrics? not (?:found|available)"
    r"|纯音乐.{0,12}|純音樂.{0,12}|此歌曲为没有填词的纯音乐.*|music)\W*$",
    re.IGNORECASE,
)

#: Two texts sharing this much of the shorter one are the same words.
SAME_WORDS = 0.55
#: Where one copy's first line starts this far from the others', its timing is off.
START_SPREAD_MS = 2500
#: Time stamps that go on this long after the song ends belong to a longer cut.
PAST_END_MS = 3000
#: Lyrics kept per song: the ones shown, and what "wrong lyrics" moves on to.
KEEP = 8

#: What may be said about lyrics that are not simply the timed original.
ROMANISED = "romanised"
OTHER_RECORDING = "other_recording"


@dataclass
class _Copy:
    cand: Candidate
    verdict: Verdict
    words: str
    language: Language
    start_ms: Optional[int] = None
    last_ms: Optional[int] = None

    @property
    def synced(self) -> bool:
        return self.verdict.timed and self.start_ms is not None


@dataclass
class _Group:
    copies: list[_Copy]
    language: Language
    grams: frozenset[str]

    @property
    def artist(self) -> int:
        return max(c.verdict.artist for c in self.copies)

    @property
    def weight(self) -> float:
        """Copies count, the ones that fit best most; a licensed text counts double."""
        total = 0.0
        for c in self.copies:
            one = 1.0 if c.verdict.timed else 0.5
            one *= 1.0 if c.verdict.title == 2 else 0.6
            one *= 1.0 if c.verdict.artist == 3 else 0.4
            one *= 2.0 if c.cand.provider == "ytmusic" else 1.0
            total += one
        return total


@dataclass
class Choice:
    #: The lyrics to show first, then what else fits, best first.
    ranked: list[Candidate] = field(default_factory=list)
    #: Why another source should be asked before showing them ("" when settled).
    doubt: str = ""


@lru_cache(maxsize=512)
def grams(words: str) -> frozenset[str]:
    text = fold(words[:4000])
    return frozenset(text[i : i + 3] for i in range(len(text) - 2))


def alike(a: frozenset[str], b: frozenset[str]) -> float:
    """The share of the shorter text that the longer one has too."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _copy(song: SongQuery, cand: Candidate) -> Optional[_Copy]:
    verdict = judge(song, cand)
    if not verdict.ok:
        return None
    if cand.instrumental and not (cand.synced or cand.plain):
        return _Copy(cand, verdict, "", Language())
    start = last = None
    words = ""
    if cand.synced:
        try:
            parsed = lrc.parse_lrc(cand.synced)
        except lrc.LyricsTooLarge:
            return None
        if parsed.lines:
            words = "\n".join(ln.text for ln in parsed.lines)
            start, last = parsed.lines[0].start_ms, parsed.lines[-1].start_ms
    if not words and cand.plain:
        words = lrc.own_words(cand.plain)
    if len(fold(words)) < 8 or _PLACEHOLDER.match(words):
        return None
    own_file = cand.provider == "local"
    if start is not None and song.duration and verdict.timed and not own_file:
        if (last or 0) > song.duration * 1000 + PAST_END_MS or start == last:
            verdict = replace(verdict, timed=False, reason="words only")
    return _Copy(cand, verdict, words, language_of(words), start, last)


def _groups(copies: list[_Copy]) -> list[_Group]:
    groups: list[_Group] = []
    for c in sorted(copies, key=lambda c: (-c.verdict.artist, c.verdict.gap)):
        g = grams(c.words)
        for group in groups:
            if (
                group.language.code == c.language.code
                and group.language.romanised == c.language.romanised
                and alike(group.grams, g) >= SAME_WORDS
            ):
                group.copies.append(c)
                break
        else:
            groups.append(_Group([c], c.language, g))
    return groups


def _expected(song: SongQuery) -> str:
    """The language the title itself promises, or ""."""
    if song.names.language:
        return song.names.language
    text = " ".join(song.names.names)
    if has_kana(text):
        return "ja"
    if has_hangul(text):
        return "ko"
    return "zh/ja" if has_han(text) else ""


def _fits(expected: str, language: Language) -> bool:
    return bool(language.code) and language.code in expected.split("/")


def _pick_group(
    song: SongQuery, groups: list[_Group], second_opinion: bool
) -> tuple[Optional[_Group], str]:
    """The group with the song's own words, and what is still doubtful about it."""
    sure = [g for g in groups if g.artist == 3]
    pool = sure or groups
    if song.names.language:
        pool = [g for g in pool if g.language.code == song.names.language]
        if not pool:
            return None, "no words in the language of this version"
    licensed = [g for g in pool if any(c.cand.provider == "ytmusic" for c in g.copies)]
    own = [g for g in pool if not g.language.romanised]
    if licensed and not licensed[0].language.romanised:
        # A text licensed for this recording settles which language it is in;
        # the copies that agree with it may still have the better timing.
        best = max(licensed, key=lambda g: g.weight)
        return best, ""
    if not own:
        return max(pool, key=lambda g: g.weight, default=None), "only romanised words"
    best = max(own, key=lambda g: g.weight)
    expected = _expected(song)
    if expected:
        fitting = [g for g in own if _fits(expected, g.language)]
        if fitting:
            best = max(fitting, key=lambda g: g.weight)
            others = [g for g in fitting if g is not best]
            if any(g.weight >= 0.5 * best.weight for g in others):
                return best, "different words under one title"
            return best, ""
        # Japanese or Korean title, English words: a translation as likely as not.
        return (None if second_opinion else best), "words in another language"
    rivals = [g for g in own if g is not best and g.weight >= 0.25 * best.weight]
    if rivals:
        return best, "different words under one title"
    if any(g.language.romanised for g in pool) and best.language.latin:
        # Somebody spelt other words out in Latin letters, so these are a translation.
        return (None if second_opinion else best), "words in another language"
    few = len(best.copies) < 3
    if few and best.language.latin and not second_opinion and not _mentions(song, best):
        return best, UNMENTIONED
    return best, ""


def _mentions(song: SongQuery, group: _Group) -> bool:
    text = fold(group.copies[0].words)
    for name in song.names.names:
        words = [fold(w) for w in name.split()]
        if fold(name) in text or any(len(w) >= 4 and w in text for w in words):
            return True
    return False


def _rank_copies(group: _Group) -> list[_Copy]:
    """The copies of one text, the best timed first."""
    timed = [c for c in group.copies if c.synced]
    starts = [c.start_ms for c in timed if c.verdict.gap <= 2.0]
    usual = statistics.median(starts) if len(starts) >= 3 else None

    def key(c: _Copy) -> tuple:
        off = usual is not None and abs((c.start_ms or 0) - usual) > START_SPREAD_MS
        return (
            0 if c.cand.provider == "local" else 1,
            0 if c.synced else 1,
            1 if off else 0,
            -c.verdict.artist,
            round(min(c.verdict.gap, 90.0)),
            0 if c.cand.has_end_times else 1,
            0 if c.cand.has_word_sync else 1,
            c.verdict.gap,
            len(c.cand.artist),
        )

    return sorted(group.copies, key=key)


def _shown(copy: _Copy) -> Candidate:
    """The candidate as it may be shown: no timing that belongs to another cut."""
    cand = copy.cand
    note = ROMANISED if copy.language.romanised else ""
    if cand.instrumental and not copy.words:
        return cand
    if copy.verdict.timed:
        return replace(cand, note=note, instrumental=False)
    return replace(
        cand,
        synced=None,
        lyricsfile=None,
        has_word_sync=False,
        instrumental=False,
        plain=copy.words,
        note=note or (OTHER_RECORDING if cand.synced else ""),
    )


def _one_performer(copies: list[_Copy]) -> bool:
    """Everyone who filed this title at this length means the same performer."""
    if len(copies) < 2:
        return False
    names = [read_artist(c.cand.artist) for c in copies]
    shared = set(names[0])
    for n in names[1:]:
        shared &= n
    return bool(shared)


def other_texts(
    song: SongQuery, cands: list[Candidate], ranked: list[Candidate]
) -> list[Candidate]:
    """One copy of each other text filed under this title, the most copied first."""
    known = {(c.provider, c.provider_id) for c in ranked}
    texts = [grams(lrc.own_words(c.plain or c.synced or "")) for c in ranked]
    groups: list[tuple[frozenset[str], list[Candidate]]] = []
    for cand in cands:
        ref = (cand.provider, cand.provider_id)
        if ref in known or judge(song, cand).title < 1:
            continue
        known.add(ref)
        g = grams(lrc.own_words(cand.plain or cand.synced or ""))
        if len(g) < 20 or any(alike(g, t) >= SAME_WORDS for t in texts):
            continue
        for seen, members in groups:
            if alike(g, seen) >= SAME_WORDS:
                members.append(cand)
                break
        else:
            groups.append((g, [cand]))
    out = []
    for _g, members in sorted(groups, key=lambda e: -len(e[1])):

        def gap(c: Candidate) -> float:
            if song.duration is None or c.duration is None:
                return 99.0
            return abs(song.duration - c.duration)

        best = min(members, key=lambda c: (gap(c), 0 if c.synced else 1))
        fits = gap(best) <= 5.0
        out.append(
            replace(
                best,
                note=UNSURE,
                synced=best.synced if fits else None,
                lyricsfile=best.lyricsfile if fits else None,
                plain=best.plain or lrc.own_words(best.synced or ""),
            )
        )
    return out


def choose(
    song: SongQuery, cands: list[Candidate], *, second_opinion: bool = False
) -> Choice:
    """The song's lyrics among ``cands``.

    ``second_opinion`` says that every source has been asked: what is still in
    doubt then is settled by the numbers, or left out when showing it would be a
    guess about the wrong song.
    """
    seen: set[tuple[str, str]] = set()
    copies: list[_Copy] = []
    for cand in cands:
        ref = (cand.provider, cand.provider_id)
        if ref in seen:
            continue
        seen.add(ref)
        copy = _copy(song, cand)
        if copy is not None:
            copies.append(copy)
    if not copies:
        return Choice()
    local = [c for c in copies if c.cand.provider == "local"]
    if local:  # the reader's own file is right by definition
        copies = local
        group = _Group(local, local[0].language, frozenset())
        return Choice([_shown(c) for c in _rank_copies(group)][:KEEP])
    sung = [c for c in copies if c.words]
    silent = [c for c in copies if not c.words]
    if silent and len(silent) >= len([c for c in sung if c.verdict.timed]):
        if not sung or sum(1 for c in sung if c.verdict.artist == 3) < 2:
            return Choice([silent[0].cand])
    if not sung:
        return Choice()

    unsure = max(c.verdict.artist for c in sung) < 3
    if unsure and not _one_performer(sung):
        # Several singers have a song with this title and nothing says whose it is.
        return Choice(doubt="performer unknown")
    groups = _groups(sung)
    best, doubt = _pick_group(song, groups, second_opinion)
    if unsure and not doubt:
        doubt = "performer unknown"
    if best is None or (unsure and second_opinion):
        return Choice(doubt=doubt)
    rest = [
        g
        for g in sorted(groups, key=lambda g: -g.weight)
        if g is not best
        and g.artist == best.artist
        and song.names.language in ("", g.language.code)
    ]
    ranked: list[Candidate] = []
    for i, group in enumerate([best, *rest]):
        kept = _rank_copies(group)[: 4 if i == 0 else 1]
        ranked.extend(_shown(c) for c in kept)
    return Choice(ranked[:KEEP], doubt)


__all__ = [
    "Choice",
    "OTHER_RECORDING",
    "ROMANISED",
    "UNMENTIONED",
    "UNSURE",
    "alike",
    "choose",
    "grams",
    "other_texts",
]
