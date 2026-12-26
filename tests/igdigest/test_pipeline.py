"""Daily pipeline steps with fake browser, downloader and judge."""

from __future__ import annotations

import json

from openjarvis.igdigest import follow, pipeline
from openjarvis.igdigest.judge import BaseJudge, JudgeOutput, finalise
from openjarvis.igdigest.profile import learned_section

from .conftest import make_item, make_pending


class ScriptedJudge(BaseJudge):
    name = "scripted"

    def __init__(self, settings, verdicts, learned=None):
        super().__init__(settings)
        self.verdicts = verdicts
        self.learned = learned or []
        self.seen_profiles = []

    def judge(self, reels, profile, recent_titles=()):
        self.seen_profiles.append(profile)
        out = JudgeOutput()
        for r in reels:
            v = self.verdicts.get(r.id)
            if v is None:
                continue
            if v == "skip":
                out.skipped.append({"id": r.id, "reason": "unclear"})
                continue
            out.items.append(
                finalise(
                    {
                        "id": r.id,
                        "verdict": v,
                        "title": f"About {r.id}",
                        "takeaway": "Useful.",
                    },
                    r,
                    self.settings.thumbs_dir,
                )
            )
        return out

    def learn(self, profile, ratings):
        return self.learned


def test_judge_step_stores_results_and_cleans_up(settings, store):
    for rid, creator in [
        ("PipeGold1", "sample_new"),
        ("PipeTrsh1", "sample_x"),
        ("PipeSkip1", "sample_y"),
        ("PipeLate1", "sample_z"),
    ]:
        make_pending(settings, rid, creator=creator)
    judge = ScriptedJudge(
        settings, {"PipeGold1": "Gold", "PipeTrsh1": "Trash", "PipeSkip1": "skip"}
    )
    lines = []
    code = pipeline.judge(settings, store, lines.append, judge_impl=judge)
    assert code == pipeline.EXIT_OK
    gold = store.get("PipeGold1")
    assert gold["verdict"] == "Gold" and gold["thumbnail"] == "PipeGold1.jpg"
    assert gold["collected_at"] == "2026-11-01T09:00:00"
    assert store.get("PipeTrsh1") is None
    # Judged and skipped folders are gone; Trash thumbnails too.
    assert not (settings.pending_dir / "PipeGold1").exists()
    assert not (settings.pending_dir / "PipeTrsh1").exists()
    assert not (settings.thumbs_dir / "PipeTrsh1.jpg").exists()
    assert (settings.thumbs_dir / "PipeGold1.jpg").exists()
    # The reel the judge did not return stays pending with an attempt counted.
    meta = json.loads((settings.pending_dir / "PipeLate1" / "meta.json").read_text())
    assert meta["attempts"] == 1
    # Gold creators are queued to follow.
    assert follow.queued(settings.follow_queue_path) == ["sample_new"]
    assert store.get_meta("last_run")
    assert any("Gold: About PipeGold1" in ln for ln in lines)


def test_unjudged_reel_gives_up_after_attempts(settings, store):
    make_pending(settings, "PipeStuck", attempts=pipeline.MAX_ATTEMPTS - 1)
    pipeline.judge(
        settings, store, lambda m: None, judge_impl=ScriptedJudge(settings, {})
    )
    assert store.unseen(["PipeStuck"]) == []
    assert not (settings.pending_dir / "PipeStuck").exists()


def test_judge_failure_keeps_reels_pending(settings, store):
    class Broken(ScriptedJudge):
        def judge(self, reels, profile, recent_titles=()):
            raise RuntimeError("model offline")

    make_pending(settings, "PipeKeep1")
    code = pipeline.judge(
        settings, store, lambda m: None, judge_impl=Broken(settings, {})
    )
    assert code == pipeline.EXIT_FAILED
    assert (settings.pending_dir / "PipeKeep1").exists()


