"""Playing a playlist through, shuffle, moving about and previews."""

from __future__ import annotations

import subprocess
import threading

import pytest

from openjarvis.media import music_player, youtube_music
from openjarvis.platform import processes as proc_util

LINK = "https://music.youtube.com/playlist?list=PL1"


def _page(n):
    return f"https://music.youtube.com/watch?v=s{n}"


class _Child:
    pids = iter(range(5000, 9000))

    def __init__(self, args, **kwargs):
        self.pid = next(self.pids)
        self.args = args
        self.over = threading.Event()

    def poll(self):
        return 0 if self.over.is_set() else None

    def wait(self, timeout=None):
        if not self.over.wait(timeout):
            raise subprocess.TimeoutExpired(self.args, timeout)
        return 0


@pytest.fixture
def children(monkeypatch):
    made = []

    def popen(args, **kwargs):
        made.append(_Child(args))
        return made[-1]

    def running(record, name_hint=""):
        return any(c.pid == record.get("pid") and c.poll() is None for c in made)

    monkeypatch.setattr(music_player.subprocess, "Popen", popen)
    monkeypatch.setattr(music_player, "resolve_exe", lambda name: name)
    monkeypatch.setattr(music_player, "stream_answers", lambda url: True)
    monkeypatch.setattr(proc_util, "bind_to_this_process", lambda pid: True)
    monkeypatch.setattr(proc_util, "process_create_time", lambda pid: 1.0)
    monkeypatch.setattr(proc_util, "matches_record", running)
    monkeypatch.setattr(proc_util, "stop_popen", lambda c, timeout=3.0: c.over.set())
    yield made
    for child in made:
        child.over.set()


@pytest.fixture
def player(tmp_path, monkeypatch, children):
    tracks = [
        {"title": f"S{n}", "artist": "A", "duration": 200, "page": _page(n)}
        | {"cover": f"https://i/{n}"}
        for n in range(5)
    ]

    class _Catalogue:
        def playlist(self, link):
            return {"name": "Mine", "link": LINK, "cover": "", "tracks": tracks}

    monkeypatch.setattr(youtube_music, "get_catalogue", _Catalogue)
    player = music_player.MusicPlayer(state_dir=tmp_path)
    player.gone = set()
    player.looked_up = []

    def find(query, index=1):
        player.looked_up.append(query)
        if query in player.gone:
            raise RuntimeError("ERROR: Video unavailable")
        return query[-2:], f"https://stream/{query[-2:]}", {"duration": 200.0}

    monkeypatch.setattr(player, "_find_stream", find)
    yield player
    player.shutdown()


def _wait(check):
    for _ in range(200):
        if check():
            return True
        threading.Event().wait(0.01)
    return False


def _title(player):
    track = player.now_playing()
    return track and track["title"]


def test_a_playlist_goes_on_by_itself_and_stops_at_its_end(player, children):
    player.play_list(LINK, start=3, shuffle=False)
    assert (_title(player), player.now_playing()["cover"]) == ("s3", "https://i/3")
    children[-1].over.set()
    assert _wait(lambda: _title(player) == "s4")
    children[-1].over.set()
    assert _wait(lambda: player.status()["state"] == "stopped")
    assert len(children) == 2


def test_a_playlist_link_plays_through_from_anywhere(player):
    player.play(LINK)
    assert player.status()["queue"]["name"] == "Mine"
    player.skip()
    assert _title(player) == "s1"
    player.previous()
    assert _title(player) == "s0"


def test_stopping_or_playing_something_else_ends_the_playlist(player, children):
    player.play_list(LINK, start=0, shuffle=False)
    player.stop()
    assert not _wait(lambda: len(children) > 1) and _title(player) is None
    player.play_list(LINK, start=0, shuffle=False)
    player.play("jazz")
    assert player.status()["queue"] is None
    children[-1].over.set()
    assert not _wait(lambda: _title(player) is not None)


