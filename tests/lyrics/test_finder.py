"""Whom the finder asks, for what, and when it stops (made up sites and words)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from openjarvis.lyrics.choose import OTHER_RECORDING
from openjarvis.lyrics.finder import MAX_LRCLIB_REQUESTS, LyricsFinder
from openjarvis.lyrics.match import Candidate, SongQuery
from openjarvis.lyrics.providers import LookupOffline

from .test_choose import EN, JA, OTHER, timed


def record(pid, title, artist, words, duration=200, provider="lrclib"):
    return Candidate(provider, pid, title, artist, "", duration, synced=timed(words))


class Site:
    """lrclib.net: every word asked for has to be in the record."""

    def __init__(self, *records, offline=False):
        self.records = records
        self.offline = offline
        self.asked = []

    def _hits(self, asked, in_title="", in_artist="", anywhere=""):
        self.asked.append(asked)
        if self.offline:
            raise LookupOffline("down")

        def has(words, text):
            return all(w in text.lower() for w in words.lower().split())

        return [
            r
            for r in self.records
            if has(in_title, r.title)
            and has(in_artist, r.artist)
            and has(anywhere, f"{r.title} {r.artist}")
        ]

    def search(self, title, artist=""):
        return self._hits((title, artist), title, artist)

    def search_words(self, words):
        return self._hits(words, anywhere=words)

    def get(self, title, artist, duration, album=""):
        self._hits(("get", title, artist))
        return None


class Licensed:
    """YouTube Music, with the words kept apart from the search results."""

    def __init__(self, *records, names=None):
        self.records = records
        self.names = names or {}
        self.searches = []
        self.fetched = []

    def search_songs(self, words):
        self.searches.append(words)
        return [(replace(r, synced=None, plain="?"), {}) for r in self.records]

    def words_of(self, probe):
        self.fetched.append(probe.provider_id)
        return [r for r in self.records if r.provider_id == probe.provider_id]

    def artist_names(self, artist):
        self.searches.append(("artist", artist))
        return self.names.get(artist, [])


def licensed(pid, title, artist, words, duration=200):
    return record(pid, title, artist, words, duration, provider="ytmusic")


def song(title, artist="", duration=200, site=""):
    return SongQuery.from_player(title, artist, duration, site=site)


def test_one_request_when_the_first_answer_is_sure():
    words = EN + "\nunder a paper moon"
    site = Site(record("1", "Paper Moon", "The Lanterns", words))
    yt = Licensed()
    found = LyricsFinder(site, yt).find(song("Paper Moon", "The Lanterns"))
    assert found.ranked[0].provider_id == "1"
    assert found.requests == 1 and yt.searches == []


def test_a_song_asked_for_by_name_needs_no_timing():
    words = EN + "\nunder a paper moon"
    site = Site(record("1", "Paper Moon", "The Lanterns", words))
    yt = Licensed()
    found = LyricsFinder(site, yt).find(song("Paper Moon", "The Lanterns", None))
    assert found.ranked[0].plain == words
    assert found.requests == 1 and yt.searches == []


def test_both_halves_of_a_bilingual_title_are_tried():
    site = Site(record("1", "紙の月", "灯", JA))
    found = LyricsFinder(site, None).find(
        song("紙の月 - Paper Moon", "灯", site="youtube_music")
    )
    assert found.ranked[0].provider_id == "1"


def test_a_bilingual_channel_is_searched_by_one_name():
    site = Site(record("1", "紙月亮", "燈籠樂隊", JA))
    video = song(
        "燈籠樂隊 The Lanterns《紙月亮》MV", "燈籠樂隊 The Lanterns", site="youtube"
    )
    found = LyricsFinder(site, None).find(video)
    assert site.asked[0] == ("紙月亮", "燈籠樂隊")
    assert found.ranked[0].provider_id == "1"


def test_never_more_than_the_allowed_requests():
    site = Site()
    found = LyricsFinder(site, None).find(
        song("紙の月 MV - Paper Moon / Tokyo / Night", "某 Somebody", site="youtube")
    )
    assert found.ranked == [] and found.requests == len(site.asked)
    assert found.requests <= MAX_LRCLIB_REQUESTS


def test_a_performer_known_by_another_name():
    site = Site(
        record("1", "Paper Moon", "灯", JA, 203),
        record("2", "Paper Moon", "Someone Else", OTHER, 203),
    )
    yt = Licensed(names={"Akari": ["灯"]})
    kept = {}
    finder = LyricsFinder(
        site, yt, known_names=kept.get, remember_names=kept.__setitem__
    )
    found = finder.find(song("Paper Moon", "Akari"))
    assert found.ranked[0].provider_id == "1"
    # The name is looked up once for all of the performer's songs.
    assert kept == {"Akari": ["灯"]}
    finder.find(song("Paper Moon", "Akari"))
    assert yt.searches.count(("artist", "Akari")) == 1


def test_disagreeing_words_are_settled_by_the_licensed_ones():
    site = Site(
        record("1", "Paper Moon", "The Lanterns", OTHER),
        record("2", "Paper Moon", "The Lanterns", EN),
    )
    yt = Licensed(licensed("v", "Paper Moon", "The Lanterns", EN))
    found = LyricsFinder(site, yt).find(song("Paper Moon", "The Lanterns"))
    assert found.ranked[0].synced == timed(EN)
    assert yt.fetched == ["v"]


def test_an_upload_that_names_nobody_stays_unknown():
    site = Site(
        record("1", "Paper Moon", "The Lanterns", EN),
        record("2", "Paper Moon", "The Candles", OTHER),
    )
    found = LyricsFinder(site, None).find(
        song("Paper Moon (Lyrics)", "nice lyrics", site="youtube")
    )
    assert found.ranked == [] and found.doubt == "performer unknown"
    # They can still be picked by hand.
    assert {c.provider_id for c in found.others} == {"1", "2"}


def test_a_video_longer_than_the_recording_gets_the_words_only():
    yt = Licensed(licensed("v", "Paper Moon", "The Lanterns", EN, 200))
    video = song("The Lanterns - Paper Moon (MV)", "The Lanterns", 245, "youtube")
    best = LyricsFinder(Site(), yt).find(video).ranked[0]
    assert best.note == OTHER_RECORDING and best.synced is None and best.plain


def test_offline_is_not_the_same_as_nothing():
    found = LyricsFinder(Site(offline=True), None).find(song("Paper Moon", "A"))
    assert found.offline and found.ranked == []
    yt = Licensed(licensed("v", "Paper Moon", "The Lanterns", EN))
    found = LyricsFinder(Site(offline=True), yt).find(
        song("Paper Moon", "The Lanterns")
    )
    assert found.ranked[0].provider == "ytmusic"


@pytest.mark.parametrize("site", ["", "youtube"])
def test_an_empty_artist_is_no_trouble(site):
    assert LyricsFinder(Site(), Licensed()).find(song("Paper Moon", "", site=site))
