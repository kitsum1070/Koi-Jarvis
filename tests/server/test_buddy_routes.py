"""Tests for the desktop buddy routes. No player or Supabase call is real."""

from __future__ import annotations

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.core.events import EventBus, EventType  # noqa: E402
from openjarvis.media import music_player  # noqa: E402
from openjarvis.server import buddy_routes  # noqa: E402
from openjarvis.tools import music  # noqa: E402


class _FakePlayer:
    def __init__(self):
        self.stopped = 0
        self.volume = 50
        self.query = music_player.DEFAULT_QUERY
        self.saved = [{"name": "Rain", "query": "rain"}]
        self.played = []
        self.problem = None

    def status(self):
        track = {"title": "Lofi", "query": "lofi", "page": "https://y/1"}
        queue = {"name": "Mine", "link": "https://y/list", "at": 1, "order": [2, 0, 1]}
        queue["tracks"] = [{"artist": "Anri"}, {"artist": "B"}, {"artist": "C"}]
        return {
            "state": "playing",
            "track": track,
            "finding": "",
            "position": 12.5,
            "queue": queue,
            "sample": "",
            "sample_left": None,
        }

    def play_list(self, link, *, start=None, shuffle=None):
        self.played.append((link, start, shuffle))

    def previous(self):
        self.played.append("previous")

    def set_shuffle(self, shuffle):
        self.played.append(("shuffle", shuffle))

    def seek(self, seconds):
        self.played.append(("seek", seconds))

    def preview(self, page):
        self.played.append(("preview", page))

    def stop_preview(self):
        self.played.append("preview over")

    def play(self, query, *, index=1, page=""):
        self.played.append((query, index, page))
        if self.problem:
            raise self.problem

    def preferences(self):
        return {
            "volume": self.volume,
            "default_query": self.query,
            "saved": self.saved,
            "shuffle": True,
        }

    def stop(self):
        self.stopped += 1
        return True

    def set_volume(self, volume, *, moving=False):
        self.volume = volume
        self.moving = moving
        return volume, None

    def save_preferences(self, *, volume=None, default_query=None, saved=None):
        if default_query is not None:
            self.query = default_query
        if saved is not None:
            self.saved = saved
        return self.preferences()


@pytest.fixture
def player(monkeypatch):
    fake = _FakePlayer()
    monkeypatch.setattr(music_player, "get_player", lambda: fake)
    return fake


@pytest.fixture
def client():
    app = FastAPI()
    app.state.bus = EventBus()
    app.include_router(buddy_routes.router)
    return TestClient(app)


def test_music_status_and_stop(client, player):
    assert client.get("/v1/buddy/music").json() == {
        "state": "playing",
        "title": "Lofi",
        "query": "lofi",
        "page": "https://y/1",
        "canSkip": True,
        "finding": "",
        "artist": "Anri",
        "cover": "",
        "duration": None,
        "position": 12.5,
        "live": False,
        "shuffle": True,
        "playlist": {"name": "Mine", "link": "https://y/list", "number": 2, "count": 3},
        "preview": "",
        "previewLeft": None,
        "volume": 50,
        "defaultQuery": music_player.DEFAULT_QUERY,
        "saved": [{"name": "Rain", "query": "rain"}],
    }
    assert client.post("/v1/buddy/music/stop", json={}).json() == {"stopped": True}
    assert player.stopped == 1


def test_write_routes_require_json(client, player):
    response = client.post(
        "/v1/buddy/music/stop", content="{}", headers={"content-type": "text/plain"}
    )
    assert response.status_code == 415
    assert player.stopped == 0


def test_music_settings(client, player):
    body = {"volume": 20, "default_query": "rain"}
    data = client.post("/v1/buddy/music/settings", json=body).json()
    assert data == {"volume": 20, "defaultQuery": "rain", "saved": player.saved}
    assert player.moving is False
    body = {"volume": 25, "moving": True}
    client.post("/v1/buddy/music/settings", json=body)
    assert (player.volume, player.moving) == (25, True)
    saved = [{"name": "陳奕迅", "query": "https://y/2"}]
    data = client.post("/v1/buddy/music/settings", json={"saved": saved}).json()
    assert data["saved"] == saved
    bad = client.post("/v1/buddy/music/settings", json={"volume": 300})
    assert bad.status_code == 422


