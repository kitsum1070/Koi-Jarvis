"""Title and artist cleaning, folding and script detection (plan 7.7, C1 to C14)."""

from __future__ import annotations

import pytest

from openjarvis.lyrics.normalise import (
    clean_artist,
    clean_song,
    fold,
    other_script,
    script_lang,
    split_artists,
)

# (title, artist, site, clean title, clean artist, variants)
CASES = [
    # YouTube official uploads
    (
        "Bohemian Rhapsody (Official Video Remastered)",
        "Queen Official",
        "youtube",
        "Bohemian Rhapsody",
        "Queen",
        set(),
    ),
    (
        "Queen - Bohemian Rhapsody",
        "QueenVEVO",
        "youtube",
        "Bohemian Rhapsody",
        "Queen",
        set(),
    ),
    (
        "Taylor Swift - Anti-Hero (Official Music Video)",
        "TaylorSwiftVEVO",
        "youtube",
        "Anti-Hero",
        "Taylor Swift",
        set(),
    ),
    (
        "Adele - Hello (Official Music Video)",
        "AdeleVEVO",
        "youtube",
        "Hello",
        "Adele",
        set(),
    ),
    (
        "Coldplay - Yellow (Official Video)",
        "Coldplay",
        "youtube",
        "Yellow",
        "Coldplay",
        set(),
    ),
    (
        "Rick Astley - Never Gonna Give You Up (Official Music Video)",
        "Rick Astley",
        "youtube",
        "Never Gonna Give You Up",
        "Rick Astley",
        set(),
    ),
    (
        "Billie Eilish - bad guy (Official Audio)",
        "Billie Eilish",
        "youtube",
        "bad guy",
        "Billie Eilish",
        set(),
    ),
    (
        "Ed Sheeran - Shape of You [Official Lyric Video]",
        "Ed Sheeran",
        "youtube",
        "Shape of You",
        "Ed Sheeran",
        set(),
    ),
    (
        "Imagine Dragons - Believer (Lyrics)",
        "7clouds",
        "youtube",
        "Believer",
        "Imagine Dragons",
        set(),
    ),
    (
        "The Weeknd - Blinding Lights (Official Audio) [HD]",
        "TheWeekndVEVO",
        "youtube",
        "Blinding Lights",
        "The Weeknd",
        set(),
    ),
    (
        "Daft Punk – Get Lucky (Official Audio) ft. Pharrell Williams, Nile Rodgers",
        "Daft Punk",
        "youtube",
        "Get Lucky",
        "Daft Punk",
        set(),
    ),
    (
        "Song Name (feat. Someone) [Lyrics]",
        "Main Artist",
        "youtube",
        "Song Name",
        "Main Artist",
        set(),
    ),
    ("Yellow", "Coldplay - Topic", "youtube", "Yellow", "Coldplay", set()),
    ("晴天", "周杰倫 - Topic", "youtube", "晴天", "周杰倫", set()),
    # Variants
    ("Lemon (Live at Budokan)", "米津玄師", "", "Lemon", "米津玄師", {"live"}),
    ("Song Name (Sped Up)", "Main Artist", "", "Song Name", "Main Artist", {"sped up"}),
    (
        "Song Name (slowed + reverb)",
        "Main Artist",
        "",
        "Song Name",
        "Main Artist",
        {"slowed"},
    ),
    (
        "Song Name - Acoustic",
        "Main Artist",
        "",
        "Song Name",
        "Main Artist",
        {"acoustic"},
    ),
    ("Song Name (Remix)", "Main Artist", "", "Song Name", "Main Artist", {"remix"}),
    (
        "Song Name (Instrumental)",
        "Main Artist",
        "",
        "Song Name",
        "Main Artist",
        {"instrumental"},
    ),
    (
        "Song Name (inst.)",
        "Main Artist",
        "",
        "Song Name",
        "Main Artist",
        {"instrumental"},
    ),
    (
        "Song Name [Nightcore]",
        "Some Channel",
        "youtube",
        "Song Name",
        "Some Channel",
        {"nightcore"},
    ),
    (
        "Bohemian Rhapsody - Remastered 2011",
        "Queen",
        "",
        "Bohemian Rhapsody",
        "Queen",
        set(),
    ),
    (
        "Bohemian Rhapsody - Live Aid",
        "Queen",
        "",
        "Bohemian Rhapsody",
        "Queen",
        {"live"},
    ),
    # Music apps keep dashes that belong to the title
    ("Anti-Hero", "Taylor Swift", "youtube_music", "Anti-Hero", "Taylor Swift", set()),
    ("Self-Control", "Frank Ocean", "", "Self-Control", "Frank Ocean", set()),
    # Bilibili
    (
        "【中字】周杰伦《晴天》MV_哔哩哔哩_bilibili",
        "某UP主",
        "bilibili",
        "晴天",
        "周杰伦",
        set(),
    ),
    (
        "周杰伦 - 稻香 (官方MV)_哔哩哔哩_bilibili",
        "某UP主",
        "bilibili",
        "稻香",
        "周杰伦",
        set(),
    ),
    ("【4K修复】周杰伦《七里香》MV", "某UP主", "bilibili", "七里香", "周杰伦", set()),
    ("《红豆》王菲 完整版", "某UP主", "bilibili", "红豆", "", set()),
    ("【周杰伦】告白气球 动态歌词", "某UP主", "bilibili", "告白气球", "周杰伦", set()),
    ("【翻唱】晴天", "某UP主", "bilibili", "晴天", "", set()),
    ("米津玄師《Lemon》中日字幕", "某UP主", "bilibili", "Lemon", "米津玄師", set()),
    (
        "YOASOBI「夜に駆ける」Official Music Video",
        "Ayase / YOASOBI",
        "youtube",
        "夜に駆ける",
        "YOASOBI",
        set(),
    ),
    ("米津玄師 MV「Lemon」", "米津玄師", "youtube", "Lemon", "米津玄師", set()),
    (
        "King Gnu - 白日",
        "King Gnu official YouTube channel",
        "youtube",
        "白日",
        "King Gnu",
        set(),
    ),
    (
        "IU(아이유) _ Blueming(블루밍) MV",
        "1theK (원더케이)",
        "youtube",
        "Blueming",
        "IU",
        set(),
    ),
    (
        "BTS (방탄소년단) 'Dynamite' Official MV",
        "HYBE LABELS",
        "youtube",
        "Dynamite",
        "BTS",
        set(),
    ),
    # Full width and symbols
    ("Ｌｅｍｏｎ", "米津玄師", "", "Lemon", "米津玄師", set()),
    (
        "Song Name 【MV】",
        "Main Artist",
        "youtube_music",
        "Song Name",
        "Main Artist",
        set(),
    ),
    (
        "Song Name | Official Video",
        "Main Artist",
        "youtube",
        "Song Name",
        "Main Artist",
        set(),
    ),
    ("MV Song Name", "Main Artist", "youtube_music", "Song Name", "Main Artist", set()),
]


