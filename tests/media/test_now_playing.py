"""Session choice, song changes, timing maths and sources (plan 7.3, 7.4, A1 to A21)."""

from __future__ import annotations

import pytest

from openjarvis.media.now_playing import (
    JARVIS_MUSIC_APP,
    CoverCache,
    JarvisMusicSource,
    MediaSession,
    NowPlayingReader,
    SessionChooser,
    SongTracker,
    SourceUnavailable,
    image_type,
    parse_watch_row,
    position_now,
    shrink_cover,
    site_from_window_titles,
)


def s(
    app="a",
    title="T",
    artist="A",
    status="playing",
    duration=200.0,
    position=0.0,
    at=0.0,
    current=False,
    rate=1.0,
):
    return MediaSession(
        app_id=app,
        title=title,
        artist=artist,
        status=status,
        duration=duration,
        position=position,
        updated_at=at,
        is_current=current,
        rate=rate,
    )


def test_position_now_extrapolates_while_playing():
    assert position_now(s(position=72.71, at=1000.0), 1050.46) == pytest.approx(123.17)
    assert position_now(s(status="paused", position=72.71, at=1000.0), 1050.0) == 72.71
    assert position_now(s(position=10.0, at=0.0, rate=2.0), 5.0) == 20.0
    assert position_now(s(position=None), 5.0) is None


def test_chooser_picks_playing_and_needs_a_second_to_take_over():
    c = SessionChooser()
    a, b = s("a"), s("b", status="paused")
    assert c.choose([a, b], 0.0).app_id == "a"
    b_playing = s("b")
    assert c.choose([a, b_playing], 1.0).app_id == "a"  # b just started
    assert c.choose([a, b_playing], 2.1).app_id == "b"  # played for over a second


def test_paused_current_session_keeps_lyrics_until_another_plays():
    c = SessionChooser()
    assert c.choose([s("a")], 0.0).app_id == "a"
    assert (
        c.choose([s("a", status="paused"), s("b", status="paused")], 1.0).app_id == "a"
    )
    assert c.choose([s("a", status="paused"), s("b")], 2.0).app_id == "a"
    assert c.choose([s("a", status="paused"), s("b")], 3.1).app_id == "b"


def test_tie_goes_to_windows_current_session_and_pin():
    c = SessionChooser()
    assert c.choose([s("a"), s("b", current=True)], 0.0).app_id == "b"
    pinned = SessionChooser()
    pinned.pin = "python"
    assert (
        pinned.choose([s("Spotify.exe"), s("python.exe")], 0.0).app_id == "python.exe"
    )
    assert pinned.choose([s("Spotify.exe")], 1.0) is None


def test_player_closed_means_nothing_chosen():
    c = SessionChooser()
    c.choose([s("a")], 0.0)
    assert c.choose([], 1.0) is None


def test_song_tracker_settles_and_reports_leaving_at_once():
    t = SongTracker(settle=0.6)
    assert not t.update(s(title="One"), 0.0).changed
    assert t.update(s(title="One"), 0.7).changed
    leave = t.update(s(title="Two"), 1.0)
    assert leave.leaving and not leave.changed and leave.song.title == "One"
    assert not t.update(
        s(title="Two", duration=180), 1.3
    ).changed  # length still settling
    assert t.update(s(title="Two", duration=180), 2.0).changed


def test_same_song_restart_is_not_a_change():
    t = SongTracker(settle=0.0)
    t.update(s(position=150.0), 0.0)
    change = t.update(s(position=0.5), 1.0)
    assert not change.changed and not change.leaving


def test_length_change_is_a_new_song():
    t = SongTracker(settle=0.0)
    t.update(s(duration=200.0), 0.0)
    assert not t.update(s(duration=200.8), 1.0).changed
    assert t.update(s(duration=230.0), 2.0).changed


def test_site_from_window_titles():
    wins = [
        "Lemon | YouTube Music \N{EM DASH} YouTube Music in Mozilla Firefox",
        "Queen - Bohemian Rhapsody - YouTube \N{EM DASH} Mozilla Firefox",
        "晴天_哔哩哔哩_bilibili \N{EM DASH} Mozilla Firefox",
    ]
    assert site_from_window_titles("Lemon", wins) == "youtube_music"
    assert site_from_window_titles("Queen - Bohemian Rhapsody", wins) == "youtube"
    assert site_from_window_titles("晴天", wins) == "bilibili"
    assert site_from_window_titles("Unknown", wins) == ""
    generic = ["YouTube Music \N{EM DASH} YouTube Music in Mozilla Firefox"]
    assert site_from_window_titles("靈魂相認", generic) == "youtube_music"
    assert site_from_window_titles("靈魂相認", wins + generic) == "youtube_music"


