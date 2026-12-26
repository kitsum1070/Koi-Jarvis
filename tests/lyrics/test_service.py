"""The live service with a fake reader: lookups, anchors, controls, privacy (S1, S2)."""

from __future__ import annotations

import time
from dataclasses import replace

import httpx
import pytest
import respx

from openjarvis.lyrics import service as service_mod
from openjarvis.lyrics.finder import MAX_LRCLIB_REQUESTS
from openjarvis.lyrics.match import Candidate
from openjarvis.lyrics.providers import LRCLIB_URL, LocalFolder, Lrclib
from openjarvis.lyrics.service import LyricsService
from openjarvis.lyrics.store import LyricsStore
from openjarvis.media.now_playing import (
    MediaSession,
    ReaderState,
    SessionChooser,
    SongChange,
)

LRC = "[00:01.00]one\n[00:04.00]two\n[00:07.00]three\n"
OTHER_LRC = "[00:02.00]green apples\n[00:05.00]under a paper moon\n"


def record(id=7, title="Song", artist="Artist", duration=201, lrc=LRC, **more):
    return {
        "id": id,
        "trackName": title,
        "artistName": artist,
        "albumName": "",
        "duration": duration,
        "instrumental": False,
        "syncedLyrics": lrc,
        "plainLyrics": None,
        **more,
    }


def lrclib_has(*records):
    """lrclib.net with these records under whatever title it is asked for."""

    def answer(request):
        asked = request.url.params.get("track_name", "").lower()
        hits = [r for r in records if asked and asked in r["trackName"].lower()]
        return httpx.Response(200, json=hits)

    respx.get(f"{LRCLIB_URL}/api/get").mock(return_value=httpx.Response(404))
    return respx.get(f"{LRCLIB_URL}/api/search").mock(side_effect=answer)


class FakeReader:
    def __init__(self, cb):
        self.cb = cb
        self.chooser = SessionChooser()
        self.running = False
        self.tracker = type("T", (), {"_started": True})()

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


def session(
    title="Song",
    artist="Artist",
    duration=200.0,
    status="playing",
    position=10.0,
    at=None,
    app="Spotify.exe",
):
    return MediaSession(
        app_id=app,
        title=title,
        artist=artist,
        status=status,
        position=position,
        duration=duration,
        updated_at=at if at is not None else time.time(),
        playback_type="music",
    )


def state(s, *, changed=False, leaving=False, now=None, fullscreen=False):
    now = now if now is not None else time.time()
    from openjarvis.media.now_playing import position_now

    return ReaderState(
        session=s,
        position=position_now(s, now) if s else None,
        read_at=now,
        change=SongChange(s, changed=changed, leaving=leaving),
        fullscreen=fullscreen,
    )


@pytest.fixture(autouse=True)
def _no_youtube_music(monkeypatch):
    # Tests that want YouTube Music pass a fake one.
    monkeypatch.setattr(service_mod, "_youtube_music", lambda: None)


@pytest.fixture
def svc(tmp_path):
    store = LyricsStore(tmp_path / "l.db")
    service = LyricsService(
        store,
        local=LocalFolder(tmp_path / "lyrics"),
        lrclib=Lrclib(),
        reader_factory=FakeReader,
        site_of=lambda title: "",
        idle_stop_s=0.05,
    )
    service.msgs = []
    service.sub = service.subscribe(service.msgs.append)
    yield service
    service.shutdown()


def kinds(svc, kind):
    return [m for m in svc.msgs if m["type"] == kind]


def play(svc, s):
    svc._on_state(state(s, changed=True))
    assert svc._lookup_done.wait(3)


@respx.mock
def test_online_off_sends_nothing(svc):
    route = respx.route(host="lrclib.net").mock(
        return_value=httpx.Response(200, json={})
    )
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "lookup_off"
    assert not route.called


