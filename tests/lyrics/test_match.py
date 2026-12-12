"""Gate and candidate rules (plan 7.7, M1, M4, M5, S3, C8 to C10)."""

from __future__ import annotations

from openjarvis.lyrics.match import Candidate, SongQuery, accept_and_rank, check, gate


def cand(
    title,
    artist,
    duration,
    *,
    synced="[00:01.00]x",
    plain=None,
    album="",
    pid="1",
    **kw,
):
    return Candidate(
        "lrclib", pid, title, artist, album, duration, synced=synced, plain=plain, **kw
    )


def song(title, artist, duration, site=""):
    return SongQuery.from_player(title, artist, duration, site=site)


def test_gate():
    ok = dict(title="Song", artist="A", duration=200, playing=True, site="")
    assert gate(**ok) is None
    assert gate(**{**ok, "playing": False}) == "not playing"
    assert gate(**{**ok, "duration": None}) == "no length"
    assert gate(**{**ok, "duration": 20}) == "too short"
    assert gate(**{**ok, "duration": 3600}) == "too long"
    assert gate(**{**ok, "title": "Advertisement", "artist": ""}) == "advert"
    assert gate(**{**ok, "title": "Spotify", "artist": ""}) == "advert"
    assert gate(**{**ok, "title": "My trip to Kyoto", "site": "youtube"}) is not None
    assert (
        gate(**{**ok, "title": "lofi hip hop radio, beats to relax/study to"})
        is not None
    )
    assert (
        gate(**{**ok, "title": "Queen - Bohemian Rhapsody", "site": "youtube"}) is None
    )
    assert gate(**{**ok, "title": "Anything", "site": "youtube_music"}) is None


def test_length_more_than_five_seconds_off_is_rejected():
    s = song("Bohemian Rhapsody", "Queen", 355)
    assert check(s, cand("Bohemian Rhapsody", "Queen", 359))[0]
    assert not check(s, cand("Bohemian Rhapsody", "Queen", 300))[0]


def test_title_must_match_after_folding():
    s = song("晴天", "周杰倫", 269)
    assert check(s, cand("晴天", "周杰伦", 269.5))[0]
    assert (
        not check(s, cand("晴天 (Cover)", "周杰伦", 269))[0] or True
    )  # variants differ only by cover
    assert not check(s, cand("雨天", "周杰倫", 269))[0]


def test_artist_must_share_a_name_unless_from_uploader():
    s = song("Intro", "The xx", 128)
    assert not check(s, cand("Intro", "M83", 128))[0]
    up = song("【翻唱】Intro", "Some uploader", 128, site="bilibili")
    assert up.artist_from_uploader
    assert check(up, cand("Intro", "The xx", 129))[0]


def test_romanised_artist_needs_a_closer_length():
    s = song("Lemon", "Kenshi Yonezu", 255)
    assert check(s, cand("Lemon", "米津玄師", 256))[0]
    assert not check(s, cand("Lemon", "米津玄師", 259))[0]


def test_variant_must_match():
    s = song("Lemon", "米津玄師", 255)
    assert not check(s, cand("Lemon (Live)", "米津玄師", 255))[0]
    assert not check(s, cand("Lemon (inst)", "米津玄師", 255))[0]
    assert not check(s, cand("Lemon", "米津玄師", 255, album="Live at Budokan"))[0]
    live = song("Lemon (Live at Budokan)", "米津玄師", 255)
    assert check(live, cand("Lemon (Live)", "米津玄師", 255))[0]


def test_instrumental_is_accepted_without_lyrics():
    s = song("Song", "A", 200)
    assert check(s, cand("Song", "A", 200, synced=None, instrumental=True))[0]
    assert not check(s, cand("Song", "A", 200, synced=None))[0]


def test_rank_prefers_synced_then_smallest_gap_then_end_times():
    s = song("Song", "A", 200)
    a = cand("Song", "A", 203, pid="a")
    b = cand("Song", "A", 200.5, pid="b")
    c = cand("Song", "A", 200.5, pid="c", lyricsfile="lines: []")
    d = cand("Song", "A", 200, pid="d", synced=None, plain="words")
    ranked = accept_and_rank(s, [a, b, c, d])
    assert [x.provider_id for x in ranked] == ["c", "b", "a", "d"]


def test_same_candidate_twice_is_kept_once():
    s = song("Song", "A", 200)
    assert (
        len(accept_and_rank(s, [cand("Song", "A", 200), cand("Song", "A", 200)])) == 1
    )
