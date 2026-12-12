"""Tests for running the scheduler in a process: leases, claims, restarts."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from openjarvis.core.config import JarvisConfig
from openjarvis.operators.loader import load_operator
from openjarvis.operators.manager import OperatorManager
from openjarvis.operators.types import OperatorManifest
from openjarvis.scheduler import timezones
from openjarvis.scheduler.scheduler import ScheduledTask, TaskScheduler
from openjarvis.scheduler.service import SchedulerService, start_serve_scheduler
from openjarvis.scheduler.store import SchedulerStore


class Clock:
    """Mutable clock injected into schedulers."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now = self.now + timedelta(**kwargs)


START = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def db(tmp_path):
    return tmp_path / "scheduler.db"


def _system():
    system = MagicMock()
    system.ask = MagicMock(return_value={"content": "ok"})
    return system


def _due_task(store, task_id="t1", **overrides):
    task = ScheduledTask(
        id=task_id,
        prompt="do it",
        schedule_type="interval",
        schedule_value="3600",
        next_run=(START - timedelta(hours=10)).isoformat(),
    )
    for key, value in overrides.items():
        setattr(task, key, value)
    store.save_task(task.to_dict())
    return task


# ---------------------------------------------------------------------------
# Leases and claims
# ---------------------------------------------------------------------------


class TestLease:
    def test_only_one_process_executes(self, db):
        clock = Clock(START)
        store_a, store_b = SchedulerStore(db), SchedulerStore(db)
        sys_a, sys_b = _system(), _system()
        a = TaskScheduler(store_a, sys_a, clock=clock, owner="a", lease_ttl=60)
        b = TaskScheduler(store_b, sys_b, clock=clock, owner="b", lease_ttl=60)
        _due_task(store_a)

        assert a.run_pending() == 1
        _due_task(store_a)  # due again; the standby must still not run it
        assert b.run_pending() == 0
        assert sys_a.ask.call_count == 1
        assert sys_b.ask.call_count == 0
        assert b.lease_holder() == "a"
        assert a.holds_lease and not b.holds_lease
        store_a.close()
        store_b.close()

    def test_standby_takes_over_after_expiry(self, db):
        clock = Clock(START)
        store_a, store_b = SchedulerStore(db), SchedulerStore(db)
        a = TaskScheduler(store_a, _system(), clock=clock, owner="a", lease_ttl=60)
        b = TaskScheduler(store_b, _system(), clock=clock, owner="b", lease_ttl=60)

        assert a.renew_lease()
        assert not b.renew_lease()
        clock.advance(seconds=30)
        assert a.renew_lease()  # renewal extends the lease
        clock.advance(seconds=45)
        assert not b.renew_lease()
        clock.advance(seconds=20)  # a stopped renewing: lease expired
        assert b.renew_lease()
        assert b.lease_holder() == "b"
        store_a.close()
        store_b.close()

    def test_stop_releases_lease(self, db):
        clock = Clock(START)
        store_a, store_b = SchedulerStore(db), SchedulerStore(db)
        a = TaskScheduler(store_a, _system(), clock=clock, owner="a", poll_interval=60)
        b = TaskScheduler(store_b, _system(), clock=clock, owner="b")
        a.start()
        assert a.holds_lease
        a.stop()
        assert b.renew_lease()
        store_a.close()
        store_b.close()

    def test_claim_is_atomic(self, db):
        store = SchedulerStore(db)
        task = _due_task(store)
        assert store.claim_task(task.id, task.next_run, START.isoformat())
        assert not store.claim_task(task.id, task.next_run, START.isoformat())
        store.close()


# ---------------------------------------------------------------------------
# Restarts and missed runs
# ---------------------------------------------------------------------------