@respx.mock
def test_online_lookup_then_cache_without_requests(svc):
    svc.store.update_settings(online=True)
    search = lrclib_has(record())
    play(svc, session())
    msg = kinds(svc, "lyrics")[-1]
    assert msg["status"] == "synced" and [ln["text"] for ln in msg["lines"]] == [
        "one",
        "two",
        "three",
    ]
    assert search.call_count == 1 and svc.requests_last_song == 1
    params = dict(search.calls[0].request.url.params)
    assert params == {"track_name": "Song", "artist_name": "Artist"}
    play(svc, session(title="Other", duration=180))
    asked = search.call_count
    play(svc, session())
    assert search.call_count == asked  # the first song costs nothing again
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"


@respx.mock
def test_few_requests_and_none_is_cached(svc):
    svc.store.update_settings(online=True)
    respx.get(f"{LRCLIB_URL}/api/get").mock(return_value=httpx.Response(404))
    search = respx.get(f"{LRCLIB_URL}/api/search").mock(
        return_value=httpx.Response(200, json=[])
    )
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "none"
    assert svc.requests_last_song <= MAX_LRCLIB_REQUESTS
    calls = search.call_count
    play(svc, session(title="Other"))
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "none"
    # Only "Other" was looked up.
    assert search.call_count - calls <= MAX_LRCLIB_REQUESTS


@respx.mock
def test_offline_is_not_saved_as_none(svc):
    svc.store.update_settings(online=True)
    respx.route(host="lrclib.net").mock(side_effect=httpx.ConnectError("down"))
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "offline"
    assert (
        svc.store.match(svc._song_key) is None
        or svc.store.match(svc._song_key).status != "none"
    )


@respx.mock
def test_offline_lookup_is_retried_while_the_song_plays(svc, monkeypatch):
    import openjarvis.lyrics.providers as providers
    import openjarvis.lyrics.service as service

    monkeypatch.setattr(providers, "OFFLINE_BACKOFF_S", (0.05, 0.05, 0.05))
    monkeypatch.setattr(service, "RETRY_MARGIN_S", 0.02)
    svc.store.update_settings(online=True)
    get = respx.get(f"{LRCLIB_URL}/api/search").mock(
        side_effect=[
            httpx.ConnectError("down"),
            httpx.ConnectError("down"),
            httpx.Response(200, json=[record()]),
        ]
    )
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "offline"
    deadline = time.monotonic() + 3
    while (
        kinds(svc, "lyrics")[-1]["status"] != "synced" and time.monotonic() < deadline
    ):
        time.sleep(0.02)
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"
    assert get.call_count == 3

    # A song that is no longer playing is not retried.
    get.side_effect = httpx.ConnectError("down")
    play(svc, session(title="Other", duration=180))
    assert kinds(svc, "lyrics")[-1]["status"] == "offline"
    play(svc, session())  # cached, so no request
    calls = get.call_count
    time.sleep(0.25)
    assert get.call_count == calls
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"