@pytest.mark.parametrize("title,artist,site,want_title,want_artist,variants", CASES)
def test_clean_song_table(title, artist, site, want_title, want_artist, variants):
    c = clean_song(title, artist, site=site)
    assert fold(c.title) == fold(want_title)
    if want_artist:
        assert fold(c.artist) == fold(want_artist) or any(
            fold(a) == fold(want_artist) for a in c.artists
        )
    assert set(c.variants) == variants


def test_table_has_at_least_forty_formats():
    assert len(CASES) >= 40


def test_uploader_artist_is_not_trusted_on_video_sites():
    assert clean_song("【翻唱】晴天", "某UP主", site="bilibili").artist_from_uploader
    assert clean_song(
        "Believer (Lyrics)", "7clouds", site="youtube"
    ).artist_from_uploader
    assert not clean_song(
        "Yellow", "Coldplay - Topic", site="youtube"
    ).artist_from_uploader
    assert not clean_song("Yellow", "Coldplay", site="").artist_from_uploader


def test_cover_is_flagged():
    c = clean_song("晴天 (Cover)", "Someone", site="youtube")
    assert c.cover and c.artist_from_uploader


def test_song_evidence_and_non_song():
    assert clean_song(
        "Queen - Bohemian Rhapsody", "QueenVEVO", site="youtube"
    ).song_evidence
    assert not clean_song(
        "My trip to Kyoto", "Travel Person", site="youtube"
    ).song_evidence
    assert clean_song(
        "lofi hip hop radio, beats to relax/study to", "Lofi Girl"
    ).non_song
    assert clean_song("My day in London | vlog", "Someone", site="youtube").non_song
    assert clean_song("Study with me 2 hours", "Someone", site="youtube").non_song
    assert not clean_song("Remix of the night (Remix)", "DJ", site="").non_song


def test_fold_ignores_width_case_punctuation_and_chinese_script():
    assert fold("Don't Stop Me Now!") == fold("dont stop me now")
    assert fold("Ｌｅｍｏｎ") == fold("lemon")
    assert fold("周杰倫") == fold("周杰伦")
    assert fold("刮風這天") == fold("刮风这天")


def test_other_script():
    assert other_script("周杰倫") == "周杰伦"
    assert other_script("周杰伦") == "周杰倫"
    assert other_script("Lemon") == ""


def test_script_lang():
    assert script_lang("夢ならばどれほどよかったでしょう") == "ja"
    assert script_lang("사랑해요") == "ko"
    assert script_lang("刮風這天我試過握著你手") == "zh-Hant"
    assert script_lang("刮风这天我试过握着你手") == "zh-Hans"
    assert script_lang("Is this the real life") == ""
    assert script_lang("مرحبا") == "ar"


def test_artists():
    assert clean_artist("QueenVEVO") == ("Queen", True)
    assert clean_artist("周杰倫 - Topic")[0] == "周杰倫"
    assert clean_artist("Queen Official")[0] == "Queen"
    assert split_artists("Simon & Garfunkel") == ["Simon", "Garfunkel"]
    assert split_artists("A feat. B") == ["A", "B"]
    assert split_artists("周杰倫、蔡依林") == ["周杰倫", "蔡依林"]
