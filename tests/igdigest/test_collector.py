"""Collector parsing (saved fixture JSON, no network) and the follow queue."""

from __future__ import annotations

import pytest

from openjarvis.igdigest import collector, follow
from openjarvis.igdigest.settings import IgDigestSettings

from .conftest import load_fixture


def test_parse_collect_result_fixture():
    reels = collector.parse_collect_result(load_fixture("collect_result.json"), "reels")
    assert [r["id"] for r in reels] == ["AbCdEf123", "GhIjKl456", "MnOpQr789"]
    first = reels[0]
    assert first == {
        "id": "AbCdEf123",
        "video": True,
        "creator": "sample_cook",
        "caption": "Crispy rice in 10 minutes",
        "posted": "2026-10-01",
        "source": "reels",
    }
    assert reels[2]["caption"] == ""


def test_parse_collect_result_error():
    with pytest.raises(RuntimeError, match="logged out"):
        collector.parse_collect_result(load_fixture("collect_error.json"), "following")


def test_parse_store_result_fixture_merges_links():
    found = {
        r["id"]: r
        for r in collector.parse_store_result(load_fixture("store_result.json"), "dm")
    }
    assert set(found) == {"DmReel0001", "DmPhoto002", "LinkOnly003", "PostOnly004"}
    assert found["DmReel0001"]["creator"] == "sample_maker"
    assert found["DmPhoto002"]["video"] is False
    assert (
        found["LinkOnly003"]["video"] is True
        and found["LinkOnly003"]["creator"] is None
    )
    assert found["PostOnly004"]["video"] is False
    assert all(r["source"] == "dm" for r in found.values())


def test_pick_new_skips_known_and_limits():
    cands = [{"id": i} for i in ("a1", "b2", "c3", "d4")]
    have = {"b2"}
    assert [c["id"] for c in collector.pick_new(cands, have, 2)] == ["a1", "c3"]
    assert {"a1", "c3"} <= have


def test_blocked_reason():
    assert collector.blocked_reason("https://www.instagram.com/challenge/abc/", "")
    assert "try again later" in collector.blocked_reason(
        "https://www.instagram.com/", "Please TRY AGAIN LATER"
    )
    assert collector.blocked_reason("https://www.instagram.com/", "Home feed") is None


def test_reel_url():
    assert (
        collector.reel_url("AbCdEf123") == "https://www.instagram.com/reel/AbCdEf123/"
    )
    assert (
        collector.reel_url("AbCdEf123", video=False)
        == "https://www.instagram.com/p/AbCdEf123/"
    )


def test_follow_queue_round_trip(tmp_path):
    q, f = tmp_path / "follow_queue.txt", tmp_path / "followed.txt"
    q.write_text("# comment\nsample_one\n@sample_two\nsample_three\n", encoding="utf-8")
    assert follow.next_handles(q, 2) == ["sample_one", "sample_two"]
    follow.record_follows(q, f, ["sample_one"], gone=["sample_two"])
    assert follow.queued(q) == ["sample_three"]
    assert follow.followed(f) == ["sample_one"]
    assert follow.enqueue(
        q, f, ["sample_one", "sample_four", "bad handle!", "sample_four"]
    ) == ["sample_four"]
    assert follow.queued(q) == ["sample_three", "sample_four"]


def test_unfollow_candidates():
    by = {
        "sample_meh": ["Bronze"] * 5 + ["Trash"] * 3,
        "sample_good": ["Gold"] + ["Trash"] * 9,
        "sample_new": ["Trash"],
    }
    assert follow.unfollow_candidates(
        by, ["sample_meh", "sample_good", "sample_new"]
    ) == ["sample_meh"]


def test_account_reads_older_settings_file(tmp_path):
    legacy = tmp_path / "config.json"
    legacy.write_text(
        '{"username": "sample_collector", "main_account": "sample_main"}',
        encoding="utf-8",
    )
    s = IgDigestSettings(
        data_dir=str(tmp_path / "d"),
        legacy_settings=str(legacy),
        main_account="override_main",
    )
    acc = s.account()
    assert acc["username"] == "sample_collector"
    assert acc["main_account"] == "override_main"
    assert acc["dm_thread"] == ""


def test_collect_js_is_packaged():
    js = collector._script("collect.js")
    assert "XDTMediaDict:" in js and "/api/v1" not in js
    assert "getRecordIDs" in collector._script("store.js")