class TestMissedRuns:
    def test_missed_interval_runs_once(self, db):
        clock = Clock(START)
        store = SchedulerStore(db)
        system = _system()
        sched = TaskScheduler(store, system, clock=clock)
        _due_task(store)  # ten hourly occurrences missed

        assert sched.run_pending() == 1
        assert sched.run_pending() == 0
        assert system.ask.call_count == 1
        next_run = datetime.fromisoformat(store.get_task("t1")["next_run"])
        assert next_run == START + timedelta(hours=1)
        store.close()

    def test_missed_cron_runs_once_in_its_zone(self, db):
        clock = Clock(START)  # 12:00 UTC = 12:00 London in November
        store = SchedulerStore(db)
        system = _system()
        sched = TaskScheduler(store, system, clock=clock)
        _due_task(
            store,
            schedule_type="cron",
            schedule_value="0 9 * * *",
            next_run=(START - timedelta(days=3)).isoformat(),
            metadata={"timezone": "Asia/Tokyo"},
        )
        assert sched.run_pending() == 1
        assert system.ask.call_count == 1
        # Next 09:00 Tokyo after 21:00 Tokyo on the 18th is 00:00 UTC on the 19th.
        assert store.get_task("t1")["next_run"] == "2026-11-19T00:00:00+00:00"
        store.close()

    def test_activation_persists_across_restart(self, db):
        clock = Clock(START)
        store = SchedulerStore(db)
        sched = TaskScheduler(store, None, clock=clock)
        system = SimpleNamespace(scheduler=sched, config=JarvisConfig())
        mgr = OperatorManager(system, default_timezone="UTC")
        mgr.register(
            OperatorManifest(
                id="op",
                name="Op",
                schedule_type="interval",
                schedule_value="600",
                required_capabilities=["memory:*"],
            )
        )
        mgr.activate("op")
        store.close()

        # "Restart" 2 hours later with a fresh store and scheduler.
        clock.advance(hours=2)
        store2 = SchedulerStore(db)
        sched2 = TaskScheduler(store2, None, clock=clock)
        task = sched2.get_task("operator:op")
        assert task is not None and task.status == "active"
        assert len(sched2.list_tasks()) == 1
        assert sched2.run_pending() == 1  # dry run without a system, once
        assert sched2.run_pending() == 0
        store2.close()


# ---------------------------------------------------------------------------
# Operators: activation, time zones
# ---------------------------------------------------------------------------


class TestOperatorActivation:
    def _mgr(self, db, clock, tz="Europe/London"):
        store = SchedulerStore(db)
        sched = TaskScheduler(store, None, clock=clock)
        system = SimpleNamespace(scheduler=sched, config=JarvisConfig())
        return OperatorManager(system, default_timezone=tz), sched, store

    def test_cron_uses_default_timezone(self, db):
        clock = Clock(datetime(2026, 7, 1, 6, 0, tzinfo=timezone.utc))
        mgr, sched, store = self._mgr(db, clock)
        mgr.register(
            OperatorManifest(
                id="daily",
                name="Daily",
                schedule_type="cron",
                schedule_value="0 9 * * *",
            )
        )
        mgr.activate("daily")
        task = sched.get_task("operator:daily")
        assert task.metadata["timezone"] == "Europe/London"
        # 09:00 BST is 08:00 UTC.
        assert task.next_run == "2026-07-01T08:00:00+00:00"
        assert [t.id for t in sched.list_tasks()] == ["operator:daily"]
        store.close()

    def test_manifest_timezone_overrides_default(self, db):
        clock = Clock(START)
        mgr, sched, store = self._mgr(db, clock)
        mgr.register(
            OperatorManifest(
                id="ny",
                name="NY",
                schedule_type="cron",
                schedule_value="0 9 * * *",
                schedule_timezone="America/New_York",
            )
        )
        mgr.activate("ny")
        assert sched.get_task("operator:ny").metadata["timezone"] == "America/New_York"
        store.close()

    def test_reactivation_refreshes_without_rescheduling(self, db):
        clock = Clock(START)
        mgr, sched, store = self._mgr(db, clock)
        manifest = OperatorManifest(
            id="r", name="R", schedule_value="600", system_prompt="v1"
        )
        mgr.register(manifest)
        mgr.activate("r")
        first = sched.get_task("operator:r").next_run

        clock.advance(minutes=5)
        manifest.system_prompt = "v2"
        mgr.activate("r")
        task = sched.get_task("operator:r")
        assert task.metadata["system_prompt"] == "v2"
        assert task.next_run == first

        manifest.schedule_value = "60"
        mgr.activate("r")
        assert sched.get_task("operator:r").next_run != first
        assert len(sched.list_tasks()) == 1
        store.close()

    def test_loader_reads_and_validates_timezone(self, tmp_path):
        good = tmp_path / "good.toml"
        good.write_text(
            '[operator]\nid = "g"\n[operator.schedule]\ntype = "cron"\n'
            'value = "0 9 * * *"\ntimezone = "Europe/Paris"\n',
            encoding="utf-8",
        )
        assert load_operator(good).schedule_timezone == "Europe/Paris"
        bad = tmp_path / "bad.toml"
        bad.write_text(
            '[operator]\nid = "b"\n[operator.schedule]\ntimezone = "Mars/Base"\n',
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="unknown time zone"):
            load_operator(bad)

    def test_knowledge_curator_uses_real_tools(self):
        from openjarvis.operators.manager import BUILTIN_OPERATORS_DIR
        from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES

        manifest = load_operator(BUILTIN_OPERATORS_DIR / "knowledge_curator.toml")
        for name in ("kg_add_entity", "kg_add_relation", "kg_query"):
            assert name in manifest.tools
        # Every tool is a real, inventoried built-in.
        assert all(tool in DEFAULT_TOOL_CAPABILITIES for tool in manifest.tools)


