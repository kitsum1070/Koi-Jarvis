"""The YouTube Music catalogue, with ``ytmusicapi`` faked."""

from __future__ import annotations

import pytest

from openjarvis.media import youtube_music as ym

SONG = {
    "videoId": "abc",
    "title": "富士山下",
    "artists": [{"name": "Eason Chan"}, {"name": "Someone"}],
    "duration_seconds": 260,
    "isAvailable": True,
    "thumbnails": [
        {"url": "https://i/60", "width": 60},
        {"url": "https://i/120", "width": 120},
    ],
}
GONE = {**SONG, "videoId": None}
GREY = {**SONG, "isAvailable": False}


class _Api:
    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def search(self, words, **kwargs):
        self.asked.append((words, kwargs["filter"]))
        return self.answer

    def get_playlist(self, wanted, **kwargs):
        self.asked.append(wanted)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        ("https://music.youtube.com/playlist?list=PL_a-1", "PL_a-1"),
        ("https://www.youtube.com/playlist?list=PL1&si=x", "PL1"),
        ("https://music.youtube.com/watch?v=a&list=PL1", ""),
        ("https://evil.example/playlist?list=PL1", ""),
        ("https://music.youtube.com/playlist?list=../x", ""),
        ("rainy jazz", ""),
        ("https://[bad", ""),
    ],
)
def test_playlist_id(link, expected):
    assert ym.playlist_id(link) == expected


def test_songs_leave_out_what_cannot_be_played():
    found = ym.Catalogue(_Api([SONG, GONE, GREY])).songs("eason")
    assert found == [
        {
            "title": "富士山下",
            "artist": "Eason Chan, Someone",
            "duration": 260,
            "page": "https://music.youtube.com/watch?v=abc",
            "cover": "https://i/120",
        }
    ]


def test_playlists_and_their_songs():
    api = _Api([{"browseId": "VLPL1", "title": "City pop"}, {"title": "no id"}])
    link = "https://music.youtube.com/playlist?list=PL1"
    assert ym.Catalogue(api).playlists("pop") == [
        {"name": "City pop", "by": "", "link": link, "cover": ""}
    ]
    api = _Api({"title": "City pop", "tracks": [SONG, GONE]})
    found = ym.Catalogue(api).playlist("https://www.youtube.com/playlist?list=PL1")
    assert (found["name"], found["link"], len(found["tracks"])) == ("City pop", link, 1)
    assert api.asked == ["PL1"]


def test_problems_can_be_put_in_plain_words():
    from openjarvis.media.music_player import plain_problem

    link = "https://music.youtube.com/playlist?list=PL1"
    with pytest.raises(RuntimeError) as offline:
        ym.Catalogue(_Api(ConnectionError("x"))).playlist(link)
    assert "internet" in plain_problem(offline.value)
    with pytest.raises(RuntimeError):
        ym.Catalogue(_Api(KeyError("contents"))).playlist(link)
    with pytest.raises(ValueError):
        ym.Catalogue(_Api({})).playlist("jazz")