def test_local_file_wins_and_controls(svc, tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Artist - Song.lrc").write_text(LRC, "utf-8")
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"
    svc.nudge_offset(500)
    assert kinds(svc, "lyrics")[-1]["offsetMs"] == 500
    svc.update_settings(global_offset_ms=-200)
    assert kinds(svc, "lyrics")[-1]["offsetMs"] == 300
    svc.hide_song(True)
    assert (
        kinds(svc, "lyrics")[-1]["status"] == "hidden"
        and kinds(svc, "lyrics")[-1]["lines"] == []
    )
    svc.hide_song(False)
    snap = svc.wrong()
    assert snap["lyrics"]["status"] == "none"
    # Choices stay for the song.
    play(svc, session(title="Other"))
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "none"
    assert svc.store.match(svc._song_key).offset_ms == 500


def test_not_a_song_is_never_looked_up(svc):
    play(svc, session(title="Advertisement", artist="", duration=30.5))
    assert kinds(svc, "snapshot")[-1]["lyrics"]["status"] == "not_song"
    play(svc, session(title="A podcast episode", duration=3000))
    assert kinds(svc, "snapshot")[-1]["lyrics"]["status"] == "not_song"


def test_no_timeline_is_no_timing(svc):
    play(svc, session(duration=None, position=None))
    assert kinds(svc, "snapshot")[-1]["lyrics"]["status"] == "no_timing"


def test_leaving_clears_lines_at_once(svc, tmp_path):
    (tmp_path / "lyrics").mkdir()
    (tmp_path / "lyrics" / "Artist - Song.lrc").write_text(LRC, "utf-8")
    play(svc, session())
    svc._on_state(state(session(title="Next"), leaving=True))
    last = kinds(svc, "lyrics")[-1]
    assert last["status"] == "loading" and last["lines"] == []


def test_anchors_only_when_the_clock_would_be_wrong(svc):
    t0 = 1000.0
    s = session(position=10.0, at=t0)
    svc._on_state(state(s, changed=True, now=t0))
    n = len(kinds(svc, "playback"))
    for i in range(1, 20):  # 5 s of steady playing
        svc._on_state(state(s, now=t0 + i * 0.25))
    assert len(kinds(svc, "playback")) == n
    seek = session(position=60.0, at=t0 + 5.2)
    svc._on_state(state(seek, now=t0 + 5.25))
    assert kinds(svc, "playback")[-1]["positionMs"] == pytest.approx(60050, abs=5)
    paused = session(status="paused", position=61.0, at=t0 + 6.2)
    svc._on_state(state(paused, now=t0 + 6.25))
    assert kinds(svc, "playback")[-1]["status"] == "paused"
    n = len(kinds(svc, "playback"))
    svc._on_state(state(paused, now=t0 + 6.25 + 15.1))
    assert len(kinds(svc, "playback")) == n + 1  # heartbeat


def test_a_player_that_keeps_drifting_hides_the_song(svc, tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Artist - Song.lrc").write_text(LRC, "utf-8")
    t0 = time.time()
    svc._on_state(state(session(position=10.0, at=t0), changed=True, now=t0))
    assert svc._lookup_done.wait(3)
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"
    # The player runs fast but reports rate 1: every 20 s it is 1.5 s ahead.
    pos = 10.0
    for i in range(1, 3):
        pos += 21.5
        svc._on_state(state(session(position=pos, at=t0 + i * 20), now=t0 + i * 20))
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"  # twice is not yet a pattern
    pos += 21.5
    svc._on_state(state(session(position=pos, at=t0 + 60), now=t0 + 60))
    assert kinds(svc, "lyrics")[-1]["status"] == "no_timing"
    # The next song starts trusted again.
    svc._on_state(state(session(title="Other", position=0.0), changed=True))
    assert svc._lookup_done.wait(3)
    assert kinds(svc, "lyrics")[-1]["status"] != "no_timing"


def test_impossible_positions_are_unknown(svc):
    s = session(position=500.0, duration=200.0)
    svc._on_state(state(s, changed=True))
    assert kinds(svc, "playback")[-1]["status"] == "unknown"


def test_full_screen_and_display(svc):
    svc._on_state(state(None, fullscreen=True))
    assert kinds(svc, "display")[-1]["fullscreen"] is True
    svc.store.update_settings(hide_fullscreen=False)
    svc.update_settings(show=False)
    d = kinds(svc, "display")[-1]
    assert d["show"] is False and d["fullscreen"] is False


def test_reader_runs_only_while_wanted(svc):
    svc.hello(svc.sub, want=True)
    assert svc.reader_running
    assert kinds(svc, "snapshot")[-1]["v"] == 1
    svc.unsubscribe(svc.sub)
    time.sleep(0.3)
    assert not svc.reader_running


def test_reader_does_not_run_when_lyrics_are_off(svc):
    svc.store.update_settings(show=False)
    svc.hello(svc.sub, want=True)
    assert not svc.reader_running
    svc.update_settings(show=True)
    assert svc.reader_running


def test_current_line_and_full_text(svc, tmp_path):
    (tmp_path / "lyrics").mkdir()
    (tmp_path / "lyrics" / "Artist - Song.lrc").write_text(LRC, "utf-8")
    play(svc, session(position=4.5))
    now = svc.current()
    assert (
        now["line"] == "two" and now["before"] == ["one"] and now["after"] == ["three"]
    )
    assert svc.full_text()["text"] == "one\ntwo\nthree"


def test_chinese_lyrics_in_the_chosen_script(svc, tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Artist - Song.lrc").write_text(
        "[00:01.00]后来我总算学会了\n[00:04.00]如何去爱\n", "utf-8"
    )
    play(svc, session())
    msg = kinds(svc, "lyrics")[-1]
    assert msg["lang"] == "zh-Hans" and msg["lines"][0]["text"] == "后来我总算学会了"
    svc.update_settings(chinese="traditional")
    msg = kinds(svc, "lyrics")[-1]
    assert msg["lang"] == "zh-Hant"
    assert [ln["text"] for ln in msg["lines"]] == ["後來我總算學會了", "如何去愛"]
    assert "如何去愛" in svc.full_text()["text"]
    svc.update_settings(chinese="nonsense")
    assert svc.settings()["chinese"] == "traditional"
    svc.update_settings(chinese="as_found")
    assert kinds(svc, "lyrics")[-1]["lines"][0]["text"] == "后来我总算学会了"


def test_stray_simplified_characters_in_traditional_lyrics(svc, tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Artist - Song.lrc").write_text(
        "[00:01.00]明知爱好變化似天氣\n[00:04.00]誰人更像最愛沒法比\n", "utf-8"
    )
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["lang"] == "zh-Hant"
    svc.update_settings(chinese="traditional")
    msg = kinds(svc, "lyrics")[-1]
    assert [ln["text"] for ln in msg["lines"]] == [
        "明知愛好變化似天氣",
        "誰人更像最愛沒法比",
    ]


def test_japanese_lyrics_are_never_converted(svc, tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Artist - Song.lrc").write_text(
        "[00:01.00]沈むように溶けてゆくように\n", "utf-8"
    )
    svc.update_settings(chinese="traditional")
    play(svc, session())
    msg = kinds(svc, "lyrics")[-1]
    assert (
        msg["lang"] == "ja" and msg["lines"][0]["text"] == "沈むように溶けてゆくように"
    )


class FakeYoutubeMusic:
    paused_until = 0.0

    def __init__(self, lrc_text=LRC):
        self.lrc = lrc_text
        self.queries = []
        self.detail_queries = []

    def details(self, query):
        self.detail_queries.append(query.title)
        return {"videoId": "vid", "album": "Album", "albumId": "MPRE", "year": "2020"}

    def search_songs(self, words):
        self.queries.append(words)
        title = words.removesuffix(" Artist")
        found = Candidate("ytmusic", "vid", title, "Artist", duration=200, plain="?")
        return [(found, {})]

    def words_of(self, probe):
        return [replace(probe, synced=self.lrc, plain=None)] if self.lrc else []

    def artist_names(self, artist):
        return [artist]


@pytest.fixture
def svc_ytm(tmp_path):
    service = LyricsService(
        LyricsStore(tmp_path / "l.db"),
        local=LocalFolder(tmp_path / "lyrics"),
        lrclib=Lrclib(),
        ytmusic=FakeYoutubeMusic(),
        reader_factory=FakeReader,
        site_of=lambda title: "",
        idle_stop_s=0.05,
    )
    service.msgs = []
    service.sub = service.subscribe(service.msgs.append)
    yield service
    service.shutdown()


@respx.mock
def test_youtube_music_is_asked_when_lrclib_has_nothing(svc_ytm):
    svc = svc_ytm
    svc.store.update_settings(online=True)
    lrclib_has()
    play(svc, session())
    msg = kinds(svc, "lyrics")[-1]
    assert msg["status"] == "synced" and msg["provider"] == "ytmusic"
    assert [ln["text"] for ln in msg["lines"]] == ["one", "two", "three"]
    # Cached: playing it again asks neither site.
    play(svc, session(title="Other"))
    asked = len(svc.ytmusic.queries)
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["provider"] == "ytmusic"
    assert len(svc.ytmusic.queries) == asked


@respx.mock
def test_youtube_music_is_not_asked_when_lrclib_has_timed_lyrics(svc_ytm):
    svc = svc_ytm
    svc.store.update_settings(online=True)
    lrclib_has(record(lrc=LRC + "[00:10.00]and that was the song\n"))
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["provider"] == "lrclib"
    assert svc.ytmusic.queries == []


@respx.mock
def test_youtube_music_answers_while_lrclib_is_offline(svc_ytm):
    svc = svc_ytm
    svc.store.update_settings(online=True)
    respx.route(host="lrclib.net").mock(side_effect=httpx.ConnectError("down"))
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"


@respx.mock
def test_nothing_anywhere_is_none_and_online_off_asks_neither(svc_ytm):
    svc = svc_ytm
    svc.ytmusic.lrc = ""
    lrclib_has()
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["status"] == "lookup_off"
    assert svc.ytmusic.queries == []
    svc.store.update_settings(online=True)
    play(svc, session(title="Other"))
    assert kinds(svc, "lyrics")[-1]["status"] == "none"
    assert svc.ytmusic.queries == ["Other Artist"]


def test_cover_art_arriving_late_updates_the_track(svc):
    s = session()
    play(svc, s)
    snap = kinds(svc, "snapshot")[-1]
    assert snap["track"]["cover"] == "" and snap["track"]["album"] == ""
    assert snap["track"]["site"] == ""
    assert svc.cover() == (b"", "")
    with_cover = replace(s, cover=b"\x89PNGpicture", cover_type="image/png")
    svc._on_state(state(with_cover))
    (msg,) = kinds(svc, "track")
    assert msg["track"]["key"] == snap["track"]["key"] and msg["track"]["cover"]
    assert svc.cover() == (b"\x89PNGpicture", "image/png")
    # The same picture again says nothing new.
    svc._on_state(state(with_cover))
    assert len(kinds(svc, "track")) == 1
    # Another song's picture, while the old song is still settled, is not taken.
    other = replace(session(title="Other"), cover=b"\xff\xd8x", cover_type="image/jpeg")
    svc._on_state(state(other, leaving=True))
    assert svc.cover() == (b"\x89PNGpicture", "image/png")


def test_details_are_looked_up_once_and_only_when_online(svc_ytm):
    svc = svc_ytm
    ytm = svc.ytmusic
    with pytest.raises(LookupError):
        svc.details()
    play(svc, session())
    assert svc.details() == {"key": svc._song_key}
    assert ytm.detail_queries == []
    svc.store.update_settings(online=True)
    found = svc.details()
    assert found["year"] == "2020" and found["videoId"] == "vid"
    assert svc.details() == found
    assert ytm.detail_queries == ["Song"]


def test_details_skip_what_is_not_a_song(svc_ytm):
    svc = svc_ytm
    svc.store.update_settings(online=True)
    play(svc, session(title="A podcast episode", duration=3000))
    assert kinds(svc, "snapshot")[-1]["lyrics"]["status"] == "not_song"
    assert svc.details() == {"key": svc._song_key}
    assert svc.ytmusic.detail_queries == []


@respx.mock
def test_wrong_rejects_every_copy_and_another_text_can_be_picked(svc):
    svc.store.update_settings(online=True)
    third = OTHER_LRC.replace("green", "seven red") + "[00:09.00]over the canal\n"
    lrclib_has(
        record(1, lrc=LRC + "[00:10.00]this song is short\n"),
        record(2, lrc=LRC + "[00:10.00]this song is short\n", duration=200),
        record(3, artist="Somebody Else", lrc=third),
    )
    play(svc, session())
    msg = kinds(svc, "lyrics")[-1]
    assert msg["status"] == "synced" and msg["note"] == ""
    offered = {c["ref"]: c for c in msg["choices"]}
    assert set(offered) == {"lrclib:1", "lrclib:2", "lrclib:3"}
    assert offered["lrclib:3"]["note"] == "unsure" and offered["lrclib:2"]["shown"]
    # Both copies have the same words, so both go; the other is only offered.
    assert svc.wrong()["lyrics"]["status"] == "none"
    snap = svc.choose("lrclib:3")
    assert snap["lyrics"]["status"] == "synced" and snap["lyrics"]["note"] == ""
    assert snap["lyrics"]["lines"][-1]["text"] == "over the canal"
    # The pick stands whenever the song plays again.
    play(svc, session(title="Other"))
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["lines"][-1]["text"] == "over the canal"
    with pytest.raises(LookupError):
        svc.choose("lrclib:99")


@respx.mock
def test_wrong_moves_on_to_the_same_words_at_other_times(svc):
    svc.store.update_settings(online=True)
    words = "this song is about a green apple\n[00:09.00]under a paper moon\n"
    lrclib_has(
        record(1, duration=200, lrc="[00:03.00]" + words),
        record(2, duration=201, lrc="[00:03.10]" + words),
        record(3, duration=202, lrc="[00:05.00]" + words),
    )
    play(svc, session())
    assert kinds(svc, "lyrics")[-1]["lines"][0]["startMs"] == 3000
    # The second copy would look just the same, so it is passed over.
    assert svc.wrong()["lyrics"]["lines"][0]["startMs"] == 5000
    assert svc.wrong()["lyrics"]["status"] == "none"


@respx.mock
def test_look_again_replaces_what_was_saved_but_not_with_nothing(svc):
    with pytest.raises(LookupError):
        svc.look_again()
    svc.store.update_settings(online=True)
    lrclib_has(record(lrc=OTHER_LRC))
    play(svc, session())
    svc.nudge_offset(500)
    assert svc.look_again()["lyrics"]["status"] == "loading"
    assert svc._lookup_done.wait(3)
    assert kinds(svc, "lyrics")[-1]["lines"][0]["text"] == "green apples"
    respx.route(host="lrclib.net").mock(side_effect=httpx.ConnectError("down"))
    svc.look_again()
    assert svc._lookup_done.wait(3)
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"  # what it had, kept
    respx.reset()
    svc.lrclib._paused_until = 0
    lrclib_has(record(8))
    svc.look_again()
    assert svc._lookup_done.wait(3)
    msg = kinds(svc, "lyrics")[-1]
    assert msg["lines"][0]["text"] == "one" and msg["songOffsetMs"] == 500
    svc.update_settings(online=False)
    with pytest.raises(LookupError):
        svc.look_again()
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"


@respx.mock
def test_a_video_that_does_not_look_like_a_song_is_looked_up_when_asked(svc):
    svc._site_of = lambda title: "youtube"
    svc.store.update_settings(online=True)
    search = lrclib_has(record(title="Quiet Evening", artist="Lantern"))
    video = session(title="Quiet Evening", artist="Lantern", app="chrome.exe")
    play(svc, video)
    assert kinds(svc, "snapshot")[-1]["lyrics"]["status"] == "not_song"
    assert not search.called
    svc.look_again()
    assert svc._lookup_done.wait(3)
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"
    # Remembered: the same video shows its lyrics from now on.
    play(svc, session(title="Something else to watch", app="chrome.exe"))
    play(svc, video)
    assert kinds(svc, "lyrics")[-1]["status"] == "synced"
    play(svc, session(title="Quiet Evening", duration=3000, app="chrome.exe"))
    with pytest.raises(LookupError):
        svc.look_again()


@respx.mock
def test_words_of_a_song_by_name(svc_ytm):
    svc = svc_ytm
    assert svc.lookup("Song") == {"status": "lookup_off"}
    svc.store.update_settings(online=True)
    lrclib_has(
        record(1, "Paper Moon", "The Lanterns", lrc=OTHER_LRC),
        record(2, "Night Train", "The Lanterns", lrc=OTHER_LRC),
        record(3, "Night Train", "The Candles", lrc=LRC),
        record(4, "Stand By Trees", "The Candles", lrc=OTHER_LRC),
    )
    assert svc.lookup("Stand by Trees")["artist"] == "The Candles"
    svc.ytmusic.lrc = ""
    found = svc.lookup("paper moon", "the lanterns")
    assert found["status"] == "found" and found["artist"] == "The Lanterns"
    assert found["text"] == "green apples\nunder a paper moon"
    assert svc.lookup("Paper Moon by The Lanterns") == found
    svc.ytmusic.search_songs = lambda words: []
    asked = svc.lookup("Night Train")
    assert asked["status"] == "ambiguous"
    assert set(asked["performers"]) == {"The Lanterns", "The Candles"}
    assert svc.lookup("Nothing Like It") == {"status": "none"}
    # Asking about a song saves nothing.
    assert svc.store.counts()["songs"] == 0
