"""Scheduled checks: due dates, the idle pause, the unwatched limit and DMs."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from openjarvis.igdigest import pipeline, schedule
from openjarvis.igdigest.judge import BaseJudge, JudgeOutput, finalise

from .conftest import make_item, make_pending

NOW = datetime(2026, 11, 22, 9, 0, 0)


class Steps:
    """Fake collect and judge steps that record what they were given."""

    def __init__(self):
        self.collected = []
        self.judged = 0
        self.judge_options = []

    def collect(self, settings, store, log):
        self.collected.append(
            {"sources": list(settings.sources), "max_follows": settings.max_follows}
        )
        return pipeline.EXIT_OK

    def judge(self, settings, store, log, **options):
        self.judged += 1
        self.judge_options.append(options)
        return pipeline.EXIT_OK


def check(settings, store, now=NOW):
    steps, lines = Steps(), []
    code = pipeline.scheduled(
        settings,
        store,
        lines.append,
        collect_step=steps.collect,
        judge_step=steps.judge,
        now=now,
    )
    assert code == pipeline.EXIT_OK
    return steps, lines


def watched(rid, when, verdict="Silver"):
    return make_item(rid, verdict, collected_at="2026-11-01T09:00:00", watched_at=when)


def unwatched(n, verdict="Silver", prefix="Wait"):
    return [
        make_item(f"{prefix}{i:04d}", verdict, collected_at="2026-11-01T09:00:00")
        for i in range(n)
    ]


def test_not_due_does_nothing_and_continues_from_last_run(settings, store):
    store.add_items([watched("Watch0001", "2026-11-21T20:00:00")])
    store.set_meta("last_run", "2026-11-21T09:10:00")
    steps, lines = check(settings, store)
    assert steps.collected == [] and steps.judged == 0
    assert "next collection on 2026-11-24" in lines[-1]
    st = pipeline.read_status(settings)["schedule"]
    assert st["mode"] == "wait" and st["next_run"] == "2026-11-24"


def test_due_and_active_collects_everything(settings, store):
    store.add_items([watched("Watch0001", "2026-11-21T20:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps, _ = check(settings, store)
    assert steps.collected == [
        {"sources": list(settings.sources), "max_follows": settings.max_follows}
    ]
    assert steps.judged == 1
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-25"


def test_idle_pause_collects_dms_only(settings, store):
    store.add_items([watched("Watch0001", "2026-11-19T10:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps, lines = check(settings, store)
    assert steps.collected == [{"sources": ["dm"], "max_follows": 0}]
    assert steps.judged == 1
    assert "no reel marked watched for 2 days" in lines[0]
    assert store.get_meta(schedule.PAUSED_SINCE)
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-25"


def test_idle_pause_is_recorded_on_days_that_are_not_due(settings, store):
    store.add_items([watched("Watch0001", "2026-11-19T10:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-24")
    steps, _ = check(settings, store)
    assert steps.collected == []
    assert store.get_meta(schedule.PAUSED_SINCE)


def test_watch_after_pause_restarts_the_cycle_at_the_next_check(settings, store):
    store.add_items([watched("Watch0001", "2026-11-19T10:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-24")
    check(settings, store)  # 22 Nov: idle, pause recorded, not due
    store.mark_watched("Watch0001")  # watched again now
    later = datetime.now().replace(microsecond=0)
    steps, lines = check(settings, store, now=later)
    assert steps.collected[0]["sources"] == list(settings.sources)
    assert "restarting" in lines[0]
    assert store.get_meta(schedule.PAUSED_SINCE) == ""
    nxt = later.date() + timedelta(days=settings.interval_days)
    assert store.get_meta(schedule.NEXT_DUE) == nxt.isoformat()


def test_regular_watching_never_restarts_the_cycle(settings, store):
    store.add_items([watched("Watch0001", "2026-11-21T20:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-24")
    steps, _ = check(settings, store)
    assert steps.collected == []
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-24"


def test_unwatched_limit_counts_gold_and_silver_only(settings, store):
    store.add_items([watched("Watch0001", "2026-11-21T20:00:00")])
    store.add_items(unwatched(40, "Bronze", prefix="Bron"))
    store.add_items(unwatched(settings.max_unwatched - 1))
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps, _ = check(settings, store)
    assert steps.collected[0]["sources"] == list(settings.sources)

    store.add_items([make_item("GoldWait01", "Gold")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps, lines = check(settings, store)
    assert steps.collected == [{"sources": ["dm"], "max_follows": 0}]
    assert f"limit {settings.max_unwatched}" in lines[0]


def test_restart_still_respects_the_unwatched_limit(settings, store):
    store.add_items([watched("Watch0001", "2026-11-19T10:00:00")])
    store.add_items(unwatched(settings.max_unwatched))
    store.set_meta(schedule.PAUSED_SINCE, "2026-11-21T09:00:00")
    store.set_meta(schedule.NEXT_DUE, "2026-11-24")
    store.mark_watched("Watch0001")
    steps, _ = check(settings, store, now=datetime.now().replace(microsecond=0))
    assert steps.collected == [{"sources": ["dm"], "max_follows": 0}]
    assert store.get_meta(schedule.PAUSED_SINCE) == ""


def test_without_the_dm_source_a_paused_check_only_judges(settings, store):
    settings.sources = ["saved", "following", "reels"]
    store.add_items([watched("Watch0001", "2026-11-19T10:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps, _ = check(settings, store)
    assert steps.collected == [] and steps.judged == 1


def test_never_watched_counts_from_the_oldest_reel(settings, store):
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps, _ = check(settings, store)
    assert steps.collected[0]["sources"] == list(settings.sources)

    store.add_items(unwatched(1))
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps, _ = check(settings, store)
    assert steps.collected == [{"sources": ["dm"], "max_follows": 0}]


def test_rules_can_be_turned_off(settings, store):
    settings.idle_days = 0
    settings.max_unwatched = 0
    store.add_items(unwatched(50))
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps, _ = check(settings, store)
    assert steps.collected[0]["sources"] == list(settings.sources)


def test_plan_does_not_change_anything(settings, store):
    store.add_items([watched("Watch0001", "2026-11-19T10:00:00")])
    p = schedule.plan(settings, store, NOW)
    assert p.paused == ["idle"] and p.mode == "dm"
    assert store.get_meta(schedule.PAUSED_SINCE) == ""
    assert store.get_meta(schedule.NEXT_DUE) == ""


def test_manual_daily_ignores_the_schedule(settings, store, monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, "collect", lambda s, st, log: calls.append(1) or 0)
    monkeypatch.setattr(pipeline, "judge", lambda s, st, log: 0)
    store.add_items([watched("Watch0001", "2026-11-01T10:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2099-01-01")
    assert pipeline.run("daily", settings, echo=False) == pipeline.EXIT_OK
    assert calls == [1]
    assert pipeline.run("daily", settings, echo=False, scheduled_check=True) == 0
    assert calls == [1]


def test_parse_time_handles_utc_and_bad_values():
    assert schedule.parse_time("") is None
    assert schedule.parse_time("not a time") is None
    assert schedule.parse_time("2026-11-20T10:00:00Z").tzinfo is None


class FailingSteps(Steps):
    """Steps whose collect or judge step fails with the given exit codes."""

    def __init__(self, collect_code=pipeline.EXIT_OK, judge_code=pipeline.EXIT_OK):
        super().__init__()
        self.collect_code = collect_code
        self.judge_code = judge_code

    def collect(self, settings, store, log):
        super().collect(settings, store, log)
        return self.collect_code

    def judge(self, settings, store, log, **options):
        super().judge(settings, store, log, **options)
        return self.judge_code


def run_check(settings, store, steps, now=NOW):
    lines = []
    code = pipeline.scheduled(
        settings,
        store,
        lines.append,
        collect_step=steps.collect,
        judge_step=steps.judge,
        now=now,
    )
    return code, lines


@pytest.mark.parametrize("failure", [pipeline.EXIT_FAILED, pipeline.EXIT_NEEDS_YOU])
def test_failed_collection_is_tried_again_at_the_next_check(settings, store, failure):
    store.add_items([watched("Watch0001", "2026-11-21T20:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    code, lines = run_check(settings, store, FailingSteps(collect_code=failure))
    assert code == failure
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-22"
    assert any("next daily check tries again" in ln for ln in lines)
    st = pipeline.read_status(settings)["schedule"]
    assert st["next_run"] == "2026-11-22"

    steps = FailingSteps()
    code, _ = run_check(settings, store, steps, now=NOW + timedelta(days=1))
    assert code == pipeline.EXIT_OK
    assert steps.collected and steps.judged == 1
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-26"


def test_failed_dm_only_collection_is_tried_again(settings, store):
    store.add_items([watched("Watch0001", "2026-11-19T10:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    steps = FailingSteps(collect_code=pipeline.EXIT_FAILED)
    run_check(settings, store, steps)
    assert steps.collected == [{"sources": ["dm"], "max_follows": 0}]
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-22"


def test_failed_judging_is_tried_again_without_collecting_again(settings, store):
    store.add_items([watched("Watch0001", "2026-11-21T20:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    make_pending(settings, "LeftOver01")
    code, _ = run_check(settings, store, FailingSteps(judge_code=pipeline.EXIT_FAILED))
    assert code == pipeline.EXIT_FAILED
    # The collection itself worked, so the cycle moves on.
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-25"

    steps = FailingSteps()
    code, lines = run_check(settings, store, steps, now=NOW + timedelta(days=1))
    assert code == pipeline.EXIT_OK
    assert steps.collected == [] and steps.judged == 1
    assert steps.judge_options == [{"count_attempts": False}]
    assert any("1 reel left from an earlier run" in ln for ln in lines)
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-25"


def test_not_due_with_judged_folders_only_does_not_judge(settings, store):
    store.add_items([watched("Watch0001", "2026-11-21T20:00:00")])
    store.set_meta(schedule.NEXT_DUE, "2026-11-24")
    make_pending(settings, "Watch0001")  # already in the collection
    steps, _ = check(settings, store)
    assert steps.judged == 0


class OfflineJudge(BaseJudge):
    """A judge whose backend is down: every judging call raises."""

    name = "offline"

    def judge(self, reels, profile, recent_titles=()):
        raise RuntimeError("usage limit reached")

    def learn(self, profile, ratings):
        return []


def test_daily_retries_do_not_use_up_the_judging_attempts(settings, store):
    settings.idle_days = 0
    settings.max_unwatched = 0
    store.set_meta(schedule.NEXT_DUE, "2026-11-22")
    make_pending(settings, "NewReel01")
    offline = OfflineJudge(settings)
    retries = []

    def judge_step(s, st, log, **kw):
        retries.append(kw)
        return pipeline.judge(s, st, log, judge_impl=offline, **kw)

    def check_on(day):
        return pipeline.scheduled(
            settings,
            store,
            lambda m: None,
            collect_step=lambda s, st, log: pipeline.EXIT_OK,
            judge_step=judge_step,
            now=datetime(2026, 11, day, 9, 0, 0),
        )

    def attempts():
        meta = settings.pending_dir / "NewReel01" / "meta.json"
        return json.loads(meta.read_text(encoding="utf-8")).get("attempts", 0)

    # Due on 22, 25 and 28 Nov; the checks in between only retry judging.
    for day in range(22, 28):
        assert check_on(day) == pipeline.EXIT_FAILED
        assert store.unseen(["NewReel01"]) == ["NewReel01"]
    assert len(retries) == 6
    assert attempts() == 2
    # The third due check uses up the last attempt, as before daily retries.
    check_on(28)
    assert store.unseen(["NewReel01"]) == []
    assert not (settings.pending_dir / "NewReel01").exists()


def test_a_daily_retry_that_works_judges_the_reel(settings, store):
    settings.idle_days = 0
    settings.max_unwatched = 0
    store.set_meta(schedule.NEXT_DUE, "2026-11-25")
    make_pending(settings, "NewReel01", attempts=pipeline.MAX_ATTEMPTS - 1)

    class Working(OfflineJudge):
        def judge(self, reels, profile, recent_titles=()):
            items = [
                finalise(
                    {"id": r.id, "verdict": "Silver", "title": "T", "takeaway": "A."},
                    r,
                    self.settings.thumbs_dir,
                )
                for r in reels
            ]
            return JudgeOutput(items=items)

    working = Working(settings)
    code = pipeline.scheduled(
        settings,
        store,
        lambda m: None,
        collect_step=lambda s, st, log: pipeline.EXIT_OK,
        judge_step=lambda s, st, log, **kw: pipeline.judge(
            s, st, log, judge_impl=working, **kw
        ),
        now=NOW,
    )
    assert code == pipeline.EXIT_OK
    assert store.get("NewReel01")["verdict"] == "Silver"
    assert store.get_meta(schedule.NEXT_DUE) == "2026-11-25"
