"""Collection store: adding, filtering, search, watched, ratings, removal."""

from __future__ import annotations

from datetime import datetime, timedelta

from openjarvis.igdigest.store import CollectionStore, normalise_verdict

from .conftest import make_item


def test_normalise_verdict_maps_ok_to_bronze():
    assert normalise_verdict("OK") == "Bronze"
    assert normalise_verdict("gold") == "Gold"
    assert normalise_verdict("**Silver**") == "Silver"
    assert normalise_verdict("Platinum") is None
    assert normalise_verdict(None) is None


def test_trash_is_only_recorded_as_seen(store: CollectionStore):
    res = store.add_items(
        [make_item("TrashOne1", "Trash"), make_item("KeepOne11", "Gold")]
    )
    assert (res.added, res.trashed) == (1, 1)
    assert store.get("TrashOne1") is None
    assert store.get("KeepOne11")["verdict"] == "Gold"
    assert store.unseen(["TrashOne1", "KeepOne11", "NewOne111"]) == ["NewOne111"]


def test_validation_errors_and_duplicates(store: CollectionStore):
    bad = make_item("Missing01")
    del bad["title"]
    res = store.add_items(
        [bad, make_item("Weird0001", "Platinum"), make_item("BadId/../x")]
    )
    assert res.added == 0
    assert len(res.errors) == 3
    store.add_items([make_item("Dupe00001")])
    again = store.add_items([make_item("Dupe00001")])
    assert again.added == 0 and "already" in again.errors[0]


def test_invalid_recipe_is_dropped_valid_one_kept(store: CollectionStore):
    store.add_items(
        [
            make_item(
                "Recipe001",
                category="Cooking",
                recipe={"ingredients": ["200 g rice"], "steps": ["Rinse", "Boil"]},
            ),
            make_item("Recipe002", category="Cooking", recipe={"ingredients": []}),
        ]
    )
    assert store.get("Recipe001")["recipe"]["steps"] == ["Rinse", "Boil"]
    assert store.get("Recipe002")["recipe"] is None


def test_unknown_category_becomes_other(store: CollectionStore):
    store.add_items([make_item("Category1", category="Dance")])
    assert store.get("Category1")["category"] == "Other"


def test_list_orders_by_verdict_and_filters(store: CollectionStore):
    store.add_items(
        [
            make_item("Bronze001", "OK"),
            make_item("Silver001", "Silver"),
            make_item("Gold00001", "Gold"),
        ]
    )
    assert [r["id"] for r in store.list()] == ["Gold00001", "Silver001", "Bronze001"]
    assert store.get("Bronze001")["verdict"] == "Bronze"
    gs = store.list(verdicts=["gold", "silver"])
    assert {r["id"] for r in gs} == {"Gold00001", "Silver001"}
    store.mark_watched("Gold00001")
    assert [
        r["id"] for r in store.list(verdicts=["gold", "silver"], unwatched=True)
    ] == ["Silver001"]


def test_search_and_find(store: CollectionStore):
    store.add_items(
        [
            make_item(
                "Salmon001",
                "Silver",
                category="Cooking",
                title="Crispy skin salmon in a pan",
                creator="sample_chef",
            ),
            make_item(
                "Salmon002",
                "Bronze",
                category="Cooking",
                title="Salmon poke bowl",
                creator="sample_chef",
            ),
            make_item(
                "Idioms001",
                "Gold",
                category="Language",
                title="British idioms about weather",
            ),
        ]
    )
    assert {r["id"] for r in store.list(query="salmon")} == {"Salmon001", "Salmon002"}
    assert [r["id"] for r in store.find("the crispy salmon reel")] == ["Salmon001"]
    assert len(store.find("salmon")) == 2
    assert [
        r["id"] for r in store.find("https://www.instagram.com/reel/Idioms001/")
    ] == ["Idioms001"]
    assert store.find("Idioms001")[0]["id"] == "Idioms001"
    assert store.find("nothing like this") == []