def test_parse_watch_row():
    row = {
        "app": "Spotify.exe",
        "title": "T",
        "artist": "A",
        "status": 4,
        "rate": 1,
        "type": 1,
        "pos": 30.5,
        "start": 0,
        "end": 180.0,
        "updated": 1_700_000_000_000,
        "current": True,
    }
    m = parse_watch_row(row)
    assert (m.status, m.position, m.duration, m.updated_at, m.playback_type) == (
        "playing",
        30.5,
        180.0,
        1_700_000_000.0,
        "music",
    )
    empty = parse_watch_row(
        {"app": "x", "status": 5, "pos": 0, "start": 0, "end": 0, "updated": 0}
    )
    assert (
        empty.position is None and empty.duration is None and empty.updated_at is None
    )


class _Player:
    def __init__(self, record):
        self.record = record

    def now_playing(self):
        return self.record


def test_jarvis_music_source_positions_from_start_time():
    src = JarvisMusicSource(
        _Player(
            {
                "title": "Video title",
                "track": "Song",
                "artist": "A",
                "started_at": 100.0,
                "duration": 200,
            }
        ),
        clock=lambda: 130.0,
    )
    (m,) = src.read()
    assert (m.app_id, m.title, m.artist, m.position, m.duration, m.source) == (
        JARVIS_MUSIC_APP,
        "Song",
        "A",
        30.0,
        200.0,
        "jarvis",
    )
    assert JarvisMusicSource(_Player(None)).read() == []


class _Broken:
    def read(self):
        raise SourceUnavailable("no media sessions")

    def close(self):
        pass


def test_reader_marks_unavailable_and_keeps_jarvis_music():
    states = []
    reader = NowPlayingReader(
        states.append,
        windows_source=lambda: _Broken(),
        music_source=JarvisMusicSource(
            _Player({"title": "Song", "started_at": 0.0}), clock=lambda: 5.0
        ),
        fullscreen=lambda: False,
        clock=lambda: 5.0,
    )
    st = reader.poll_once()
    assert not st.available and st.session is not None and st.session.source == "jarvis"
    st = reader.poll_once()  # not retried for a minute
    assert not st.available


def test_a_missing_artist_reported_as_null_is_empty():
    m = parse_watch_row({"app": "firefox", "title": "Song", "artist": "null"})
    assert m.artist == "" and m.title == "Song"
    assert parse_watch_row({"app": "x", "artist": " undefined "}).artist == ""


def test_cover_is_read_after_the_song_settles_and_again_later():
    cache = CoverCache(ages=(0.5, 3.0))
    song = ("T", "A", "")
    assert not cache.due("app", song, 0.0)
    assert not cache.due("app", song, 0.4)
    assert cache.due("app", song, 0.6)
    cache.store("app", b"old", "image/png")
    assert not cache.due("app", song, 1.0)
    assert cache.due("app", song, 3.1)
    # A read that found nothing keeps the picture read before.
    cache.store("app", b"", "")
    assert cache.get("app", song) == (b"old", "image/png")
    assert not cache.due("app", song, 60.0)
    # Another song starts over, and has no picture until one is read.
    assert not cache.due("app", ("U", "A", ""), 61.0)
    assert cache.get("app", ("U", "A", "")) == (b"", "")
    cache.forget_except(set())
    assert cache.get("app", ("U", "A", "")) == (b"", "")


def test_cover_pictures_are_shrunk_and_typed():
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGBA", (600, 400), (200, 10, 10, 255)).save(out, "PNG")
    data, kind = shrink_cover(out.getvalue(), size=128)
    assert kind == "image/jpeg" and image_type(data) == "image/jpeg"
    with Image.open(io.BytesIO(data)) as img:
        assert max(img.size) == 128
    assert shrink_cover(b"not a picture") == (b"not a picture", "")
    assert image_type(b"\x89PNG....") == "image/png"
    assert image_type(b"text") == ""


def test_cover_formats_players_do_not_use_are_not_decoded():
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (64, 64)).save(out, "TIFF")
    tiff = out.getvalue()
    assert shrink_cover(tiff) == (tiff, "")