def test_learning_from_ratings_updates_profile(settings, store):
    store.add_items([make_item("Rated0001")])
    store.rate("Rated0001", "up")
    judge = ScriptedJudge(settings, {}, learned=["Favour UK admin tips"])
    pipeline.judge(settings, store, lambda m: None, judge_impl=judge)
    assert learned_section(settings.profile_file.read_text(encoding="utf-8")) == [
        "Favour UK admin tips"
    ]
    assert store.get_meta("last_learned")
    # No new ratings: the profile is left alone next time.
    judge.learned = ["Something else"]
    pipeline.judge(settings, store, lambda m: None, judge_impl=judge)
    assert learned_section(settings.profile_file.read_text(encoding="utf-8")) == [
        "Favour UK admin tips"
    ]


def test_a_move_to_the_users_own_topic_starts_no_learning(settings, store):
    store.add_items([make_item("Moved0001", category="Cooking")])
    store.add_topic("Gym")
    store.relabel("Moved0001", category="Gym")
    judge = ScriptedJudge(settings, {}, learned=["Label workouts as Gym"])
    pipeline.judge(settings, store, lambda m: None, judge_impl=judge)
    assert not store.get_meta("last_learned")
    if settings.profile_file.exists():
        assert learned_section(settings.profile_file.read_text(encoding="utf-8")) == []


def test_collect_step_with_fake_browser(settings, store):
    store.mark_seen("SeenAlready", "Bronze")

    def gather(s, have, log, on_dm_thread=None):
        assert "SeenAlready" in have
        on_dm_thread("https://www.instagram.com/direct/t/123/")
        return {
            "picked": [
                {"id": "NewReel01", "source": "dm"},
                {"id": "BadReel01", "source": "reels"},
            ],
            "followed": ["sample_f"],
        }

    def prepare(item, s, transcribe):
        if item["id"] == "BadReel01":
            return "download failed: private"
        make_pending(s, item["id"])
        return None

    code = pipeline.collect(
        settings,
        store,
        lambda m: None,
        prepare=prepare,
        gather=gather,
        transcribe=lambda p: "",
        sleep=lambda s: None,
    )
    assert code == pipeline.EXIT_OK
    assert pipeline.pending_ids(settings) == {"NewReel01"}
    assert store.unseen(["BadReel01"]) == []
    assert store.get_meta("dm_thread").endswith("/direct/t/123/")
    st = pipeline.read_status(settings)
    assert (
        st["collected"] == 1 and st["followed"] == ["sample_f"] and st["login"] == "ok"
    )


def test_collect_retries_throttled_downloads(settings, store):
    throttled = (
        "download failed: ERROR: [Instagram] SlowReel1: Instagram sent an empty "
        "media response. Check if this post is accessible in your browser"
    )

    def gather(s, have, log, on_dm_thread=None):
        picked = [
            {"id": r, "source": "dm"}
            for r in ("SlowReel1", "PhotoPost1")
            if r not in have
        ]
        return {"picked": picked, "followed": []}

    def prepare(item, s, transcribe):
        if item["id"] == "PhotoPost1":
            return "download failed: ERROR: There is no video in this post"
        return throttled

    def run_once():
        lines = []
        pipeline.collect(
            settings,
            store,
            lines.append,
            prepare=prepare,
            gather=gather,
            transcribe=lambda p: "",
            sleep=lambda s: None,
        )
        return lines

    lines = run_once()
    # A photo post is skipped for good; a throttled reel is tried again.
    assert store.unseen(["PhotoPost1"]) == []
    assert store.unseen(["SlowReel1"]) == ["SlowReel1"]
    assert any("will retry next run (1/3)" in ln for ln in lines)
    assert pipeline.read_status(settings)["collected"] == 0
    run_once()
    assert store.unseen(["SlowReel1"]) == ["SlowReel1"]
    # The third failure gives up, so one bad reel cannot block every run.
    lines = run_once()
    assert store.unseen(["SlowReel1"]) == []
    assert any("skipped:" in ln and "SlowReel1" in ln for ln in lines)
    assert json.loads(store.get_meta("download_retries")) == {}


def test_collect_stop_records_needs_you(settings, store):
    from openjarvis.igdigest.collector import Stop

    def gather(*a, **k):
        raise Stop("security check at https://www.instagram.com/challenge/")

    code = pipeline.collect(
        settings,
        store,
        lambda m: None,
        gather=gather,
        transcribe=lambda p: "",
        sleep=lambda s: None,
    )
    assert code == pipeline.EXIT_NEEDS_YOU
    st = pipeline.read_status(settings)
    assert st["login"] == "needs you" and "challenge" in st["message"]