def test_rating_and_watched(store: CollectionStore):
    store.add_items([make_item("Rate00001")])
    assert store.rate("Rate00001", "up")["rating"] == "up"
    assert store.rate("Rate00001", None)["rating"] is None
    assert store.rate("Missing00", "up") is None
    try:
        store.rate("Rate00001", "meh")
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")
    assert store.mark_watched("Rate00001")["watched"] is True
    assert store.mark_watched("Rate00001", False)["watched"] is False
    assert [r["id"] for r in store.feedback_since("")] == []
    store.rate("Rate00001", "down")
    assert [r["id"] for r in store.feedback_since("")] == ["Rate00001"]


def test_remove_and_undo(store: CollectionStore):
    store.add_items([make_item("Remove001"), make_item("Remove002")])
    assert store.remove("Remove001")["removed_at"]
    assert store.remove("Remove001") is None  # already removed
    assert [r["id"] for r in store.list()] == ["Remove002"]
    assert [r["id"] for r in store.list(removed=True)] == ["Remove001"]
    assert store.counts()["removed"] == 1
    assert store.last_removed()["id"] == "Remove001"
    assert store.undo_remove("Remove001")["removed_at"] is None
    assert store.undo_remove("Remove001") is None
    assert {r["id"] for r in store.list()} == {"Remove001", "Remove002"}


def test_undo_window_expires_and_purge(store: CollectionStore):
    store.add_items([make_item("Expire001")])
    store.remove("Expire001")
    old = (datetime.now() - timedelta(days=store.undo_days + 1)).isoformat(
        timespec="seconds"
    )
    store._conn.execute(
        "UPDATE reels SET removed_at = ? WHERE id = ?", (old, "Expire001")
    )
    store._conn.commit()
    assert store.undo_remove("Expire001") is None
    assert store.last_removed() is None
    purged = store.purge_expired()
    assert [p["id"] for p in purged] == ["Expire001"]
    assert store.get("Expire001") is None
    # Still recorded as seen so it is never collected again.
    assert store.unseen(["Expire001"]) == []


def test_counts_and_meta(store: CollectionStore):
    store.add_items([make_item("Count0001", "Gold"), make_item("Count0002", "Bronze")])
    store.mark_seen("Skipped01", "skipped", "download failed")
    c = store.counts()
    assert c["verdicts"]["Gold"] == {"total": 1, "unwatched": 1}
    assert c["total"] == 2 and c["seen"] == 3
    store.set_meta("last_run", "2026-11-01T09:00:00")
    assert store.get_meta("last_run") == "2026-11-01T09:00:00"


def test_trash_creators_feed_unfollow_counts(store: CollectionStore):
    store.add_items(
        [make_item(f"TrashC00{i}", "Trash", creator="sample_meh") for i in range(3)]
    )
    store.add_items([make_item("Bronze0C1", "Bronze", creator="sample_meh")])
    assert sorted(store.verdicts_by_creator()["sample_meh"]) == [
        "Bronze",
        "Trash",
        "Trash",
        "Trash",
    ]


def test_chinese_takeaway_is_stored_searched_and_backfilled(store: CollectionStore):
    store.add_items(
        [
            make_item("ZhStore01", "Gold", takeaway_zh="洗米可以減少澱粉。"),
            make_item("ZhStore02", "Silver"),
            make_item("ZhStore03", "Gold"),
        ]
    )
    assert store.get("ZhStore01")["takeaway_zh"] == "洗米可以減少澱粉。"
    assert store.get("ZhStore02")["takeaway_zh"] is None
    assert [r["id"] for r in store.list(query="澱粉")] == ["ZhStore01"]

    store.mark_watched("ZhStore03")
    # Unwatched reels come first, then by verdict.
    assert [r["id"] for r in store.missing_translations()] == ["ZhStore02", "ZhStore03"]
    assert (
        store.set_translations(
            {"ZhStore02": "好。", "ZhStore03": " ", "Missing01": "x"}
        )
        == 1
    )
    assert store.get("ZhStore02")["takeaway_zh"] == "好。"
    assert [r["id"] for r in store.missing_translations()] == ["ZhStore03"]