def test_music_play_picks_a_match_and_says_what_went_wrong(client, player):
    body = {"query": "jazz", "index": 3, "page": "https://y/3"}
    answer = client.post("/v1/buddy/music/play", json=body)
    assert answer.json()["state"] == "playing"
    assert player.played == [("jazz", 3, "https://y/3")]

    player.problem = music_player.Superseded("newer")
    assert client.post("/v1/buddy/music/play", json=body).status_code == 200
    player.problem = RuntimeError("Unable to download API page: getaddrinfo failed")
    answer = client.post("/v1/buddy/music/play", json=body)
    assert answer.status_code == 400
    assert "internet connection" in answer.json()["detail"]
    bad = client.post("/v1/buddy/music/play", json={"page": "file:///C:/x"})
    assert bad.status_code == 422


def test_music_playlists_and_moving_about(client, player):
    def post(path, body):
        return client.post(f"/v1/buddy/music/{path}", json=body).status_code

    link = "https://y/list"
    assert post("playlist/play", {"link": link, "start": 2, "shuffle": False}) == 200
    assert post("playlist/play", {"link": link}) == 200
    assert post("previous", {}) == 200
    assert post("shuffle", {"shuffle": True}) == 200
    assert post("seek", {"seconds": 30}) == 200
    assert post("preview", {"page": "https://y/3"}) == 200
    assert post("preview", {}) == 200
    assert player.played == [
        (link, 2, False),
        (link, None, None),
        "previous",
        ("shuffle", True),
        ("seek", 30),
        ("preview", "https://y/3"),
        "preview over",
    ]
    assert post("seek", {"seconds": -1}) == 422
    assert post("preview", {"page": "file:///C:/x"}) == 422


def test_music_find_looks_in_youtube_music(client, player, monkeypatch):
    from openjarvis.media import youtube_music

    class _Catalogue:
        def songs(self, words):
            return [words]

        def playlists(self, words):
            return [words, words]

        def playlist(self, link):
            raise ValueError("That is not a link to a YouTube Music playlist.")

    monkeypatch.setattr(youtube_music, "get_catalogue", _Catalogue)
    found = client.post("/v1/buddy/music/find", json={"query": "a"})
    assert found.json() == {"results": ["a"]}
    body = {"query": "a", "kind": "playlists"}
    assert client.post("/v1/buddy/music/find", json=body).json()["results"] == ["a"] * 2
    body = {"query": "a", "kind": "playlist"}
    assert client.post("/v1/buddy/music/find", json=body).status_code == 422
    answer = client.post("/v1/buddy/music/playlist", json={"link": "jazz"})
    assert (answer.status_code, "not a link" in answer.json()["detail"]) == (400, True)


def test_run_tool_only_allows_buddy_tools(client):
    response = client.post("/v1/buddy/tools/shell_exec", json={"arguments": {}})
    assert response.status_code == 404


def test_run_tool_publishes_events(client, player):
    import openjarvis.tools.music  # noqa: F401
    from openjarvis.core.registry import ToolRegistry

    if not ToolRegistry.contains("stop_music"):
        ToolRegistry.register_value("stop_music", music.StopMusicTool)
    seen = []
    client.app.state.bus.subscribe(EventType.TOOL_CALL_START, seen.append)
    response = client.post("/v1/buddy/tools/stop_music", json={"arguments": {}})
    assert response.json() == {
        "tool": "stop_music",
        "success": True,
        "content": "Music stopped.",
    }
    assert seen and seen[0].data["tool"] == "stop_music"


def test_startpage_errors_are_safe(client, monkeypatch):
    from openjarvis.tools import startpage

    monkeypatch.setattr(startpage, "load_project_settings", lambda: ("", ""))
    monkeypatch.setattr(buddy_routes, "_startpage_client", None)
    status = client.get("/v1/buddy/startpage/status").json()
    assert status == {"configured": False, "signedIn": False, "email": None}
    response = client.post("/v1/buddy/startpage/send-code", json={"email": "a@b.co"})
    assert response.status_code == 400
    assert "login-startpage" in response.json()["detail"]


