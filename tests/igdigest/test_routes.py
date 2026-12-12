"""``/v1/igdigest`` API routes."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.server.igdigest_routes import create_igdigest_router  # noqa: E402

from .conftest import JPEG, make_item  # noqa: E402


@pytest.fixture()
def client(settings, store):
    store.add_items(
        [
            make_item(
                "ApiGold01",
                "Gold",
                thumbnail="ApiGold01.jpg",
                title="Pan seared salmon",
            ),
            make_item("ApiSilv01", "Silver"),
            make_item("ApiBron01", "Bronze"),
        ]
    )
    (settings.thumbs_dir / "ApiGold01.jpg").write_bytes(JPEG)
    (settings.root / "secret.txt").write_text("private", encoding="utf-8")
    app = FastAPI()
    app.include_router(
        create_igdigest_router(
            settings_factory=lambda: settings, store_factory=lambda s: store
        )
    )
    return TestClient(app)


def test_list_and_filters(client):
    data = client.get("/v1/igdigest/reels").json()
    assert [r["id"] for r in data["reels"]] == ["ApiGold01", "ApiSilv01", "ApiBron01"]
    gold = data["reels"][0]
    assert gold["thumbnail_url"] == "/v1/igdigest/thumbs/ApiGold01"
    assert gold["url"] == "https://www.instagram.com/reel/ApiGold01/"
    assert "thumbnail" not in gold
    assert len(client.get("/v1/igdigest/reels?verdict=bronze").json()["reels"]) == 1
    assert [
        r["id"] for r in client.get("/v1/igdigest/reels?q=salmon").json()["reels"]
    ] == ["ApiGold01"]


def test_unwatched_dashboard_and_mark_watched(client):
    data = client.get("/v1/igdigest/unwatched").json()
    assert [r["id"] for r in data["reels"]] == ["ApiGold01", "ApiSilv01"] and data[
        "total"
    ] == 2
    r = client.post(
        "/v1/igdigest/reels/ApiGold01/watched", json={"watched": True}
    ).json()
    assert r["watched"] is True
    data = client.get("/v1/igdigest/unwatched").json()
    assert [r["id"] for r in data["reels"]] == ["ApiSilv01"] and data["total"] == 1
    assert (
        client.post(
            "/v1/igdigest/reels/ApiGold01/watched", json={"watched": False}
        ).json()["watched"]
        is False
    )


def test_rating(client, store):
    assert (
        client.post(
            "/v1/igdigest/reels/ApiSilv01/rating", json={"rating": "down"}
        ).json()["rating"]
        == "down"
    )
    assert store.feedback_since("")[0]["id"] == "ApiSilv01"
    assert (
        client.post(
            "/v1/igdigest/reels/ApiSilv01/rating", json={"rating": "meh"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/v1/igdigest/reels/ApiSilv01/rating", json={"rating": None}
        ).json()["rating"]
        is None
    )
    assert (
        client.post(
            "/v1/igdigest/reels/Missing001/rating", json={"rating": "up"}
        ).status_code
        == 404
    )


def test_remove_and_restore(client):
    res = client.post("/v1/igdigest/reels/ApiSilv01/remove").json()
    assert res["reel"]["removed_at"] and res["undo_days"] == 7
    assert "ApiSilv01" not in [
        r["id"] for r in client.get("/v1/igdigest/reels").json()["reels"]
    ]
    removed = client.get("/v1/igdigest/reels?removed=true").json()["reels"]
    assert [r["id"] for r in removed] == ["ApiSilv01"]
    assert (
        client.post("/v1/igdigest/reels/ApiSilv01/restore").json()["removed_at"] is None
    )
    assert client.post("/v1/igdigest/reels/ApiSilv01/restore").status_code == 404
    assert client.post("/v1/igdigest/reels/Missing001/remove").status_code == 404


def test_thumbnail_served_and_traversal_blocked(client):
    r = client.get("/v1/igdigest/thumbs/ApiGold01")
    assert (
        r.status_code == 200
        and r.headers["content-type"] == "image/jpeg"
        and r.content == JPEG
    )
    assert client.get("/v1/igdigest/thumbs/ApiSilv01").status_code == 404
    for bad in ("..%2Fsecret.txt", "%2E%2E%2F%2E%2E%2Fsecret", "secret.txt", "a"):
        resp = client.get(f"/v1/igdigest/thumbs/{bad}")
        assert resp.status_code in (400, 404), bad
        assert b"private" not in resp.content


def test_thumbnail_rejects_stored_path_outside_folder(client, store):
    store._conn.execute(
        "UPDATE reels SET thumbnail = ? WHERE id = ?", ("../secret.txt", "ApiBron01")
    )
    store._conn.commit()
    resp = client.get("/v1/igdigest/thumbs/ApiBron01")
    assert resp.status_code == 404 and b"private" not in resp.content


def test_status(client):
    data = client.get("/v1/igdigest/status").json()
    assert data["counts"]["total"] == 3 and data["judge"] == "cli"
    assert data["verdicts"] == ["Gold", "Silver", "Bronze"]
    assert data["run"]["pending_now"] == 0
    sched = data["schedule"]
    assert sched["unwatched"] == 2 and sched["max_unwatched"] == 15
    assert sched["interval_days"] == 3 and isinstance(sched["paused"], list)


def test_routes_require_api_key_when_configured(settings, store):
    from openjarvis.server.auth_middleware import AuthMiddleware

    app = FastAPI()
    app.include_router(
        create_igdigest_router(
            settings_factory=lambda: settings, store_factory=lambda s: store
        )
    )
    app.add_middleware(AuthMiddleware, api_key="sk-test")
    c = TestClient(app)
    assert c.get("/v1/igdigest/reels").status_code == 401
    assert c.get("/v1/igdigest/thumbs/ApiGold01").status_code == 401
    ok = c.get("/v1/igdigest/reels", headers={"Authorization": "Bearer sk-test"})
    assert ok.status_code == 200


def test_relabel_and_thumbs_down(client, store):
    res = client.post(
        "/v1/igdigest/reels/ApiBron01/labels",
        json={"verdict": "Gold", "category": "Study"},
    )
    assert res.status_code == 200
    assert (res.json()["verdict"], res.json()["category"]) == ("Gold", "Study")
    assert res.json()["ai_verdict"] == "Bronze"
    bad = client.post("/v1/igdigest/reels/ApiBron01/labels", json={"verdict": "Trash"})
    assert bad.status_code == 400
    assert "Study" in client.get("/v1/igdigest/status").json()["categories"]
    down = client.post("/v1/igdigest/reels/ApiSilv01/rating", json={"rating": "down"})
    assert down.json()["removed_at"]
    ids = [r["id"] for r in client.get("/v1/igdigest/reels").json()["reels"]]
    assert "ApiSilv01" not in ids
