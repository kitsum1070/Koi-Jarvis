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

    def now_playing(self):
        return {"title": "Lofi"}

    def preferences(self):
        return {"volume": self.volume, "default_query": self.query}

    def stop(self):
        self.stopped += 1
        return True

    def set_volume(self, volume):
        self.volume = volume
        return volume, None

    def save_preferences(self, *, volume=None, default_query=None):
        if default_query is not None:
            self.query = default_query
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
        "playing": True,
        "title": "Lofi",
        "volume": 50,
        "defaultQuery": music_player.DEFAULT_QUERY,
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
    assert data == {"volume": 20, "defaultQuery": "rain"}
    bad = client.post("/v1/buddy/music/settings", json={"volume": 300})
    assert bad.status_code == 422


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
