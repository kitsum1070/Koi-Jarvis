"""Tests for AgentScheduler tick scheduling."""

from __future__ import annotations

import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def manager():
    from openjarvis.agents.manager import AgentManager

    with tempfile.TemporaryDirectory() as tmpdir:
        mgr = AgentManager(db_path=str(Path(tmpdir) / "agents.db"))
        yield mgr
        mgr.close()


class TestSchedulerBasic:
    def test_create_scheduler(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        executor = MagicMock()
        scheduler = AgentScheduler(manager=manager, executor=executor)
        assert scheduler is not None

    def test_register_agent_with_interval(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        executor = MagicMock()
        scheduler = AgentScheduler(manager=manager, executor=executor)

        agent = manager.create_agent(
            name="test",
            agent_type="monitor_operative",
            config={"schedule_type": "interval", "schedule_value": 60},
        )
        scheduler.register_agent(agent["id"])
        assert agent["id"] in scheduler.registered_agents

    def test_register_agent_with_cron(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        executor = MagicMock()
        scheduler = AgentScheduler(manager=manager, executor=executor)

        agent = manager.create_agent(
            name="test",
            agent_type="monitor_operative",
            config={"schedule_type": "cron", "schedule_value": "0 9 * * *"},
        )
        scheduler.register_agent(agent["id"])
        assert agent["id"] in scheduler.registered_agents

    def test_cron_uses_agent_timezone(self, manager, monkeypatch):
        from openjarvis.agents import scheduler as scheduler_module
        from openjarvis.agents.scheduler import AgentScheduler

        fixed_now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc).timestamp()
        monkeypatch.setattr(scheduler_module.time, "time", lambda: fixed_now)
        scheduler = AgentScheduler(manager=manager, executor=MagicMock())
        agent = manager.create_agent(
            name="timezone-agent",
            config={
                "schedule_type": "cron",
                "schedule_value": "0 5 * * *",
                "timezone": "America/Los_Angeles",
            },
        )

        scheduler.register_agent(agent["id"])

        expected = datetime(2026, 1, 15, 13, 0, tzinfo=timezone.utc).timestamp()
        assert scheduler._agents[agent["id"]]["next_fire"] == expected
        assert scheduler._agents[agent["id"]]["timezone"] == "America/Los_Angeles"

    def test_missing_croniter_fails_loudly(self, monkeypatch):
        import builtins

        from openjarvis.agents.scheduler import _next_cron_fire

        real_import = builtins.__import__

        def without_croniter(name, *args, **kwargs):
            if name == "croniter":
                raise ImportError("blocked for test")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", without_croniter)
        with pytest.raises(RuntimeError, match="croniter is required"):
            _next_cron_fire("0 5 * * *", now=0)

    def test_deregister_agent(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        executor = MagicMock()
        scheduler = AgentScheduler(manager=manager, executor=executor)

        agent = manager.create_agent(
            name="test",
            agent_type="monitor_operative",
            config={"schedule_type": "interval", "schedule_value": 60},
        )
        scheduler.register_agent(agent["id"])
        scheduler.deregister_agent(agent["id"])
        assert agent["id"] not in scheduler.registered_agents

    def test_manual_schedule_not_auto_registered(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        executor = MagicMock()
        scheduler = AgentScheduler(manager=manager, executor=executor)

        agent = manager.create_agent(
            name="test",
            agent_type="monitor_operative",
            config={"schedule_type": "manual"},
        )
        scheduler.register_agent(agent["id"])
        # Manual agents are registered but never auto-fired
        assert agent["id"] in scheduler.registered_agents

    def test_start_stop(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        executor = MagicMock()
        scheduler = AgentScheduler(manager=manager, executor=executor)
        scheduler.start()
        assert scheduler.is_running
        scheduler.stop()
        assert not scheduler.is_running

    def test_tick_fires_executor(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        executor = MagicMock()
        scheduler = AgentScheduler(
            manager=manager, executor=executor, tick_interval=0.1
        )

        agent = manager.create_agent(
            name="test",
            agent_type="monitor_operative",
            config={"schedule_type": "interval", "schedule_value": 0},
        )
        scheduler.register_agent(agent["id"])
        scheduler.start()
        time.sleep(0.5)
        scheduler.stop()

        assert executor.execute_tick.call_count >= 1
        executor.execute_tick.assert_called_with(agent["id"])

    def test_two_phase_stop_retains_and_drains_active_worker(self, manager):
        """Shutdown quiesces later ticks and can wait again after cancellation."""

        from openjarvis.agents.scheduler import AgentScheduler

        started = threading.Event()
        release = threading.Event()
        calls: list[str] = []

        class _BlockingExecutor:
            def execute_tick(self, agent_id):
                calls.append(agent_id)
                started.set()
                release.wait(timeout=2)

        scheduler = AgentScheduler(
            manager=manager,
            executor=_BlockingExecutor(),
            tick_interval=0.01,
        )
        agents = [
            manager.create_agent(
                name=f"test-{index}",
                agent_type="monitor_operative",
                config={"schedule_type": "interval", "schedule_value": 0},
            )
            for index in range(2)
        ]
        for agent in agents:
            scheduler.register_agent(agent["id"])

        scheduler.start()
        assert started.wait(timeout=1)
        scheduler.request_stop()
        assert scheduler.wait_stopped(timeout=0.01) is False
        assert scheduler._thread is not None

        release.set()
        assert scheduler.wait_stopped(timeout=1) is True
        assert scheduler._thread is None
        assert calls == [agents[0]["id"]]

    def test_skips_paused_agents(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        executor = MagicMock()
        scheduler = AgentScheduler(
            manager=manager, executor=executor, tick_interval=0.1
        )

        agent = manager.create_agent(
            name="test",
            agent_type="monitor_operative",
            config={"schedule_type": "interval", "schedule_value": 0},
        )
        manager.pause_agent(agent["id"])
        scheduler.register_agent(agent["id"])
        scheduler.start()
        time.sleep(0.3)
        scheduler.stop()

        executor.execute_tick.assert_not_called()


class TestSync:
    """Registering the saved agents, at start-up and while running."""

    @pytest.fixture
    def scheduler(self, manager):
        from openjarvis.agents.scheduler import AgentScheduler

        return AgentScheduler(manager=manager, executor=MagicMock())

    @staticmethod
    def _add(manager, **config) -> str:
        return manager.create_agent(name="A", config=config)["id"]

    @pytest.mark.parametrize("status", ["error", "needs_attention", "paused"])
    def test_a_failed_or_paused_agent_keeps_its_schedule(
        self, manager, scheduler, status
    ):
        agent = self._add(manager, schedule_type="interval", schedule_value="60")
        manager.update_agent(agent, status=status)
        scheduler.sync()
        assert agent in scheduler.registered_agents

    @pytest.mark.parametrize(
        "broken",
        [
            {"schedule_type": "cron", "schedule_value": "9am every day"},
            {"schedule_type": "cron", "schedule_value": "0 9 * * *", "timezone": 5},
            {"schedule_type": "interval", "schedule_value": "often"},
            {"schedule_type": "sometimes"},
        ],
    )
    def test_one_unreadable_schedule_does_not_stop_the_others(
        self, manager, scheduler, caplog, broken
    ):
        before = self._add(manager, schedule_type="interval", schedule_value=20)
        bad = self._add(manager, **broken)
        after = self._add(manager, schedule_type="cron", schedule_value="0 9 * * *")
        with caplog.at_level("WARNING"):
            scheduler.sync()
            scheduler.sync()
        assert scheduler.registered_agents == {before, after}
        assert [bad in record.getMessage() for record in caplog.records] == [True]

        manager.update_agent(
            bad, config={"schedule_type": "interval", "schedule_value": 20}
        )
        scheduler.sync()
        assert bad in scheduler.registered_agents

    def test_changes_from_another_process_are_picked_up(self, manager, scheduler):
        agent = self._add(manager, schedule_type="manual")
        scheduler.sync()
        assert scheduler.registered_agents == set()

        config = {"schedule_type": "interval", "schedule_value": 600}
        manager.update_agent(agent, config=config)
        scheduler.sync()
        due = scheduler._agents[agent]["next_fire"]
        assert due == pytest.approx(time.time() + 600, abs=30)

        scheduler.sync()
        assert scheduler._agents[agent]["next_fire"] == due

        manager.delete_agent(agent)
        scheduler.sync()
        assert scheduler.registered_agents == set()

    def test_an_unreadable_store_does_not_raise(self, manager, scheduler, monkeypatch):
        agent = self._add(manager, schedule_type="interval", schedule_value=60)
        scheduler.sync()
        monkeypatch.setattr(manager, "list_agents", MagicMock(side_effect=OSError))
        scheduler.sync()
        assert agent in scheduler.registered_agents


class TestAcrossRestarts:
    """What a schedule counts from when Jarvis was closed in between."""

    HOUR = 3600.0

    @pytest.fixture
    def clock(self, monkeypatch):
        from openjarvis.agents import manager as manager_module
        from openjarvis.agents import scheduler as scheduler_module

        now = [datetime(2026, 12, 21, 8, 0).timestamp()]
        for module in (manager_module, scheduler_module):
            fake = MagicMock(wraps=time, time=lambda: now[0])
            monkeypatch.setattr(module, "time", fake)
        return now

    @staticmethod
    def _start(manager):
        from openjarvis.agents.scheduler import AgentScheduler

        scheduler = AgentScheduler(manager=manager, executor=MagicMock())
        scheduler.sync()
        return scheduler

    @staticmethod
    def _runs(scheduler) -> int:
        scheduler._check_due_agents()
        return scheduler._executor.execute_tick.call_count

    def _agent(self, manager, kind, value) -> str:
        config = {"schedule_type": kind, "schedule_value": value}
        return manager.create_agent(name="A", config=config)["id"]

    def test_an_interval_longer_than_the_pc_is_on_comes_round(self, manager, clock):
        self._agent(manager, "interval", 12 * self.HOUR)
        assert self._runs(self._start(manager)) == 0
        clock[0] += 14 * self.HOUR  # closed for most of it
        scheduler = self._start(manager)
        assert self._runs(scheduler) == 0  # not in the first moments
        clock[0] += 60
        assert self._runs(scheduler) == 1
        assert self._runs(scheduler) == 1
        ran = clock[0]

        clock[0] += 5 * self.HOUR
        scheduler = self._start(manager)
        (info,) = scheduler._agents.values()
        assert info["next_fire"] == ran + 12 * self.HOUR

    def test_a_daily_time_missed_for_days_runs_once(self, manager, clock):
        agent = self._agent(manager, "cron", "0 9 * * *")
        clock[0] += 3 * 24 * self.HOUR + 2 * self.HOUR  # 10:00, three days on
        scheduler = self._start(manager)
        clock[0] += 60
        assert self._runs(scheduler) == 1
        clock[0] += self.HOUR
        assert self._runs(scheduler) == 1
        assert self._runs(self._start(manager)) == 0
        next_day = datetime(2026, 12, 25, 9, 0).timestamp()
        assert scheduler._agents[agent]["next_fire"] == next_day

    def test_an_agent_from_before_this_counts_from_its_last_run(self, manager, clock):
        agent = self._agent(manager, "cron", "0 9 * * *")
        clock[0] += 2 * self.HOUR
        manager.update_agent(agent, total_runs_increment=1)  # today, at 10:00
        clock[0] += self.HOUR
        scheduler = self._start(manager)
        clock[0] += 60
        assert self._runs(scheduler) == 0

    def test_a_schedule_set_late_does_not_run_for_earlier_times(self, manager, clock):
        agent = self._agent(manager, "manual", "")
        clock[0] += 2 * self.HOUR
        config = {"schedule_type": "cron", "schedule_value": "0 9 * * *"}
        manager.update_agent(agent, config=config)
        self._start(manager).register_agent(agent)
        clock[0] += 60
        scheduler = self._start(manager)
        clock[0] += 60
        assert self._runs(scheduler) == 0

    def test_a_paused_agent_does_not_catch_up_until_resumed(self, manager, clock):
        agent = self._agent(manager, "interval", 2 * self.HOUR)
        manager.pause_agent(agent)
        clock[0] += 9 * self.HOUR
        scheduler = self._start(manager)
        clock[0] += 60
        assert self._runs(scheduler) == 0
        manager.resume_agent(agent)
        assert self._runs(scheduler) == 1

    def test_a_clock_set_back_does_not_hold_up_the_schedule(self, manager, clock):
        agent = self._agent(manager, "interval", self.HOUR)
        manager.mark_scheduled(agent, clock[0] + 1000 * self.HOUR)
        scheduler = self._start(manager)
        assert scheduler._agents[agent]["next_fire"] == clock[0] + self.HOUR