def test_older_database_gets_the_chinese_takeaway_column(tmp_path):
    import sqlite3

    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE reels (id TEXT PRIMARY KEY, url TEXT NOT NULL, creator TEXT, "
        "category TEXT NOT NULL DEFAULT 'Other', verdict TEXT NOT NULL, "
        "title TEXT NOT NULL, takeaway TEXT NOT NULL, "
        "insights TEXT NOT NULL DEFAULT '[]', action TEXT, caution TEXT, recipe TEXT, "
        "watch_full INTEGER NOT NULL DEFAULT 0, "
        "judged_from TEXT, thumbnail TEXT, source TEXT, posted TEXT, duration INTEGER, "
        "collected_at TEXT NOT NULL, watched_at TEXT, removed_at TEXT, rating TEXT, "
        "rated_at TEXT)"
    )
    conn.execute(
        "INSERT INTO reels(id, url, verdict, title, takeaway, collected_at) "
        "VALUES('OldReel01', 'u', 'Gold', 't', 'Old takeaway.', '2026-11-01T09:00:00')"
    )
    conn.commit()
    conn.close()
    with CollectionStore(db) as s:
        assert s.get("OldReel01")["takeaway_zh"] is None
        assert s.set_translations({"OldReel01": "舊的。"}) == 1
    with CollectionStore(db) as s:
        assert s.get("OldReel01")["takeaway_zh"] == "舊的。"


def test_thumbs_down_removes_and_restore_clears_it(store: CollectionStore):
    store.add_items([make_item("Down00001"), make_item("Down00002")])
    reel = store.rate("Down00001", "down")
    assert reel["rating"] == "down" and reel["removed_at"]
    assert [r["id"] for r in store.list()] == ["Down00002"]
    assert [r["id"] for r in store.list(removed=True)] == ["Down00001"]
    back = store.undo_remove("Down00001")
    assert back["removed_at"] is None and back["rating"] is None
    assert store.feedback_since("") == []
    # Thumbs up leaves the reel where it is.
    assert store.rate("Down00002", "up")["removed_at"] is None


def test_relabel_keeps_the_judges_labels(store: CollectionStore):
    store.add_items([make_item("Label0001", "Silver", category="Cooking")])
    reel = store.relabel("Label0001", verdict="gold", category="life hacks")
    assert (reel["verdict"], reel["category"]) == ("Gold", "Life hacks")
    assert (reel["ai_verdict"], reel["ai_category"]) == ("Silver", "Cooking")
    assert [r["id"] for r in store.feedback_since("")] == ["Label0001"]
    counts = store.counts()
    assert counts["verdicts"]["Gold"]["total"] == 1
    assert counts["categories"]["Life hacks"] == {"total": 1, "unwatched": 1}
    # A second change keeps the first originals.
    reel = store.relabel("Label0001", verdict="Bronze")
    assert reel["ai_verdict"] == "Silver"
    # Back to the judge's labels: no correction left to learn from.
    reel = store.relabel("Label0001", verdict="Silver", category="Cooking")
    assert reel["ai_verdict"] is None and reel["relabelled_at"] is None
    assert store.feedback_since("") == []
    assert store.relabel("Missing00", verdict="Gold") is None
    for bad in ({"verdict": "Trash"}, {"verdict": "Platinum"}, {"category": "Cars"}):
        try:
            store.relabel("Label0001", **bad)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {bad}")


def test_star_keeps_its_first_date_and_can_be_cleared(store: CollectionStore):
    store.add_items([make_item("StarOne01", "Gold")])
    assert store.get("StarOne01")["starred"] is False
    first = store.star("StarOne01")
    assert first["starred"] is True and first["starred_at"]
    assert store.star("StarOne01")["starred_at"] == first["starred_at"]
    cleared = store.star("StarOne01", False)
    assert cleared["starred"] is False and cleared["starred_at"] is None
    assert store.star("Missing99") is None