def test_run_lock_prevents_overlap(settings):
    with pipeline.run_lock(settings):
        try:
            with pipeline.run_lock(settings):
                raise AssertionError("second lock should fail")
        except pipeline.Busy:
            pass
    assert not (settings.root / "run.lock").exists()


class TranslatingJudge(ScriptedJudge):
    def __init__(self, settings, verdicts, fail=False):
        super().__init__(settings, verdicts)
        self.fail = fail
        self.asked = []

    def translate(self, reels):
        self.asked.append([r["id"] for r in reels])
        if self.fail:
            raise RuntimeError("no network")
        return {r["id"]: f"中文 {r['id']}" for r in reels} | {"Stranger1": "x"}


def test_judge_step_backfills_chinese_takeaways(settings, store):
    store.add_items([make_item("OldEng001", "Gold")])
    make_pending(settings, "NewEng001")
    judge = TranslatingJudge(settings, {"NewEng001": "Silver"})
    lines = []
    pipeline.judge(settings, store, lines.append, judge_impl=judge)
    assert sorted(judge.asked[0]) == ["NewEng001", "OldEng001"]
    assert store.get("OldEng001")["takeaway_zh"] == "中文 OldEng001"
    assert store.get("NewEng001")["takeaway_zh"] == "中文 NewEng001"
    assert any("translated 2 of 2" in ln for ln in lines)

    # Nothing pending and nothing missing: the judge is not asked again.
    pipeline.judge(settings, store, lines.append, judge_impl=judge)
    assert len(judge.asked) == 1


def test_translation_failure_does_not_fail_the_run(settings, store):
    store.add_items([make_item("OldEng002", "Gold")])
    judge = TranslatingJudge(settings, {}, fail=True)
    lines = []
    assert (
        pipeline.judge(settings, store, lines.append, judge_impl=judge)
        == pipeline.EXIT_OK
    )
    assert store.get("OldEng002")["takeaway_zh"] is None
    assert any("translating takeaways failed" in ln for ln in lines)


def test_nothing_pending_still_purges_removed_reels_and_records_the_run(
    settings, store
):
    from datetime import datetime, timedelta

    store.add_items(
        [make_item("Removed01", thumbnail="Removed01.jpg"), make_item("Recent001")]
    )
    (settings.thumbs_dir / "Removed01.jpg").write_bytes(b"jpg")
    store.remove("Removed01")
    store.remove("Recent001")
    old = (datetime.now() - timedelta(days=store.undo_days + 1)).isoformat(
        timespec="seconds"
    )
    store._conn.execute(
        "UPDATE reels SET removed_at = ? WHERE id = ?", (old, "Removed01")
    )
    store._conn.commit()
    store.set_meta("last_run", "2026-11-28T09:02:58")
    lines = []
    code = pipeline.judge(
        settings, store, lines.append, judge_impl=ScriptedJudge(settings, {})
    )
    assert code == pipeline.EXIT_OK
    assert "nothing pending to judge" in lines
    # Past the undo window: deleted with its thumbnail. Inside it: kept.
    assert store.get("Removed01") is None
    assert not (settings.thumbs_dir / "Removed01.jpg").exists()
    assert store.get("Recent001")["removed_at"]
    assert any("deleted 1 removed reel" in ln for ln in lines)
    assert store.get_meta("last_run") > "2026-11-28T09:02:58"
    st = pipeline.read_status(settings)
    assert st["last_judge"] and st["judge"] == "scripted"


def test_judging_without_counting_attempts_keeps_the_reel_pending(settings, store):
    make_pending(settings, "PipeStuck", attempts=pipeline.MAX_ATTEMPTS - 1)
    code = pipeline.judge(
        settings,
        store,
        lambda m: None,
        judge_impl=ScriptedJudge(settings, {}),
        count_attempts=False,
    )
    assert code == pipeline.EXIT_OK
    assert store.unseen(["PipeStuck"]) == ["PipeStuck"]
    meta = json.loads((settings.pending_dir / "PipeStuck" / "meta.json").read_text())
    assert meta["attempts"] == pipeline.MAX_ATTEMPTS - 1
