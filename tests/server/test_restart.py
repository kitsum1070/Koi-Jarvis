"""Restarting the server from the dashboard, without starting a real one."""

from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.agents.manager import AgentManager
from openjarvis.cli import daemon_cmd
from openjarvis.core.events import EventBus
from openjarvis.scheduler.scheduler import SCHEDULER_TASK_END, SCHEDULER_TASK_START
from openjarvis.server import restart as restart_module
from openjarvis.server.restart import Restarter, router
from openjarvis.server.work import (
    CHANGE,
    REPLY,
    SCHEDULED,
    WorkMiddleware,
    WorkTracker,
    running_agents,
)

URL = "/v1/server/restart"


def _until(condition, seconds: float = 5.0) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "It did not happen in time"
        time.sleep(0.01)


@pytest.fixture
def started(monkeypatch) -> list[tuple]:
    """The successors that were asked for."""
    calls: list[tuple] = []
    monkeypatch.setattr(
        daemon_cmd, "start_successor", lambda *given: calls.append(given)
    )
    monkeypatch.setattr(restart_module, "_CHECK_SECONDS", 0.01)
    monkeypatch.setattr(restart_module, "_managed_elsewhere", lambda: False)
    return calls


@pytest.fixture
def server() -> SimpleNamespace:
    return SimpleNamespace(
        should_exit=False, config=SimpleNamespace(timeout_graceful_shutdown=None)
    )


@pytest.fixture
def app(started, server) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.state.work = WorkTracker()
    app.state.restarter = Restarter(["--model", "small"], {"KEY": "as it was"})
    app.state.restarter.ready(server)
    return app


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