class _WarmEngine:
    def __init__(self, fail=False):
        self.prepared = []
        self.fail = fail

    def prepare(self, model):
        if self.fail:
            raise RuntimeError("Ollama returned 404")
        self.prepared.append(model)


def test_warm_loads_the_served_model(client):
    engine = _WarmEngine()
    client.app.state.engine = engine
    client.app.state.model = "qwen3.5:9b"
    assert client.post("/v1/buddy/warm", json={}).json() == {
        "model": "qwen3.5:9b",
        "ready": True,
    }
    assert client.post("/v1/buddy/warm", json={"model": "qwen3:8b"}).json() == {
        "model": "qwen3:8b",
        "ready": True,
    }
    assert engine.prepared == ["qwen3.5:9b", "qwen3:8b"]


def test_warm_reads_the_agents_opening_prompt(client):
    from types import SimpleNamespace

    read = []
    client.app.state.engine = SimpleNamespace(
        prepare_prompt=lambda model, messages, tools: read.append(
            (model, messages, tools)
        )
    )
    client.app.state.agent = SimpleNamespace(opening_prompt=lambda: (["hi"], ["tool"]))
    client.app.state.model = "qwen3.5:9b"
    assert client.post("/v1/buddy/warm", json={}).json()["ready"] is True
    assert read == [("qwen3.5:9b", ["hi"], ["tool"])]


def test_warm_only_loads_when_requests_start_differently(client):
    from types import SimpleNamespace

    engine = _WarmEngine()
    client.app.state.engine = engine
    client.app.state.agent = SimpleNamespace(opening_prompt=lambda: None)
    client.app.state.model = "qwen3.5:9b"
    assert client.post("/v1/buddy/warm", json={}).json()["ready"] is True
    assert engine.prepared == ["qwen3.5:9b"]


def test_warm_is_best_effort(client):
    client.app.state.engine = _WarmEngine(fail=True)
    client.app.state.model = "missing"
    assert client.post("/v1/buddy/warm", json={}).json() == {
        "model": "missing",
        "ready": False,
    }


def test_warm_requires_json(client):
    engine = _WarmEngine()
    client.app.state.engine = engine
    client.app.state.model = "qwen3.5:9b"
    response = client.post(
        "/v1/buddy/warm", content="{}", headers={"content-type": "text/plain"}
    )
    assert response.status_code in (415, 422)
    assert engine.prepared == []


def test_music_account_routes(client, player, monkeypatch):
    from openjarvis.media import youtube_account

    asked = []

    class _Account:
        def __getattr__(self, name):
            def call(*args):
                asked.append((name, *args))
                if name == "remove":
                    raise youtube_account.AccountProblem("That song is gone.")
                return {"name": name}

            return call

    monkeypatch.setattr(youtube_account, "get_account", _Account)

    def post(path, body):
        return client.post(f"/v1/buddy/music/{path}", json=body)

    assert client.get("/v1/buddy/music/account").json() == {"name": "status"}
    assert post("account/sign-in", {}).json() == {"url": {"name": "sign_in"}}
    assert post("account/playlists", {}).status_code == 200
    assert post("account/find", {"query": "rain"}).status_code == 200
    song = {"link": "https://y/list", "page": "https://y/1"}
    assert post("playlist/add", song).status_code == 200
    assert post("playlist/move", {"link": "l", "item": "i", "to": 2}).status_code == 200
    gone = post("playlist/remove", {"link": "l", "item": "i"})
    assert (gone.status_code, gone.json()["detail"]) == (400, "That song is gone.")
    assert post("account/sign-out", {}).json() == {"name": "status"}
    assert asked == [
        ("status",),
        ("sign_in",),
        ("playlists",),
        ("find", "rain"),
        ("add", "https://y/list", "https://y/1", None),
        ("move", "l", "i", 2),
        ("remove", "l", "i"),
        ("sign_out",),
        ("status",),
    ]
    plain = client.post("/v1/buddy/music/account/sign-out", content="{}")
    assert plain.status_code == 415
