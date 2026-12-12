"""Cache (7.9, G6, S4) and providers (LRCLIB, YouTube Music, local folder)."""

from __future__ import annotations

import time

import httpx
import pytest
import respx

from openjarvis.lyrics.lrc import parse_lrc
from openjarvis.lyrics.match import Candidate, SongQuery
from openjarvis.lyrics.providers import (
    LRCLIB_URL,
    USER_AGENT,
    LocalFolder,
    LookupOffline,
    LookupPaused,
    Lrclib,
    YoutubeMusic,
    candidate_from_lrclib,
    lrc_from_timed,
)
from openjarvis.lyrics.store import LyricsStore


def test_song_for_reuses_a_song_within_two_seconds(tmp_path):
    store = LyricsStore(tmp_path / "l.db")
    a = store.song_for("Bohemian Rhapsody", "Queen", 355_000)
    assert store.song_for("bohemian rhapsody!", "QUEEN", 356_500).key == a.key
    assert store.song_for("Bohemian Rhapsody", "Queen", 300_000).key != a.key


def test_match_choices_survive_and_settings_default(tmp_path):
    store = LyricsStore(tmp_path / "l.db")
    s = store.settings()
    assert s["online"] is False and s["show"] is True and s["global_offset_ms"] == 0
    key = store.song_for("T", "A", 200_000).key
    store.set_offset(key, 500)
    store.set_hidden(key, True)
    store.reject(key, "lrclib:1")
    store.set_match(key, None, "none")
    again = LyricsStore(tmp_path / "l.db").match(key)
    assert (
        again.offset_ms == 500 and again.hidden and again.rejected_ids == ["lrclib:1"]
    )
    assert store.update_settings(global_offset_ms=5000)["global_offset_ms"] == 1000


def test_none_found_expires_after_seven_days(tmp_path):
    store = LyricsStore(tmp_path / "l.db")
    key = store.song_for("T", "A", 200_000).key
    m = store.set_match(key, None, "none")
    assert not m.expired(m.checked_at + 3600)
    assert m.expired(m.checked_at + 8 * 24 * 3600)


def test_clear_cache_keeps_settings(tmp_path):
    store = LyricsStore(tmp_path / "l.db")
    store.update_settings(online=True)
    key = store.song_for("T", "A", 200_000).key
    store.save_candidates(
        key,
        [Candidate("lrclib", "1", "T", "A", duration=200, synced="[00:01.00]x")],
        [""],
    )
    store.clear_cache()
    assert store.counts() == {"songs": 0, "lyrics": 0, "matches": 0}
    assert store.settings()["online"] is True


def test_corrupt_cache_is_rebuilt(tmp_path):
    path = tmp_path / "l.db"
    path.write_bytes(b"this is not a database" * 100)
    store = LyricsStore(path)
    assert store.counts()["songs"] == 0


def test_local_folder_matches_by_tags_and_file_names(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "Queen - Bohemian Rhapsody.lrc").write_text("[00:01.00]a\n", "utf-8")
    (tmp_path / "sub" / "whatever.lrc").write_text(
        "[ti:晴天]\n[ar:周杰倫]\n[length:04:29]\n[00:01.00]b\n", "utf-8"
    )
    (tmp_path / "huge.lrc").write_bytes(b"x" * (300 * 1024))
    folder = LocalFolder(tmp_path)
    assert folder.lookup("Bohemian Rhapsody", "Queen")[0].synced.startswith(
        "[00:01.00]"
    )
    hit = folder.lookup("晴天", "周杰伦")
    assert hit and hit[0].duration == 269
    assert folder.lookup("Bohemian Rhapsody", "Someone Else") == []
    assert LocalFolder(tmp_path / "missing").lookup("x", "y") == []


ENTRY = {
    "id": 19079,
    "trackName": "Bohemian Rhapsody",
    "artistName": "Queen",
    "albumName": "A Night at the Opera",
    "duration": 355.0,
    "instrumental": False,
    "hasWordSync": False,
    "plainLyrics": "first",
    "syncedLyrics": "[00:00.15] first",
    "lyricsfile": "lines: []",
}


