"""Import of an existing digest folder."""

from __future__ import annotations

import json
from pathlib import Path

from openjarvis.igdigest.importer import import_legacy, map_item

from .conftest import JPEG


def _legacy(tmp_path: Path) -> Path:
    src = tmp_path / "legacy"
    (src / "site" / "thumbs").mkdir(parents=True)
    reels = [
        {
            "id": "LegacyGold1",
            "url": "https://www.instagram.com/reel/LegacyGold1/",
            "creator": "sample_a",
            "category": "Study",
            "verdict": "Gold",
            "title": "Spaced repetition basics",
            "takeaway": "Review just before you forget.",
            "insights": ["Use expanding gaps"],
            "watch_full": False,
            "source": "caption, transcript",
            "collected_from": "dm",
            "posted": "2026-09-01",
            "duration": 30,
            "added": "2026-10-01T09:00:00",
            "thumb": "thumbs/LegacyGold1.jpg",
        },
        {
            "id": "LegacyOkay1",
            "url": "https://www.instagram.com/reel/LegacyOkay1/",
            "creator": "sample_b",
            "category": "Cooking",
            "verdict": "OK",
            "title": "Rinse rice first",
            "takeaway": "Removes starch.",
            "insights": [],
            "watch_full": False,
            "source": "caption only",
            "added": "2026-10-02T09:00:00",
            "thumb": "thumbs/LegacyOkay1.jpg",
            "recipe": {"ingredients": ["200 g rice"], "steps": ["Rinse", "Cook"]},
        },
        {
            "id": "LegacyTrsh1",
            "url": "https://www.instagram.com/reel/LegacyTrsh1/",
            "creator": "sample_c",
            "category": "Other",
            "verdict": "Trash",
            "title": "Dance clip",
            "takeaway": "Nothing to keep.",
            "insights": [],
            "added": "2026-10-03T09:00:00",
            "thumb": "thumbs/LegacyTrsh1.jpg",
        },
        {
            "id": "LegacyEvil1",
            "url": "https://www.instagram.com/reel/LegacyEvil1/",
            "verdict": "Silver",
            "title": "Has a hostile thumb path",
            "takeaway": "x",
            "thumb": "../../outside.jpg",
        },
    ]
    (src / "reels.json").write_text(json.dumps(reels), encoding="utf-8")
    seen = {r["id"]: {"at": r.get("added", ""), "status": r["verdict"]} for r in reels}
    seen["LegacySkip1"] = {
        "at": "2026-10-04T09:00:00",
        "status": "skipped",
        "reason": "download failed",
    }
    (src / "seen.json").write_text(json.dumps(seen), encoding="utf-8")
    (src / "feedback.json").write_text(
        json.dumps(
            {
                "LegacyGold1": {
                    "rating": "up",
                    "rated_at": "2026-10-05T10:00:00",
                    "read": True,
                }
            }
        ),
        encoding="utf-8",
    )
    (src / "state.json").write_text(
        json.dumps({"last_run": "2026-11-01T09:00:00"}), encoding="utf-8"
    )
    (src / "profile.md").write_text(
        "## Scoring\n\n"
        "- Use the content-filter verdict scale (Gold, Silver, OK, Trash).\n"
        "- Off-profile reels can reach OK at most.\n\n"
        "## Learned from ratings\n\n- No ratings yet.\n",
        encoding="utf-8",
    )
    (src / "follow_queue.txt").write_text("# queue\nsample_next\n", encoding="utf-8")
    (src / "followed.txt").write_text("2026-10-01 sample_a Study\n", encoding="utf-8")
    for rid in ("LegacyGold1", "LegacyOkay1", "LegacyTrsh1"):
        (src / "site" / "thumbs" / f"{rid}.jpg").write_bytes(JPEG)
    (tmp_path / "outside.jpg").write_bytes(JPEG)
    return src


def test_map_item_converts_fields():
    item = map_item(
        {
            "id": "Map0000001",
            "verdict": "OK",
            "source": "caption",
            "collected_from": "saved",
            "added": "2026-10-01T09:00:00",
            "thumb": "thumbs/Map0000001.jpg",
        },
        {"Map0000001": {"rating": "down", "rated_at": "2026-10-02T09:00:00"}},
    )
    assert item["verdict"] == "Bronze"
    assert item["judged_from"] == "caption" and item["source"] == "saved"
    assert item["collected_at"] == "2026-10-01T09:00:00"
    assert item["thumbnail"] == "Map0000001.jpg"
    assert item["rating"] == "down" and "watched_at" not in item


def test_import_maps_verdicts_and_keeps_trash_seen(tmp_path, settings, store):
    report = import_legacy(_legacy(tmp_path), settings, store)
    assert report.kept == 3 and report.trash == 1
    assert store.get("LegacyOkay1")["verdict"] == "Bronze"
    assert store.get("LegacyOkay1")["recipe"]["steps"] == ["Rinse", "Cook"]
    assert store.get("LegacyTrsh1") is None
    assert store.unseen(["LegacyTrsh1", "LegacySkip1"]) == []
    gold = store.get("LegacyGold1")
    assert gold["rating"] == "up" and gold["watched"] is True and gold["source"] == "dm"
    assert store.get_meta("last_run") == "2026-11-01T09:00:00"


def test_import_copies_thumbs_safely_and_migrates_files(tmp_path, settings, store):
    import_legacy(_legacy(tmp_path), settings, store)
    assert (settings.thumbs_dir / "LegacyGold1.jpg").is_file()
    assert not (settings.thumbs_dir / "LegacyTrsh1.jpg").exists()
    # A thumbnail path pointing outside the thumbs folder is ignored.
    assert store.get("LegacyEvil1")["thumbnail"] is None
    assert not (settings.thumbs_dir / "outside.jpg").exists()
    profile = settings.profile_file.read_text(encoding="utf-8")
    assert "Gold, Silver, Bronze, Trash" in profile and "reach Bronze" in profile
    assert "content-filter" not in profile
    assert "sample_next" in settings.follow_queue_path.read_text(encoding="utf-8")
    assert settings.followed_path.is_file()


def test_import_is_idempotent(tmp_path, settings, store):
    src = _legacy(tmp_path)
    import_legacy(src, settings, store)
    again = import_legacy(src, settings, store)
    assert again.kept == 0 and again.already == 3 and again.trash == 0
    assert store.counts()["total"] == 3


def test_import_rejects_empty_folder(tmp_path, settings, store):
    import pytest

    with pytest.raises(FileNotFoundError):
        import_legacy(tmp_path / "missing", settings, store)
