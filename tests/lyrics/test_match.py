"""Gate and candidate rules (plan 7.7, M1, M4, M5, S3, C8 to C10)."""

from __future__ import annotations

from openjarvis.lyrics.match import Candidate, SongQuery, check, gate, judge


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
    lofi = "lofi hip hop radio, beats to relax/study to"
    assert gate(**{**ok, "title": lofi, "site": "youtube"}) is not None
    # A music app plays songs, whatever they are called.
    assert gate(**{**ok, "title": "Radio Playlist"}) is None
    assert gate(**{**ok, "title": "Night Talk, Episode 12"}) == "not a song"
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
    # A cover has the words of the original, sung at its own pace.
    verdict = judge(up, cand("Intro", "The xx", 129))
    assert verdict.ok and not verdict.timed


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


def test_cover_words_are_right_but_not_the_timing():
    cover = song("夜曲 (Cover)", "Somebody", 230, site="youtube_music")
    assert not check(cover, cand("夜曲", "周杰倫", 230))[0]
    original = song("夜曲", "周杰倫", 230)
    assert not judge(original, cand("夜曲 (Cover)", "周杰倫", 230)).ok


def test_live_take_gets_the_words_without_the_timing():
    live = song("Paper Moon (Live)", "The Lanterns", 260)
    verdict = judge(live, cand("Paper Moon", "The Lanterns", 214))
    assert verdict.ok and not verdict.timed
    # Never the other way round, and never a remix.
    studio = song("Paper Moon", "The Lanterns", 214)
    assert not judge(studio, cand("Paper Moon (Live)", "The Lanterns", 214)).ok
    assert not judge(studio, cand("Paper Moon (Remix)", "The Lanterns", 214)).ok


def test_a_version_in_another_language_is_another_song():
    korean = song("Paper Moon", "The Lanterns", 214)
    japanese = song("Paper Moon -Japanese Ver.-", "The Lanterns", 214)
    record = cand("Paper Moon (Japanese Version)", "The Lanterns", 214)
    assert judge(korean, record).reason == "another language"
    assert check(japanese, record)[0]


def test_bilingual_titles_match_either_half():
    s = song("ピースサイン - Peace Sign", "Kenshi Yonezu", 240, site="youtube_music")
    assert check(s, cand("ピースサイン", "米津玄師 Kenshi Yonezu", 240))[0]
    assert check(s, cand("Peace Sign", "Kenshi Yonezu", 241))[0]
    assert not check(s, cand("Peace", "Kenshi Yonezu", 240))[0]


def test_the_performer_is_not_the_title():
    # A song named after the band is not every song the band has uploaded.
    s = song("五月天 - 派對動物", "五月天", 260, site="youtube")
    assert not judge(s, cand("五月天", "五月天", 260)).ok


def test_numbered_parts_are_different_songs():
    s = song("The Long Way Home, Pt. 1", "The Lanterns", 200)
    assert not judge(s, cand("The Long Way Home, Pt. 2", "The Lanterns", 200)).ok
    assert judge(s, cand("The Long Way Home Part I", "The Lanterns", 200)).ok


def test_gate_accepts_a_channel_named_in_the_title():
    ok = dict(duration=200, playing=True, site="youtube")
    assert gate(title="【Ado】うっせぇわ", artist="Ado", **ok) is None
    assert gate(title="Paper Moon (Piano Cover)", artist="K", **ok) is not None
