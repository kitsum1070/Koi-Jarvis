"""Lyrics routes: snapshot, stream, want signal, actions, settings and auth."""

from __future__ import annotations

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.lyrics import service as service_mod  # noqa: E402
from openjarvis.lyrics.providers import LocalFolder  # noqa: E402
from openjarvis.lyrics.service import LyricsService  # noqa: E402
from openjarvis.lyrics.store import LyricsStore  # noqa: E402
from openjarvis.media.now_playing import SessionChooser  # noqa: E402
from openjarvis.server import lyrics_routes  # noqa: E402


class FakeReader:
    instances: list["FakeReader"] = []

    def __init__(self, cb):
        self.cb = cb
        self.chooser = SessionChooser()
        self.running = False
        self.tracker = type("T", (), {"_started": True})()
        FakeReader.instances.append(self)

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setattr(service_mod, "_youtube_music", lambda: None)
    s = LyricsService(
        LyricsStore(tmp_path / "l.db"),
        local=LocalFolder(tmp_path / "lyrics"),
        lrclib=None,
        reader_factory=FakeReader,
        site_of=lambda t: "",
        idle_stop_s=0.0,
    )
    monkeypatch.setattr(service_mod, "_SERVICE", s)
    yield s
    s.shutdown()


def make_app(api_key: str = "") -> FastAPI:
    app = FastAPI()
    app.state.api_key = api_key
    app.include_router(lyrics_routes.router)
    return app


def test_snapshot_and_settings(svc):
    client = TestClient(make_app())
    snap = client.get("/v1/lyrics/now").json()
    assert snap["type"] == "snapshot" and snap["v"] == 1 and snap["track"] is None
    assert client.get("/v1/lyrics/settings").json()["online"] is False
    r = client.put(
        "/v1/lyrics/settings", json={"online": True, "global_offset_ms": 300}
    )
    assert r.json()["online"] is True and r.json()["global_offset_ms"] == 300
    assert (
        client.put("/v1/lyrics/settings", json={"global_offset_ms": 5000}).status_code
        == 422
    )


def test_write_routes_need_json(svc):
    client = TestClient(make_app())
    assert client.post(
        "/v1/lyrics/display",
        content=b"show=1",
        headers={"content-type": "application/x-www-form-urlencoded"},
    ).status_code in (415, 422)


def test_actions_without_a_song_are_conflicts(svc):
    client = TestClient(make_app())
    assert client.post("/v1/lyrics/offset", json={"delta_ms": 500}).status_code == 409
    assert client.post("/v1/lyrics/wrong", json={}).status_code == 409
    assert client.post("/v1/lyrics/hide-song", json={"hidden": True}).status_code == 409
    assert client.post("/v1/lyrics/choose", json={"ref": "x"}).status_code == 409
    assert client.post("/v1/lyrics/look-again", json={}).status_code == 409
    assert client.post("/v1/lyrics/choose", json={}).status_code == 422
    assert client.delete("/v1/lyrics/cache").json() == {"cleared": True}


def test_stream_hello_starts_the_reader_and_display_is_broadcast(svc):
    client = TestClient(make_app())
    with client.websocket_connect("/v1/lyrics/stream") as ws:
        ws.send_json({"type": "hello", "v": 1, "want": True, "client": "test"})
        first = ws.receive_json()
        assert first["type"] == "snapshot" and first["show"] is True
        assert FakeReader.instances[-1].running
        client.post("/v1/lyrics/display", json={"show": False})
        msg = ws.receive_json()
        while msg["type"] != "display":
            msg = ws.receive_json()
        assert msg["show"] is False
        ws.send_json({"type": "resync"})
        msg = ws.receive_json()
        while msg["type"] != "snapshot":
            msg = ws.receive_json()
        assert msg["show"] is False


def test_stream_needs_the_api_key(svc):
    client = TestClient(make_app("secret"))
    with pytest.raises(Exception):
        with client.websocket_connect("/v1/lyrics/stream") as ws:
            ws.receive_json()


def test_cover_and_details_routes(svc):
    client = TestClient(make_app())
    assert client.get("/v1/lyrics/cover").status_code == 404
    assert client.get("/v1/lyrics/details").status_code == 409
    svc._cover = (b"\x89PNGpicture", "image/png")
    r = client.get("/v1/lyrics/cover")
    assert r.status_code == 200 and r.content == b"\x89PNGpicture"
    assert r.headers["content-type"] == "image/png"
    svc._song_key, svc._query = "k", object()
    assert client.get("/v1/lyrics/details").json() == {"key": "k"}