def test_an_older_database_gains_the_star_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE reels (id TEXT PRIMARY KEY, url TEXT NOT NULL, creator TEXT,"
        " category TEXT NOT NULL DEFAULT 'Other', verdict TEXT NOT NULL,"
        " title TEXT NOT NULL, takeaway TEXT NOT NULL,"
        " insights TEXT NOT NULL DEFAULT '[]', action TEXT, caution TEXT,"
        " recipe TEXT, watch_full INTEGER NOT NULL DEFAULT 0, judged_from TEXT,"
        " thumbnail TEXT, source TEXT, posted TEXT, duration INTEGER,"
        " collected_at TEXT NOT NULL, watched_at TEXT, removed_at TEXT,"
        " rating TEXT, rated_at TEXT)"
    )
    conn.execute(
        "INSERT INTO reels (id, url, verdict, title, takeaway, collected_at,"
        " watched_at, rating) VALUES ('OldReel01', 'https://x', 'Gold', 'T', 'K',"
        " '2026-01-01T00:00:00+00:00', '2026-01-02T00:00:00+00:00', 'up')"
    )
    conn.commit()
    conn.close()
    with CollectionStore(path) as store:
        reel = store.get("OldReel01")
        assert (reel["watched"], reel["rating"], reel["starred"]) == (True, "up", False)
        assert store.star("OldReel01")["starred"] is True
        assert store.get("OldReel01")["watched_at"] == "2026-01-02T00:00:00+00:00"


def test_topics_start_as_the_built_in_categories(store: CollectionStore):
    keys = [t["key"] for t in store.topics()]
    assert keys == ["Cooking", "Language", "Life hacks", "Study", "World", "Other"]


def test_renaming_reordering_and_removing_topics_changes_no_reel(
    store: CollectionStore,
):
    store.add_items([make_item("TopicOne1", "Gold", category="Cooking")])
    before = store.get("TopicOne1")
    saved = store.set_topics(
        [
            {"key": "Study", "name": "Revision"},
            {"name": "Money"},
            {"key": "Other", "name": "Renamed other"},
        ]
    )
    assert saved == [
        {"key": "Study", "name": "Revision"},
        {"key": "Money", "name": "Money"},
        {"key": "Other", "name": "Other"},
    ]
    assert store.topics() == saved
    assert store.get("TopicOne1") == before


def test_other_is_always_kept(store: CollectionStore):
    assert store.set_topics([{"name": "Only"}])[-1] == {"key": "Other", "name": "Other"}


def test_bad_topic_lists_are_refused(store: CollectionStore):
    import pytest

    for bad in (
        [],
        "Cooking",
        [{"name": ""}],
        [{"name": "x" * 25}],
        [{"name": "Same"}, {"name": "same"}],
        [{"key": "A", "name": "One"}, {"key": "a", "name": "Two"}],
        [{"name": f"T{i}"} for i in range(41)],
        ["Cooking"],
    ):
        with pytest.raises(ValueError):
            store.set_topics(bad)
    assert len(store.topics()) == 6


def test_a_reel_can_move_to_a_topic_the_user_made(store: CollectionStore):
    import pytest

    store.add_items([make_item("MoveOne01", "Gold", category="Cooking")])
    store.rename_topic("Cooking", "Food")
    store.add_topic("Money")
    moved = store.relabel("MoveOne01", category="money")
    assert (moved["category"], moved["ai_category"]) == ("Money", "Cooking")
    assert store.relabel("MoveOne01", category="Food")["category"] == "Cooking"
    assert store.relabel("MoveOne01", category="Study")["category"] == "Study"
    with pytest.raises(ValueError):
        store.relabel("MoveOne01", category="Nowhere")


def test_two_windows_cannot_wipe_each_others_topics(store: CollectionStore):
    # Each step is applied to the list as it is now, never to an older copy.
    store.add_topic("Gym")
    store.rename_topic("World", "News")
    store.order_topics(["Study", "Cooking", "Language", "Life hacks", "World", "Other"])
    assert [(t["key"], t["name"]) for t in store.topics()] == [
        ("Study", "Study"),
        ("Cooking", "Cooking"),
        ("Language", "Language"),
        ("Life hacks", "Life hacks"),
        ("World", "News"),
        ("Other", "Other"),
        ("Gym", "Gym"),
    ]


