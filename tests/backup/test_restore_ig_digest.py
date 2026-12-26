"""IG Digest across a backup and a restore: stars, topics and page settings."""

from __future__ import annotations

import sqlite3

import pytest

from openjarvis.backup import restore, store
from openjarvis.igdigest.store import CollectionStore

OLD_REELS = (
    "CREATE TABLE reels (id TEXT PRIMARY KEY, url TEXT NOT NULL, creator TEXT,"
    " category TEXT NOT NULL DEFAULT 'Other', verdict TEXT NOT NULL,"
    " title TEXT NOT NULL, takeaway TEXT NOT NULL,"
    " insights TEXT NOT NULL DEFAULT '[]', action TEXT, caution TEXT,"
    " recipe TEXT, watch_full INTEGER NOT NULL DEFAULT 0, judged_from TEXT,"
    " thumbnail TEXT, source TEXT, posted TEXT, duration INTEGER,"
    " collected_at TEXT NOT NULL, watched_at TEXT, removed_at TEXT,"
    " rating TEXT, rated_at TEXT)"
)
WATCHED = "2026-01-02T00:00:00+00:00"


@pytest.fixture(autouse=True)
def _no_running_server(monkeypatch):
    monkeypatch.setattr(restore, "_slot", None)
    yield
    if restore._slot is not None:
        restore._slot.release()


def _collection(home):
    return home.path / "igdigest" / "collection.db"


def _columns(path) -> set[str]:
    conn = sqlite3.connect(path)
    try:
        return {row[1] for row in conn.execute("PRAGMA table_info(reels)")}
    finally:
        conn.close()


def _old_collection(home) -> None:
    """A collection as it was before stars existed, with one watched, liked reel."""
    path = _collection(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(OLD_REELS)
    conn.execute(
        "INSERT INTO reels (id, url, category, verdict, title, takeaway,"
        " collected_at, watched_at, rating) VALUES ('OldReel01', 'https://x',"
        " 'Study', 'Gold', 'T', 'K', '2026-01-01T00:00:00+00:00', ?, 'up')",
        (WATCHED,),
    )
    conn.commit()
    conn.close()


def test_a_backup_from_before_stars_can_be_put_back(home):
    _old_collection(home)
    made = store.create()
    assert "ig_digest" in made.parts

    # The new version opens it, and the user stars a reel and edits the topics.
    with CollectionStore(_collection(home)) as digest:
        digest.star("OldReel01")
        digest.rename_topic("Cooking", "Food")
        digest.remove_topic("World")
        digest.set_prefs({"look": {"size": "l"}})
    assert "starred_at" in _columns(_collection(home))

    restore.restore_now(made.id)

    # The file is the old one again, and opening it brings it up to date.
    assert "starred_at" not in _columns(_collection(home))
    with CollectionStore(_collection(home)) as digest:
        reel = digest.get("OldReel01")
        assert (reel["watched_at"], reel["rating"]) == (WATCHED, "up")
        assert reel["category"] == "Study"
        assert reel["starred"] is False
        assert [t["name"] for t in digest.topics()][:2] == ["Cooking", "Language"]
        assert len(digest.topics()) == 6 and digest.removed_topics() == []
        assert digest.prefs() == {}
        assert digest.star("OldReel01")["starred"] is True


def test_stars_topics_and_page_settings_come_back(home):
    _old_collection(home)
    with CollectionStore(_collection(home)) as digest:
        digest.star("OldReel01")
        digest.rename_topic("Study", "Revision")
        digest.add_topic("Fitness")
        digest.remove_topic("World")
        saved = digest.topic_state()
        digest.set_prefs({"look": {"size": "l"}, "pin": False})
        starred_at = digest.get("OldReel01")["starred_at"]
    made = store.create()

    with CollectionStore(_collection(home)) as digest:
        digest.star("OldReel01", False)
        digest.rename_topic("Study", "Study")
        digest.remove_topic("Fitness")
        digest.restore_topic("World")
        digest.set_prefs({})
        digest.relabel("OldReel01", category="Cooking")

    restore.restore_now(made.id)

    with CollectionStore(_collection(home)) as digest:
        reel = digest.get("OldReel01")
        assert reel["starred"] is True and reel["starred_at"] == starred_at
        assert (reel["watched_at"], reel["rating"]) == (WATCHED, "up")
        assert reel["category"] == "Study"
        assert digest.topic_state() == saved
        assert saved["removed"] == [{"key": "World", "name": "World"}]
        assert digest.prefs() == {"look": {"size": "l"}, "pin": False}