class TestTimezones:
    def test_config_value_wins(self):
        config = JarvisConfig()
        config.operators.timezone = "Asia/Tokyo"
        assert timezones.default_operator_timezone(config) == "Asia/Tokyo"

    def test_windows_zone_mapped(self, monkeypatch):
        monkeypatch.delenv("TZ", raising=False)
        monkeypatch.setattr(
            timezones, "_windows_zone_name", lambda: "GMT Standard Time"
        )
        assert timezones.resolve_local_timezone() == "Europe/London"

    def test_unknown_zone_falls_back_to_utc(self, monkeypatch):
        monkeypatch.delenv("TZ", raising=False)
        monkeypatch.setattr(timezones, "_windows_zone_name", lambda: "Nowhere Time")
        assert timezones.resolve_local_timezone() == "UTC"

    def test_invalid_config_value_uses_local(self, monkeypatch):
        monkeypatch.setattr(timezones, "resolve_local_timezone", lambda: "Europe/Rome")
        config = JarvisConfig()
        config.operators.timezone = "Not/AZone"
        assert timezones.default_operator_timezone(config) == "Europe/Rome"


# ---------------------------------------------------------------------------
# Service, serve and CLI wiring
# ---------------------------------------------------------------------------


def _service_config(tmp_path):
    config = JarvisConfig()
    config.scheduler.db_path = str(tmp_path / "scheduler.db")
    config.scheduler.poll_interval = 3600
    config.telemetry.enabled = False
    config.operators.auto_activate = "system_monitor, missing_operator"
    config.operators.timezone = "Europe/London"
    return config


class TestSchedulerService:
    def test_start_wires_system_and_activates_operators(self, tmp_path):
        config = _service_config(tmp_path)
        system = SimpleNamespace(
            config=config,
            scheduler=None,
            scheduler_store=None,
            bus=None,
            operator_manager=None,
        )
        service = SchedulerService(system, label="test")
        try:
            assert service.start() is True
            sched = system.scheduler
            assert sched._system is system
            assert sched._thread is not None and sched._thread.is_alive()
            assert sched.owner.endswith(":test")
            assert service.activated_operators == ["system_monitor"]
            task = sched.get_task("operator:system_monitor")
            assert task.status == "active"
            assert task.metadata["timezone"] == "Europe/London"
        finally:
            service.stop()
        assert system.scheduler._thread is None
        assert not system.scheduler.holds_lease

    def test_builder_scheduler_gets_system(self, tmp_path):
        config = _service_config(tmp_path)
        store = SchedulerStore(config.scheduler.db_path)
        sched = TaskScheduler(store)
        system = SimpleNamespace(
            config=config, scheduler=sched, bus=None, operator_manager=None
        )
        service = SchedulerService(system, poll_interval=5)
        try:
            service.start()
            assert sched._system is system
            assert sched._poll_interval == 5
        finally:
            service.stop()
            store.close()

    def test_start_serve_scheduler(self, tmp_path):
        from openjarvis.core.events import EventBus

        config = _service_config(tmp_path)
        config.operators.auto_activate = ""
        service = start_serve_scheduler(
            config,
            bus=EventBus(),
            engine=MagicMock(),
            engine_key="fake",
            model="m",
        )
        try:
            assert service.scheduler._system.config is config
            assert service.scheduler.holds_lease
        finally:
            service.stop()


class TestSchedulerStartCommand:
    def test_wait_until_stopped_returns_when_set(self):
        from openjarvis.cli.scheduler_cmd import _wait_until_stopped

        event = threading.Event()
        threading.Timer(0.1, event.set).start()
        _wait_until_stopped(event, tick=0.05)
        assert event.is_set()

    def test_start_builds_real_system(self, tmp_path, monkeypatch):
        import openjarvis.cli.scheduler_cmd as cmd

        config = _service_config(tmp_path)
        config.operators.auto_activate = ""
        system = SimpleNamespace(
            config=config,
            scheduler=None,
            scheduler_store=None,
            bus=None,
            operator_manager=None,
            close=MagicMock(),
        )

        class FakeBuilder:
            def scheduler(self, enabled):
                return self

            def sessions(self, enabled):
                return self

            def build(self):
                return system

        monkeypatch.setattr("openjarvis.system.SystemBuilder", FakeBuilder)
        monkeypatch.setattr(cmd, "_install_stop_handlers", lambda event: None)
        seen = {}

        def fake_wait(event, tick=1.0):
            seen["running"] = system.scheduler._thread.is_alive()
            seen["has_system"] = system.scheduler._system is system

        monkeypatch.setattr(cmd, "_wait_until_stopped", fake_wait)

        result = CliRunner().invoke(cmd.scheduler, ["start", "--poll-interval", "30"])

        assert result.exit_code == 0, result.output
        assert seen == {"running": True, "has_system": True}
        assert "Scheduler running (poll every 30s)" in result.output
        system.close.assert_called_once()
