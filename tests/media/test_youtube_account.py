"""The user's own YouTube playlists, against a stand-in for Google."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from openjarvis.media import youtube_account as ya
from openjarvis.media import youtube_music


def _error(status, reason):
    return httpx.Response(status, json={"error": {"errors": [{"reason": reason}]}})


class _Google:
    """Answers the few calls the account makes; `lists` is what YouTube has."""

    def __init__(self):
        self.lists = {
            "PL1": ["aaaaaaaaaa0", "aaaaaaaaaa1", "gone0000000", "aaaaaaaaaa3"],
            "PL2": ["bbbbbbbbbb0"],
            "LL": ["aaaaaaaaaa1"],
        }
        self.token = "good"
        self.refused = None
        self.grant = "ok"
        self.scope = ya.SCOPE
        self.sent = []

    def _item(self, wanted, at):
        video = self.lists[wanted][at]
        return {
            "id": f"{wanted}:{video}",
            "snippet": {
                "title": f"Song {video}",
                "videoOwnerChannelTitle": "Anri - Topic",
                "position": at,
                "thumbnails": {"medium": {"url": f"https://i.ytimg.com/{video}"}},
            },
            "contentDetails": {"videoId": video},
        }

    def __call__(self, method, url, params=None, json=None, headers=None, timeout=0):
        what = url.removeprefix(ya.API)
        self.sent.append((method, what))
        if headers["Authorization"] != f"Bearer {self.token}":
            return _error(401, "authError")
        if self.refused:
            return _error(403, self.refused)
        request = httpx.Request(method, url)
        answer = getattr(self, f"{method.lower()}_{what}")(params, json)
        return httpx.Response(200, json=answer, request=request)

    def get_channels(self, params, _):
        details = {"relatedPlaylists": {"likes": "LL"}}
        return {"items": [{"snippet": {"title": "Mei"}, "contentDetails": details}]}

    def get_playlists(self, params, _):
        return {
            "items": [
                {
                    "id": wanted,
                    "snippet": {"title": f"List {wanted}"},
                    "contentDetails": {"itemCount": len(self.lists[wanted])},
                }
                for wanted in ("PL1", "PL2")
            ]
        }

    def get_playlistItems(self, params, _):  # noqa: N802
        wanted, start = params["playlistId"], int(params.get("pageToken") or 0)
        end = start + 2
        more = {"nextPageToken": str(end)} if end < len(self.lists[wanted]) else {}
        every = range(len(self.lists[wanted]))[start:end]
        return {"items": [self._item(wanted, at) for at in every], **more}

    def get_videos(self, params, _):
        return {
            "items": [
                {"id": v, "contentDetails": {"duration": "PT3M20S"}}
                for v in params["id"].split(",")
                if not v.startswith("gone")
            ]
        }

    def post_playlistItems(self, params, body):  # noqa: N802
        snippet = body["snippet"]
        songs = self.lists[snippet["playlistId"]]
        at = snippet.get("position", len(songs))
        songs.insert(at, snippet["resourceId"]["videoId"])
        return self._item(snippet["playlistId"], at)

    def put_playlistItems(self, params, body):  # noqa: N802
        wanted, video = body["id"].split(":")
        self.lists[wanted].remove(video)
        self.lists[wanted].insert(body["snippet"]["position"], video)
        return {}

    def delete_playlistItems(self, params, _):  # noqa: N802
        wanted, video = params["id"].split(":")
        self.lists[wanted].remove(video)
        return {}

    def post(self, url, data=None, timeout=0):
        """The token endpoint."""
        self.sent.append(("token", data["grant_type"]))
        request = httpx.Request("POST", url)
        if self.grant != "ok":
            return httpx.Response(400, json={"error": self.grant}, request=request)
        self.exchanged = data
        self.token = "newer"
        answer = {"access_token": "newer", "refresh_token": "r2", "scope": self.scope}
        return httpx.Response(200, json=answer, request=request)


@pytest.fixture
def google(monkeypatch):
    google = _Google()
    monkeypatch.setattr(ya.httpx, "request", google)
    monkeypatch.setattr(ya.httpx, "post", google.post)
    monkeypatch.setattr(ya.oauth, "get_client_credentials", lambda p: ("12-ab", "s"))
    return google


@pytest.fixture
def account(google, tmp_path):
    account = ya.Account(tmp_path / "youtube.json")
    saved = {"access_token": "good", "refresh_token": "r"}
    saved |= {"client_id": "12-ab", "client_secret": "s"}
    account.path.write_text(json.dumps(saved), encoding="utf-8")
    return account


LINK = youtube_music.playlist_link("PL1")


def _ids(found):
    return [t["page"][-1] for t in found["tracks"]]


def test_lists_the_playlists_and_the_liked_videos(account):
    names = [(p["name"], p["count"], p["editable"]) for p in account.playlists()]
    assert names == [
        ("Liked on YouTube", None, False),
        ("List PL1", 4, True),
        ("List PL2", 1, True),
    ]
    assert account.status()["name"] == "Mei"


def test_a_playlist_leaves_out_what_no_longer_plays(account):
    found = account.playlist(LINK)
    assert [(t["position"], t["page"][-1]) for t in found["tracks"]] == [
        (0, "0"),
        (1, "1"),
        (3, "3"),
    ]
    first = found["tracks"][0]
    assert (first["artist"], first["duration"]) == ("Anri", 200)
    assert account.playlist(youtube_music.playlist_link("PLother")) is None


def test_changes_match_what_youtube_has(account, google):
    first, _, last = account.playlist(LINK)["tracks"]
    assert _ids(account.move(LINK, last["item"], 0)) == ["3", "0", "1"]
    assert _ids(account.move(LINK, last["item"], 2)) == ["0", "1", "3"]
    assert _ids(account.remove(LINK, first["item"])) == ["1", "3"]
    assert _ids(account.add(LINK, first["page"], first["position"])) == ["0", "1", "3"]
    added = account.add(LINK, "https://www.youtube.com/watch?v=cccccccccc9")
    assert _ids(added) == ["0", "1", "3", "9"]
    kept = [(t["position"], t["page"][-11:]) for t in added["tracks"]]
    assert all(google.lists["PL1"][at] == video for at, video in kept)
    assert added["count"] == len(google.lists["PL1"])


def test_only_own_playlists_can_be_changed(account):
    for link in (youtube_music.playlist_link(i) for i in ("LL", "PLother")):
        with pytest.raises(ya.AccountProblem, match="your own"):
            account.add(link, "https://youtu.be/cccccccccc9")
    with pytest.raises(ya.AccountProblem, match="not the link"):
        account.add(LINK, "https://example.com/watch?v=cccccccccc9")


def test_finds_songs_across_the_playlists_once(account):
    found = account.find("ANRI aaaaaaaaaa1")
    assert [(t["title"], t["playlist"]) for t in found] == [
        ("Song aaaaaaaaaa1", "Liked on YouTube")
    ]


def test_a_new_access_token_is_fetched_when_the_old_one_runs_out(account, google):
    google.token = "changed"
    assert len(account.playlists()) == 3
    assert google.sent.count(("token", "refresh_token")) == 1


def test_a_sign_in_that_ran_out_is_forgotten_and_said(account, google):
    google.token, google.grant = "changed", "invalid_grant"
    with pytest.raises(ya.SignInNeeded, match="run out"):
        account.playlists()
    status = account.status()
    assert (status["signedIn"], "run out" in status["problem"]) == (False, True)


@pytest.mark.parametrize(
    ("reason", "words"),
    [
        ("accessNotConfigured", "YouTube Data API v3"),
        ("quotaExceeded", "tomorrow"),
        ("insufficientPermissions", "Sign in with Google again"),
        ("somethingNew", "does not allow"),
    ],
)
def test_refusals_are_in_plain_words(account, google, reason, words):
    google.refused = reason
    with pytest.raises(ya.AccountProblem, match=words):
        account.playlists()


def _visit(url, **changed):
    asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    back = {"state": asked["state"], "code": "c"} | changed
    with httpx.Client() as browser:
        return asked, browser.get(asked["redirect_uri"], params=back)


def test_signing_in(google, tmp_path):
    account = ya.Account(tmp_path / "youtube.json")
    url = account.sign_in()
    assert account.status()["waiting"]
    asked, wrong = _visit(url, state="someone else's")
    assert (wrong.status_code, account.signed_in()) == (404, False)
    _, page = _visit(url)
    assert "Signed in" in page.text
    status = account.status()
    assert (status["signedIn"], status["name"], status["problem"]) == (True, "Mei", "")
    assert asked["scope"] == ya.SCOPE
    assert google.exchanged["redirect_uri"] == asked["redirect_uri"]
    assert account._attempt.over.wait(2)
    account.sign_out()
    assert (account.path.exists(), account.status()["signedIn"]) == (False, False)


@pytest.mark.parametrize(
    ("changed", "scope", "words"),
    [
        ({"code": "", "error": "access_denied"}, ya.SCOPE, "cancelled"),
        ({}, "openid", "tick the box"),
    ],
)
def test_a_sign_in_that_fails_says_why(google, tmp_path, changed, scope, words):
    google.scope = scope
    account = ya.Account(tmp_path / "youtube.json")
    _visit(account.sign_in(), **changed)
    assert words in account.status()["problem"]
    assert not account.signed_in()


def test_signed_in_before_the_project_may_use_youtube(google, tmp_path):
    google.refused = "accessNotConfigured"
    account = ya.Account(tmp_path / "youtube.json")
    _, page = _visit(account.sign_in())
    assert "Signed in" in page.text
    assert (account.signed_in(), account.status()["problem"]) == (True, "")


def test_opening_a_playlist_looks_in_the_account_first(account, monkeypatch):
    class _Catalogue:
        def playlist(self, link):
            if "private" in link:
                raise RuntimeError("YouTube Music: no")
            return {"name": "Public"}

    monkeypatch.setattr(ya, "get_account", lambda: account)
    monkeypatch.setattr(youtube_music, "get_catalogue", _Catalogue)
    assert ya.open_playlist(LINK)["name"] == "List PL1"
    other = youtube_music.playlist_link("PLother")
    assert ya.open_playlist(other)["name"] == "Public"
    account.sign_out()
    assert ya.open_playlist(LINK)["name"] == "Public"


def test_opening_says_what_was_wrong_with_the_account(account, google, monkeypatch):
    class _Catalogue:
        def playlist(self, link):
            raise RuntimeError("YouTube Music: no")

    monkeypatch.setattr(ya, "get_account", lambda: account)
    monkeypatch.setattr(youtube_music, "get_catalogue", _Catalogue)
    google.refused = "quotaExceeded"
    with pytest.raises(ya.AccountProblem, match="tomorrow"):
        ya.open_playlist(LINK)


def test_lengths():
    assert [ya._seconds(t) for t in ("PT3M20S", "P1DT1H", "PT0S", "P0D", "x")] == [
        200,
        90000,
        None,
        None,
        None,
    ]