def test_a_removed_topic_comes_back_with_its_reels(store: CollectionStore):
    import pytest

    store.add_items([make_item("LangOne01", "Gold", category="Language")])
    before = store.get("LangOne01")
    store.rename_topic("Language", "Languages 語言")
    state = store.remove_topic("Language")
    assert state["removed"] == [{"key": "Language", "name": "Languages 語言"}]
    assert store.get("LangOne01") == before
    # Other changes in between do not end the way back.
    store.add_topic("Gym")
    store.remove_topic("Gym")
    store.rename_topic("World", "News")

    state = store.restore_topic("Language")
    assert state["topics"][1] == {"key": "Language", "name": "Languages 語言"}
    assert [t["key"] for t in state["removed"]] == ["Gym"]
    assert store.get("LangOne01") == before

    # Typing the name it had, or the one it first had, brings the same topic back.
    store.remove_topic("Language")
    assert {"key": "Language", "name": "languages 語言"} in store.add_topic(
        "languages 語言"
    )["topics"]
    store.remove_topic("Language")
    assert {"key": "Language", "name": "Language"} in store.add_topic("Language")[
        "topics"
    ]
    assert store.removed_topics()[0]["key"] == "Gym"
    with pytest.raises(LookupError):
        store.restore_topic("Never there")


def test_topic_names_cannot_collide(store: CollectionStore):
    import pytest

    store.rename_topic("Cooking", "Food")
    with pytest.raises(ValueError, match="already a topic called Food"):
        store.add_topic("food")
    with pytest.raises(ValueError, match="first name of the topic now called Food"):
        store.add_topic("Cooking")
    with pytest.raises(ValueError, match="first name"):
        store.rename_topic("World", "cooking")
    with pytest.raises(ValueError, match="already a topic called Study"):
        store.rename_topic("World", "Study")
    for bad in ("", "   ", "x" * 25):
        with pytest.raises(ValueError):
            store.add_topic(bad)
    with pytest.raises(ValueError):
        store.rename_topic("Other", "Rest")
    with pytest.raises(ValueError):
        store.remove_topic("Other")
    with pytest.raises(LookupError):
        store.rename_topic("Nowhere", "X")
    assert store.rename_topic("Cooking", "Food")["topics"][0]["name"] == "Food"
    store.remove_topic("Study")
    store.rename_topic("World", "Study")
    with pytest.raises(ValueError, match="already a topic called Study"):
        store.restore_topic("Study")
    for i in range(40 - len(store.topics())):
        store.add_topic(f"T{i}")
    assert len(store.topics()) == 40
    with pytest.raises(ValueError, match="at most 40"):
        store.add_topic("One too many")


def test_changing_one_setting_keeps_the_others(store: CollectionStore):
    store.change_prefs({"look": {"size": "l"}, "pin": False})
    assert store.change_prefs({"look": {"size": "s"}}) == {
        "look": {"size": "s"},
        "pin": False,
    }
    assert store.prefs() == {"look": {"size": "s"}, "pin": False}


def test_two_windows_keep_each_others_look(store: CollectionStore):
    store.set_prefs({"look": {"size": "m", "gap": "normal", "corner": "round"}})
    # One window changes the spacing, a window opened earlier the corners.
    store.change_prefs({"look": {"gap": "tight"}})
    store.change_prefs({"look": {"corner": "square"}})
    assert store.prefs()["look"] == {"size": "m", "gap": "tight", "corner": "square"}
    # A setting that was not a group before is replaced whole.
    store.change_prefs({"pin": True})
    assert store.change_prefs({"pin": {"a": 1}})["pin"] == {"a": 1}


def test_prefs_round_trip_and_limits(store: CollectionStore):
    import pytest

    assert store.prefs() == {}
    assert store.set_prefs({"look": {"size": "l"}}) == {"look": {"size": "l"}}
    assert store.prefs() == {"look": {"size": "l"}}
    with pytest.raises(ValueError):
        store.set_prefs(["no"])
    with pytest.raises(ValueError):
        store.set_prefs({"big": "x" * 20000})
    store.set_meta("page_prefs", "not json")
    assert store.prefs() == {}
