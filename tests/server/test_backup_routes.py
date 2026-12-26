"""/v1/backups: what Settings shows, and what it can ask for."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from openjarvis.backup import restore, store  # noqa: E402
from openjarvis.backup.contents import PARTS  # noqa: E402
from openjarvis.backup.locks import Working  # noqa: E402
from openjarvis.server.backup_routes import router  # noqa: E402

URL = "/v1/backups"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(store, "_SPARE_SPACE", 0)
    (tmp_path / "USER.md").write_text("- Likes tea\n")
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_starts_empty(client):
    view = client.get(URL).json()
    assert view["backups"] == []
    assert view["automatic"] is True and view["keep"] == 14
    assert [part["id"] for part in view["parts"]] == list(PARTS)
    assert view["problem"] is view["waiting"] is view["last_restore"] is None


def test_makes_and_deletes_a_backup(client):
    (made,) = client.post(URL).json()["backups"]
    assert made["kind"] == "manual"
    assert made["parts"] == list(PARTS)
    assert client.delete(f"{URL}/{made['id']}").json()["backups"] == []
    assert client.delete(f"{URL}/{made['id']}").status_code == 404


def test_a_restore_is_asked_for_and_cancelled(client, tmp_path):
    (made,) = client.post(URL).json()["backups"]
    (tmp_path / "USER.md").write_text("- Likes coffee\n")

    view = client.post(f"{URL}/{made['id']}/restore", json={"parts": ["memories"]})
    assert view.json()["waiting"] == {"backup_id": made["id"], "parts": ["memories"]}
    # Only asked for: the server has the files open.
    assert (tmp_path / "USER.md").read_text() == "- Likes coffee\n"
    assert client.delete(f"{URL}/{made['id']}").status_code == 409

    assert client.delete(f"{URL}/waiting").json()["waiting"] is None
    assert restore.requested() is None


def test_says_why_something_cannot_be_done(client):
    (made,) = client.post(URL).json()["backups"]
    restore_url = f"{URL}/{made['id']}/restore"
    assert "at least one part" in client.post(restore_url, json={"parts": []}).text
    (store.saved_folder() / made["id"] / "memories/USER.md").unlink()
    answer = client.post(restore_url, json={"parts": ["memories"]})
    assert answer.status_code == 409
    assert "USER.md is missing" in answer.json()["detail"]
    missing = f"{URL}/2026-01-01-000000-manual/restore"
    assert client.post(missing, json={"parts": ["memories"]}).status_code == 404
    with Working(store.locks_folder()):
        assert client.post(URL).status_code == 409


def test_a_name_cannot_reach_another_folder(client, tmp_path):
    for name in ("..%2F..", "%2e%2e", ".locks", "saved"):
        assert client.delete(f"{URL}/{name}").status_code in (404, 405)
    assert (tmp_path / "USER.md").exists()