def test_candidate_shape():
    c = candidate_from_lrclib(ENTRY)
    assert (c.provider_id, c.title, c.duration, c.has_end_times) == (
        "19079",
        "Bohemian Rhapsody",
        355.0,
        True,
    )
    assert candidate_from_lrclib({"no": "id"}) is None
    assert candidate_from_lrclib({"id": "x"}) is None


@respx.mock
def test_lrclib_get_and_search_send_only_title_artist_album_length():
    get = respx.get(f"{LRCLIB_URL}/api/get").mock(
        return_value=httpx.Response(200, json=ENTRY)
    )
    search = respx.get(f"{LRCLIB_URL}/api/search").mock(
        return_value=httpx.Response(200, json=[ENTRY, {"bad": 1}])
    )
    lib = Lrclib()
    assert lib.get("Bohemian Rhapsody", "Queen", 355.2).provider_id == "19079"
    assert len(lib.search("Bohemian Rhapsody", "Queen")) == 1
    req = get.calls[0].request
    assert dict(req.url.params) == {
        "track_name": "Bohemian Rhapsody",
        "artist_name": "Queen",
        "duration": "355",
    }
    assert req.headers["user-agent"] == USER_AGENT
    assert "cookie" not in req.headers
    assert dict(search.calls[0].request.url.params) == {
        "track_name": "Bohemian Rhapsody",
        "artist_name": "Queen",
    }
    assert lib.requests == 2


@respx.mock
def test_lrclib_404_is_no_match_and_errors_pause():
    respx.get(f"{LRCLIB_URL}/api/get").mock(return_value=httpx.Response(404))
    lib = Lrclib()
    assert lib.get("x", "y", 200) is None
    respx.get(f"{LRCLIB_URL}/api/search").mock(
        side_effect=httpx.ConnectError("offline")
    )
    with pytest.raises(LookupOffline):
        lib.search("x")
    with pytest.raises(LookupPaused):
        lib.search("x")


@respx.mock
def test_lrclib_429_pauses_for_ten_minutes():
    import time

    respx.get(f"{LRCLIB_URL}/api/search").mock(return_value=httpx.Response(429))
    lib = Lrclib()
    with pytest.raises(LookupPaused):
        lib.search("x")
    assert lib.paused_until - time.time() > 590


@respx.mock
def test_lrclib_unknown_shape_is_no_match():
    respx.get(f"{LRCLIB_URL}/api/search").mock(
        return_value=httpx.Response(200, json={"oops": 1})
    )
    assert Lrclib().search("x") == []


# ---------------------------------------------------------------------------
# YouTube Music
# ---------------------------------------------------------------------------


class Row:
    def __init__(self, text, start, end):
        self.text, self.start_time, self.end_time = text, start, end


def ytm_result(video, title, artist="AGA", seconds=283):
    return {
        "videoId": video,
        "title": title,
        "artists": [{"name": artist, "id": "x"}],
        "album": {"name": "Album", "id": "y"},
        "duration_seconds": seconds,
    }


class FakeYtm:
    def __init__(self, results, lyrics=None, error=None):
        self.results = results
        self.found = lyrics
        self.error = error
        self.calls = []

    def search(self, q, filter=None, limit=None):
        self.calls.append(("search", q))
        if self.error:
            raise self.error
        return self.results

    def get_watch_playlist(self, video, limit=None):
        self.calls.append(("watch", video))
        return {"lyrics": f"MPLY{video}"}

    def get_lyrics(self, browse_id, timestamps=False):
        self.calls.append(("lyrics", browse_id))
        return self.found

    def get_album(self, browse_id):
        self.calls.append(("album", browse_id))
        return {"title": "Album", "year": "2019"}


TIMED = {
    "lyrics": [
        Row("♪", 0, 27170),
        Row("Every saturday", 27170, 33210),
        Row("同一卡位約好了你", 33210, 39660),
        Row("last", 50000, 55000),
    ],
    "hasTimestamps": True,
    "source": "Source: LyricFind",
}


CAFE = "Cafe Autumn (Cantonese Version)"


def cafe():
    return SongQuery.from_player(
        "Cafe Autumn (Cantonese Version)", "AGA", 283.0, site="youtube_music"
    )