class TestRestart:
    def test_an_idle_server_starts_its_successor_and_stops(
        self, client, started, server
    ):
        assert client.post(URL, json={"when": "idle"}).status_code == 200
        _until(lambda: server.should_exit)

        assert started == [(["--model", "small"], {"KEY": "as it was"})]
        assert server.config.timeout_graceful_shutdown == 3
        assert client.get(URL).json()["restarting"] is True

    def test_waits_for_what_is_under_way(self, app, client, started, server):
        with app.state.work.doing(REPLY):
            shown = client.post(URL, json={"when": "idle"}).json()
            assert (shown["waiting"], shown["busy"]) == (True, [REPLY])
            time.sleep(0.1)
            assert not started
        _until(lambda: server.should_exit)
        assert len(started) == 1

    def test_now_does_not_wait_even_when_it_was_waiting(
        self, app, client, started, server
    ):
        with app.state.work.doing(REPLY):
            client.post(URL, json={"when": "idle"})
            shown = client.post(URL, json={"when": "now"}).json()
            assert (shown["waiting"], shown["restarting"]) == (False, True)
        time.sleep(0.1)
        assert len(started) == 1

    def test_a_cancelled_restart_does_not_happen(self, app, client, started):
        with app.state.work.doing(REPLY):
            client.post(URL, json={"when": "idle"})
            assert client.delete(URL).json()["waiting"] is False
        time.sleep(0.1)
        assert not started

    def test_asking_again_after_cancelling_waits_once(
        self, app, client, started, server
    ):
        with app.state.work.doing(REPLY):
            client.post(URL, json={"when": "idle"})
            client.delete(URL)
            client.post(URL, json={"when": "idle"})
        _until(lambda: server.should_exit)
        time.sleep(0.05)
        assert len(started) == 1

    def test_stays_up_when_the_next_start_would_fail_on_the_settings(
        self, client, started, server, monkeypatch, tmp_path
    ):
        config = tmp_path / "config.toml"
        config.write_text("[engine\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(config))

        answer = client.post(URL, json={"when": "now"})

        assert answer.status_code == 409
        assert "config.toml has a mistake" in answer.json()["detail"]
        assert not started and not server.should_exit

    @pytest.mark.parametrize("when", ["now", "idle"])
    def test_stays_up_when_the_successor_cannot_start(
        self, when, client, server, monkeypatch
    ):
        def fail(*_given):
            raise OSError("No room")

        monkeypatch.setattr(daemon_cmd, "start_successor", fail)

        answer = client.post(URL, json={"when": when})
        if when == "now":
            assert answer.status_code == 409
            assert "still running. No room" in answer.json()["detail"]
        else:
            _until(lambda: client.get(URL).json()["error"])
            shown = client.get(URL).json()
            assert "still running. No room" in shown["error"]
            assert shown["waiting"] is False
        assert not server.should_exit

    def test_not_offered_when_something_else_runs_the_server(
        self, client, started, monkeypatch
    ):
        monkeypatch.setattr(restart_module, "_managed_elsewhere", lambda: True)
        assert "service manager" in client.get(URL).json()["problem"]
        assert client.post(URL, json={"when": "now"}).status_code == 409
        assert not started

    def test_not_offered_without_serve(self, app, client):
        app.state.restarter = None
        assert client.get(URL).status_code == 409


class TestWork:
    def test_counts_changes_but_not_reads_or_the_restart_itself(self):
        tracker = WorkTracker()
        seen: dict[str, list[str]] = {}
        app = FastAPI()
        app.add_middleware(WorkMiddleware, tracker=tracker)

        @app.api_route("/{path:path}", methods=["GET", "POST"])
        def any_path(path: str) -> None:
            seen[path] = tracker.current()

        client = TestClient(app)
        for path in (
            "v1/chat/completions",
            "v1/managed-agents/a1/messages",
            "v1/connectors/gmail/sync",
            "v1/server/restart",
        ):
            client.post(f"/{path}")
        client.get("/v1/models")

        assert seen == {
            "v1/chat/completions": [REPLY],
            "v1/managed-agents/a1/messages": [REPLY],
            "v1/connectors/gmail/sync": [CHANGE],
            "v1/server/restart": [],
            "v1/models": [],
        }
        assert tracker.current() == []

    def test_knows_when_a_scheduled_task_runs(self):
        bus = EventBus()
        tracker = WorkTracker(bus)
        bus.publish(SCHEDULER_TASK_START, {"task_id": "t1"})
        assert tracker.current() == [SCHEDULED]
        bus.publish(SCHEDULER_TASK_END, {"task_id": "t1"})
        assert tracker.current() == []

    def test_names_the_agents_that_run(self, tmp_path):
        manager = AgentManager(str(tmp_path / "agents.db"))
        try:
            busy = manager.create_agent("Reader", agent_type="simple")
            manager.create_agent("Resting", agent_type="simple")
            manager.start_tick(busy["id"])
            assert running_agents(manager) == ["The agent Reader is running."]
        finally:
            manager.close()


class _Process:
    """A started server that never ran."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.killed = False

    def kill(self) -> None:
        self.killed = True


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(daemon_cmd, "_PID_FILE", tmp_path / "server.pid")
    monkeypatch.setattr(daemon_cmd, "_STATE_FILE", tmp_path / "server.json")
    monkeypatch.setattr(daemon_cmd, "_LOG_FILE", tmp_path / "server.log")
    monkeypatch.setattr(daemon_cmd, "DEFAULT_CONFIG_DIR", tmp_path)
    monkeypatch.delenv(daemon_cmd._LAUNCH_TOKEN_ENV, raising=False)
    return tmp_path


class TestHandover:
    def test_the_registration_passes_to_the_successor(self, state_dir, monkeypatch):
        spawned = {}

        def popen(command, **options):
            spawned.update(command=command, env=options["env"])
            # A live process of ours: the handover asks whether it is alive.
            return _Process(os.getppid())

        monkeypatch.setattr(daemon_cmd.subprocess, "Popen", popen)
        daemon_cmd.record_server_state(os.getpid(), "127.0.0.1", 8899)

        daemon_cmd.start_successor(["--model", "small"], {"KEY": "as it was"})

        state = daemon_cmd._read_state()
        assert (state["pid"], state["port"]) == (os.getppid(), 8899)
        assert state["ready"] is False
        assert spawned["command"][-7:] == [
            "serve",
            "--model",
            "small",
            "--host",
            "127.0.0.1",
            "--port",
            "8899",
        ]
        env = spawned["env"]
        assert env["KEY"] == "as it was"
        assert env[daemon_cmd._LAUNCH_TOKEN_ENV] == state["launch_token"]
        assert env[daemon_cmd._PREDECESSOR_ENV].startswith(f"{os.getpid()}:")
        # The old server stops now and must leave the new entry alone.
        daemon_cmd.clear_server_state(os.getpid())
        assert daemon_cmd._read_state() == state

        # Another start meanwhile sees it; the successor itself does not mind.
        assert daemon_cmd.other_server_starting() == os.getppid()
        monkeypatch.setenv(daemon_cmd._LAUNCH_TOKEN_ENV, state["launch_token"])
        assert daemon_cmd.other_server_starting() is None

    def test_the_registration_stays_when_nothing_starts(self, state_dir, monkeypatch):
        def fail(*_args, **_options):
            raise OSError("No room")

        monkeypatch.setattr(daemon_cmd.subprocess, "Popen", fail)
        daemon_cmd.record_server_state(os.getpid(), "127.0.0.1", 8899)
        before = daemon_cmd._read_state()
        with pytest.raises(OSError):
            daemon_cmd.start_successor([], {})
        assert daemon_cmd._read_state() == before

    def test_a_running_server_does_not_count_as_starting(self, state_dir):
        assert daemon_cmd.other_server_starting() is None
        daemon_cmd.record_server_state(os.getpid(), "127.0.0.1", 8899)
        assert daemon_cmd.other_server_starting() is None


class TestWaiting:
    @pytest.fixture
    def sleeper(self):
        import subprocess
        import sys

        process = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"]
        )
        yield process
        process.kill()
        process.wait()

    def _replaces(self, monkeypatch, pid: int, started: float) -> None:
        monkeypatch.setenv(daemon_cmd._PREDECESSOR_ENV, f"{pid}:{started}")

    def test_waits_until_the_old_server_is_gone(self, sleeper, monkeypatch):
        import psutil

        started = psutil.Process(sleeper.pid).create_time()
        self._replaces(monkeypatch, sleeper.pid, started)
        waiting = threading.Thread(target=daemon_cmd.wait_for_predecessor)
        waiting.start()
        time.sleep(0.3)
        assert waiting.is_alive()
        sleeper.kill()
        waiting.join(5)
        assert not waiting.is_alive()
        assert daemon_cmd._PREDECESSOR_ENV not in os.environ

    def test_ends_one_that_does_not_stop(self, sleeper, monkeypatch):
        import psutil

        monkeypatch.setattr(daemon_cmd, "_PREDECESSOR_SECONDS", 0.2)
        started = psutil.Process(sleeper.pid).create_time()
        self._replaces(monkeypatch, sleeper.pid, started)
        daemon_cmd.wait_for_predecessor()
        assert sleeper.wait(5) != 0

    def test_leaves_another_process_with_the_same_number_alone(
        self, sleeper, monkeypatch
    ):
        monkeypatch.setattr(daemon_cmd, "_PREDECESSOR_SECONDS", 0.0)
        self._replaces(monkeypatch, sleeper.pid, 1000.0)
        daemon_cmd.wait_for_predecessor()
        assert sleeper.poll() is None

    def test_does_nothing_on_an_ordinary_start(self, monkeypatch):
        monkeypatch.delenv(daemon_cmd._PREDECESSOR_ENV, raising=False)
        daemon_cmd.wait_for_predecessor()