def test_songs_that_are_gone_are_passed_over(player):
    player.gone = {_page(1), _page(2)}
    player.play_list(LINK, start=0, shuffle=False)
    player.skip()
    assert _title(player) == "s3"
    player.gone = {_page(n) for n in range(5)}
    with pytest.raises(RuntimeError):
        player.play_list(LINK, start=0, shuffle=False)


def test_shuffle_plays_every_song_once_and_can_be_undone(player):
    player.play_list(LINK, start=2, shuffle=True)
    heard = [_title(player)]
    assert heard == ["s2"]
    for _ in range(4):
        player.skip()
        heard.append(_title(player))
    assert sorted(heard) == ["s0", "s1", "s2", "s3", "s4"]
    with pytest.raises(music_player.PlaylistOver) as over:
        player.skip()
    assert "end of the playlist" in music_player.plain_problem(over.value)

    player.play_list(LINK, start=1)
    assert player.queue()["shuffle"] is True
    player.set_shuffle(False)
    player.skip()
    assert _title(player) == "s2"


def test_a_playlist_is_still_there_after_a_restart(player, tmp_path, monkeypatch):
    player.play_list(LINK, start=0, shuffle=False)
    player.pause()
    again = music_player.MusicPlayer(state_dir=tmp_path)
    monkeypatch.setattr(again, "_find_stream", player._find_stream)
    again.resume()
    again.skip()
    assert _title(again) == "s1"
    again.shutdown()


def test_the_next_song_is_looked_up_ahead(player, children, monkeypatch):
    monkeypatch.setattr(music_player, "_AHEAD", 199.9)
    player.play_list(LINK, start=0, shuffle=False)
    assert _wait(lambda: player._ready is not None)
    looked_up = len(player.looked_up)
    children[-1].over.set()
    assert _wait(lambda: _title(player) == "s1")
    assert player.looked_up[:looked_up] == [_page(0), _page(1)]
    assert player.looked_up.count(_page(1)) == 1


def test_seek_moves_the_song_playing_or_paused(player, children):
    player.play_list(LINK, start=0, shuffle=False)
    player.seek(90)
    args = children[-1].args
    assert ":seek_point=90," in args[-1]
    assert 89 < player.status()["position"] < 92
    player.pause()
    player.seek(500)
    assert player.status()["position"] == 199
    player.resume()
    args = children[-1].args
    assert ":seek_point=199," in args[-1]


def test_a_preview_pauses_the_music_and_gives_it_back(player, children):
    player.play_list(LINK, start=0, shuffle=False)
    player.preview(_page(3))
    assert player.status()["state"] == "paused"
    assert player.status()["sample"] == _page(3)
    args = children[-1].args
    assert args[args.index("-t") + 1] == str(music_player.SAMPLE_SECONDS)

    player.preview(_page(4))
    assert player.status()["state"] == "paused"
    children[-1].over.set()
    assert _wait(lambda: _title(player) == "s0")
    assert player.status()["sample"] == ""

    player.preview(_page(3))
    player.stop_preview()
    assert _title(player) == "s0"


def test_a_preview_that_fails_gives_the_music_back(player):
    player.gone = {_page(3)}
    player.play_list(LINK, start=0, shuffle=False)
    with pytest.raises(RuntimeError):
        player.preview(_page(3))
    assert (_title(player), player.status()["sample"]) == ("s0", "")


def test_starting_or_stopping_music_ends_a_preview(player, children):
    player.play(LINK)
    player.preview(_page(3))
    assert 0 < player.status()["sample_left"] <= music_player.SAMPLE_SECONDS
    player.resume()
    assert (children[1].poll(), player.status()["sample"]) == (0, "")
    assert player.status()["state"] == "playing"
    player.preview(_page(4))
    assert player.stop() is True
    assert all(child.poll() == 0 for child in children)
    assert (player.status()["sample_left"], player.status()["state"]) == (
        None,
        "stopped",
    )


def test_the_list_keeps_covers_that_are_links():
    items = [
        {"name": "A", "query": "a", "cover": "https://c/1"},
        {"name": "B", "query": "b", "cover": "file:///c"},
    ]
    assert music_player.clean_saved(items) == [
        items[0],
        {"name": "B", "query": "b"},
    ]