def test_youtube_music_finds_timed_lyrics_under_a_bilingual_title():
    client = FakeYtm(
        [
            ytm_result("long", "Cafe Autumn (Cantonese Version)", seconds=400),
            ytm_result("other", "Cafe Autumn (Cantonese Version)", artist="Someone"),
            ytm_result("right", "沒有咖啡的喫茶店 (Cantonese Version) - " + CAFE),
        ],
        TIMED,
    )
    (cand,) = YoutubeMusic(client).lookup(cafe())
    assert cand.provider == "ytmusic" and cand.provider_id == "right"
    assert cand.title == "Cafe Autumn (Cantonese Version)" and cand.plain is None
    # Only the matching song's lyrics are fetched: three requests in all.
    assert [c[0] for c in client.calls] == ["search", "watch", "lyrics"]
    assert client.calls[0][1] == "Cafe Autumn (Cantonese Version) AGA"
    lines = parse_lrc(cand.synced, duration_ms=283_000).lines
    assert [(ln.start_ms, ln.end_ms, ln.text) for ln in lines] == [
        (27170, 33210, "Every saturday"),
        (33210, 39660, "同一卡位約好了你"),
        (50000, 55000, "last"),
    ]


def test_youtube_music_untimed_lyrics_are_plain():
    client = FakeYtm(
        [ytm_result("v", "Cafe Autumn (Cantonese Version)")],
        {"lyrics": "one\ntwo", "hasTimestamps": False, "source": "x"},
    )
    (cand,) = YoutubeMusic(client).lookup(cafe())
    assert cand.synced is None and cand.plain == "one\ntwo"


def test_youtube_music_without_a_match_fetches_no_lyrics():
    client = FakeYtm([ytm_result("v", "Another Song")], TIMED)
    assert YoutubeMusic(client).lookup(cafe()) == []
    assert [c[0] for c in client.calls] == ["search"]


def test_youtube_music_offline_pauses_lookups():
    import requests

    ytm = YoutubeMusic(FakeYtm([], error=requests.ConnectionError("down")))
    with pytest.raises(LookupOffline):
        ytm.lookup(cafe())
    with pytest.raises(LookupPaused):
        ytm.lookup(cafe())
    assert ytm.paused_until > 0


def test_youtube_music_answer_of_another_shape_is_nothing():
    client = FakeYtm([ytm_result("v", "Cafe Autumn (Cantonese Version)")], ["odd"])
    assert YoutubeMusic(client).lookup(cafe()) == []
    assert YoutubeMusic(FakeYtm({"not": "a list"})).lookup(cafe()) == []


def test_lrc_from_timed_accepts_dicts_and_rejects_bad_rows():
    text = lrc_from_timed([{"text": "a", "start_time": 61500, "end_time": 62000}])
    assert text == "[01:01.500]a\n[01:02.000]"
    assert lrc_from_timed([{"text": "a", "start_time": "soon"}]) is None
    assert lrc_from_timed([]) is None


def test_youtube_music_details_give_the_page_album_and_year():
    client = FakeYtm([ytm_result("right", "Cafe Autumn (Cantonese Version)")])
    found = YoutubeMusic(client).details(cafe())
    assert found == {
        "videoId": "right",
        "album": "Album",
        "albumId": "y",
        "year": "2019",
    }
    assert [c[0] for c in client.calls] == ["search", "album"]


def test_youtube_music_details_without_a_match_are_empty():
    client = FakeYtm([ytm_result("v", "Another Song")])
    assert YoutubeMusic(client).details(cafe()) == {}
    assert [c[0] for c in client.calls] == ["search"]


def test_saved_details_and_clearing_them(tmp_path):
    store = LyricsStore(tmp_path / "l.db")
    assert store.details("k") is None
    store.save_details("k", {"year": "2001"})
    assert store.details("k") == {"year": "2001"}
    # Found missing: asked again only after a week.
    store.save_details("none", {})
    assert store.details("none") == {}
    assert store.details("none", now=time.time() + 8 * 24 * 3600) is None
    store.clear_cache()
    assert store.details("k") is None
