"""Channel binding start-up restore, bind/unbind and status, with fakes only."""

from __future__ import annotations

import logging
import os
import threading
import time
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi", reason="openjarvis[server] not installed")

from openjarvis.channels._stubs import ChannelMessage, ChannelStatus
from openjarvis.core.events import EventBus
from openjarvis.server import channel_restore
from openjarvis.server.channel_bridge import ChannelBridge
from openjarvis.server.channel_restore import (
    ChannelRuntime,
    FatalStartError,
    RetryableStartError,
    install_channel_runtime,
)

TOKEN_A = "111111:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
TOKEN_B = "222222:BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeTelegram:
    channel_id = "telegram"

    def __init__(self, bot_token: str = "", **kwargs: Any) -> None:
        self._token = bot_token
        self.kwargs = kwargs
        self.handlers: List[Callable] = []
        self.sent: List[Dict[str, Any]] = []
        self._status = ChannelStatus.DISCONNECTED
        self.connects = 0
        self.disconnects = 0

    def connect(self) -> None:
        self.connects += 1
        self._status = ChannelStatus.CONNECTED

    def disconnect(self) -> None:
        self.disconnects += 1
        self._status = ChannelStatus.DISCONNECTED

    def status(self) -> ChannelStatus:
        return self._status

    def list_channels(self) -> List[str]:
        return ["telegram"]

    def on_message(self, handler: Callable) -> None:
        self.handlers.append(handler)

    def send(self, channel: str, content: str, **kwargs: Any) -> bool:
        self.sent.append({"to": channel, "content": content, **kwargs})
        return True

    def deliver(self, text: str, chat_id: str = "42") -> None:
        message = ChannelMessage(
            channel="telegram",
            sender=chat_id,
            content=text,
            message_id="7",
            conversation_id=chat_id,
        )
        for handler in self.handlers:
            handler(message)


class TelegramFactory:
    def __init__(self) -> None:
        self.created: List[FakeTelegram] = []
        self.fail_for: set = set()

    def __call__(self, **kwargs: Any) -> FakeTelegram:
        if kwargs.get("bot_token") in self.fail_for:
            raise RuntimeError("factory exploded")
        channel = FakeTelegram(**kwargs)
        self.created.append(channel)
        return channel

    def for_token(self, token: str) -> List[FakeTelegram]:
        return [c for c in self.created if c._token == token]


class FakeProc:
    _next_pid = 5000

    def __init__(self, **kwargs: Any) -> None:
        FakeProc._next_pid += 1
        self.pid = FakeProc._next_pid
        self.kwargs = kwargs
        self.returncode: Optional[int] = None
        self.terminated = False

    def poll(self) -> Optional[int]:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = 0

    def wait(self, timeout: float = 0) -> int:
        return self.returncode or 0

    def kill(self) -> None:
        self.returncode = -9


class FakeManager:
    def __init__(self, bindings: Dict[str, List[Dict[str, Any]]]) -> None:
        self.bindings = bindings
        self.broken_agents: set = set()

    def list_agents(self) -> List[Dict[str, Any]]:
        return [{"id": agent_id} for agent_id in self.bindings]

    def list_channel_bindings(self, agent_id: str) -> List[Dict[str, Any]]:
        if agent_id in self.broken_agents:
            raise RuntimeError("database is locked")
        return list(self.bindings.get(agent_id, []))

    def _get_binding(self, binding_id: str) -> Optional[Dict[str, Any]]:
        for bindings in self.bindings.values():
            for binding in bindings:
                if binding["id"] == binding_id:
                    return binding
        return None


def _binding(binding_id: str, agent_id: str, channel_type: str, **config: Any):
    return {
        "id": binding_id,
        "agent_id": agent_id,
        "channel_type": channel_type,
        "config": config,
    }


class FakeAgent:
    def __init__(self, agent_id: str) -> None:
        self.agent_id = agent_id
        self.inputs: List[str] = []

    def run(self, text: str) -> Any:
        self.inputs.append(text)
        return SimpleNamespace(content=f"{self.agent_id} says hi")


def wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached in time")


def _state(runtime: ChannelRuntime, binding_id: str) -> str:
    status = runtime.status(binding_id)
    return status["state"] if status else ""


@pytest.fixture
def factory() -> TelegramFactory:
    return TelegramFactory()


@pytest.fixture
def procs() -> List[FakeProc]:
    return []


@pytest.fixture
def make_runtime(factory, procs, tmp_path):
    runtimes: List[ChannelRuntime] = []

    def _make(
        bindings: Dict[str, List[Dict[str, Any]]],
        *,
        probe: Optional[Callable[[str], None]] = None,
        platform: str = "win32",
        channel_bridge: Any = None,
        runner: Optional[Callable[..., None]] = None,
        manager: Optional[FakeManager] = None,
        **kwargs: Any,
    ) -> ChannelRuntime:
        state = SimpleNamespace(
            agent_manager=manager or FakeManager(bindings),
            engine=None,
            model="test-model",
            bus=EventBus(),
            channel_bridge=channel_bridge,
            sendblue_channel=None,
        )

        def spawner(**spawn_kwargs: Any) -> FakeProc:
            proc = FakeProc(**spawn_kwargs)
            procs.append(proc)
            return proc

        runtime = ChannelRuntime(
            state,
            backoff_base=0.01,
            backoff_cap=0.05,
            settle_seconds=0.01,
            health_interval=0.01,
            platform=platform,
            telegram_probe=probe or (lambda token: None),
            telegram_factory=factory,
            slack_spawner=spawner,
            imessage_runner=runner or (lambda **kw: kw["stop_event"].wait()),
            agent_factory=lambda app_state, agent_id: FakeAgent(agent_id),
            stale_slack_cleanup=lambda: None,
            **kwargs,
        )
        runtimes.append(runtime)
        return runtime

    yield _make
    for runtime in runtimes:
        runtime.shutdown()


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------


class TestRestoreAll:
    def test_every_supported_binding_is_restored(self, make_runtime, factory, procs):
        runtime = make_runtime(
            {
                "agent-a": [
                    _binding("tg-a", "agent-a", "telegram", bot_token=TOKEN_A),
                    _binding(
                        "sb-a",
                        "agent-a",
                        "sendblue",
                        api_key_id="key",
                        api_secret_key="secret",
                        from_number="+15550000000",
                    ),
                    _binding("im-a", "agent-a", "imessage", identifier="+1555"),
                ],
                "agent-b": [
                    _binding("tg-b", "agent-b", "telegram", bot_token=TOKEN_B),
                    _binding(
                        "sl-b",
                        "agent-b",
                        "slack",
                        bot_token="xoxb-1",
                        app_token="xapp-1",
                    ),
                ],
            }
        )
        runtime.restore_all()
        for binding_id in ("tg-a", "tg-b", "sb-a", "sl-b"):
            wait_for(lambda b=binding_id: _state(runtime, b) == "connected")

        assert len(factory.for_token(TOKEN_A)) == 1
        assert len(factory.for_token(TOKEN_B)) == 1
        assert [p.kwargs["bot_token"] for p in procs] == ["xoxb-1"]
        assert _state(runtime, "im-a") == "unsupported"
        assert "macOS" in runtime.status("im-a")["last_error"]

        bridge = runtime.app_state.channel_bridge
        assert isinstance(bridge, ChannelBridge)
        assert bridge.get_channel("sendblue") is runtime.app_state.sendblue_channel
        assert bridge.get_channel("telegram") is not None
        telegram_keys = [k for k in bridge._channels if k.startswith("telegram")]
        assert len(telegram_keys) == 2

    def test_telegram_bindings_starting_together_keep_their_own_agents(
        self, make_runtime, factory, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
        from openjarvis.quick_lists import service as quick_lists_service

        runtime = make_runtime(
            {
                "agent-a": [_binding("tg-a", "agent-a", "telegram", bot_token=TOKEN_A)],
                "agent-b": [_binding("tg-b", "agent-b", "telegram", bot_token=TOKEN_B)],
            }
        )
        # Each starter waits for the other while building its agent, so both
        # register on the bridge at the same moment.
        both_starting = threading.Barrier(2, timeout=5)

        def agent_factory(app_state: Any, agent_id: str) -> FakeAgent:
            both_starting.wait()
            return FakeAgent(agent_id)

        runtime.agent_factory = agent_factory
        try:
            runtime.restore_all()
            for binding_id in ("tg-a", "tg-b"):
                wait_for(lambda b=binding_id: _state(runtime, b) == "connected")

            bridge = runtime.app_state.channel_bridge
            telegram_keys = [k for k in bridge._channels if k.startswith("telegram")]
            assert len(telegram_keys) == 2
            for token, agent_id in ((TOKEN_A, "agent-a"), (TOKEN_B, "agent-b")):
                channel = factory.for_token(token)[0]
                channel.deliver("hello")
                wait_for(lambda c=channel: len(c.sent) == 1)
                assert channel.sent[0]["content"] == f"{agent_id} says hi"
        finally:
            quick_lists_service.close_shared()

    def test_restore_runs_once(self, make_runtime, factory):
        runtime = make_runtime(
            {"a": [_binding("tg", "a", "telegram", bot_token=TOKEN_A)]}
        )
        runtime.restore_all()
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "tg") == "connected")
        assert len(factory.created) == 1

    def test_no_manager_is_a_no_op(self, make_runtime):
        runtime = make_runtime({})
        runtime.app_state.agent_manager = None
        assert runtime.restore_all() == []

    def test_one_agent_failing_to_load_does_not_stop_the_others(
        self, make_runtime, factory
    ):
        manager = FakeManager(
            {
                "broken": [_binding("x", "broken", "telegram", bot_token=TOKEN_B)],
                "ok": [_binding("tg", "ok", "telegram", bot_token=TOKEN_A)],
            }
        )
        manager.broken_agents.add("broken")
        runtime = make_runtime({}, manager=manager)
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "tg") == "connected")

    def test_one_failing_binding_does_not_affect_others(self, make_runtime, factory):
        factory.fail_for.add(TOKEN_B)
        runtime = make_runtime(
            {
                "a": [
                    _binding("bad", "a", "telegram", bot_token=TOKEN_B),
                    _binding("good", "a", "telegram", bot_token=TOKEN_A),
                ]
            }
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "good") == "connected")
        wait_for(lambda: runtime.status("bad")["attempts"] >= 2)
        assert _state(runtime, "bad") == "reconnecting"
        assert "factory exploded" in runtime.status("bad")["last_error"]

    def test_unexpected_start_error_is_contained(self, make_runtime, monkeypatch):
        runtime = make_runtime({})
        monkeypatch.setattr(
            runtime, "_start_binding", MagicMock(side_effect=RuntimeError("boom"))
        )
        status = runtime.start_binding(_binding("x", "a", "telegram"))
        assert status["state"] == "failed"
        assert status["last_error"] == "boom"

    def test_restore_does_not_block(self, make_runtime):
        release = threading.Event()

        def slow_probe(token: str) -> None:
            release.wait(5)

        runtime = make_runtime(
            {"a": [_binding("tg", "a", "telegram", bot_token=TOKEN_A)]},
            probe=slow_probe,
        )
        started = time.monotonic()
        runtime.restore_all()
        assert time.monotonic() - started < 1.0
        assert _state(runtime, "tg") == "connecting"
        release.set()
        wait_for(lambda: _state(runtime, "tg") == "connected")


class TestCredentials:
    @pytest.mark.parametrize(
        "binding, message",
        [
            (_binding("t1", "a", "telegram"), "No bot_token"),
            (_binding("t2", "a", "telegram", bot_token="not-a-token"), "format"),
            (_binding("s1", "a", "slack", bot_token="xoxb"), "app_token"),
            (_binding("b1", "a", "sendblue", api_key_id="k"), "api_secret_key"),
        ],
    )
    def test_missing_or_invalid_credentials_are_skipped(
        self, make_runtime, factory, procs, binding, message, caplog
    ):
        runtime = make_runtime({"a": [binding]})
        with caplog.at_level(logging.WARNING):
            runtime.restore_all()
        status = runtime.status(binding["id"])
        assert status["state"] == "invalid_credentials"
        assert message in status["last_error"]
        assert factory.created == [] and procs == []
        assert any("Not starting" in r.message for r in caplog.records)

    def test_rejected_token_is_not_retried(self, make_runtime, factory):
        calls: List[str] = []

        def probe(token: str) -> None:
            calls.append(token)
            raise FatalStartError(f"Telegram rejected the bot token {token}")

        runtime = make_runtime(
            {"a": [_binding("tg", "a", "telegram", bot_token=TOKEN_A)]}, probe=probe
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "tg") == "invalid_credentials")
        time.sleep(0.1)
        assert len(calls) == 1
        assert factory.created == []
        assert TOKEN_A not in runtime.status("tg")["last_error"]

    def test_missing_allow_list_is_flagged(self, make_runtime):
        runtime = make_runtime(
            {"a": [_binding("tg", "a", "telegram", bot_token=TOKEN_A)]}
        )
        runtime.restore_all()
        assert "allowed_chat_ids" in runtime.status("tg")["warning"]


class TestNetworkRetry:
    def test_retries_with_backoff_until_network_is_up(self, make_runtime, factory):
        failures = {"left": 3}

        def probe(token: str) -> None:
            if failures["left"]:
                failures["left"] -= 1
                raise RetryableStartError(
                    "Telegram is not reachable yet (ConnectError)."
                )

        runtime = make_runtime(
            {"a": [_binding("tg", "a", "telegram", bot_token=TOKEN_A)]}, probe=probe
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "tg") == "connected")
        status = runtime.status("tg")
        assert status["attempts"] == 4
        assert status["last_error"] == ""
        assert len(factory.created) == 1

    def test_status_shows_reconnecting_while_waiting(self, make_runtime):
        runtime = make_runtime(
            {"a": [_binding("tg", "a", "telegram", bot_token=TOKEN_A)]},
            probe=MagicMock(side_effect=RetryableStartError("no network")),
        )
        runtime.backoff_base = runtime.backoff_cap = 30.0
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "tg") == "reconnecting")
        status = runtime.status("tg")
        assert status["last_error"] == "no network"
        assert status["next_retry_at"] > time.time() + 20

    def test_backoff_is_exponential_and_capped(self):
        runtime = ChannelRuntime(SimpleNamespace(), backoff_base=2, backoff_cap=300)
        delays = [runtime.backoff_delay(n) for n in range(1, 11)]
        assert delays[:5] == [2, 4, 8, 16, 32]
        assert max(delays) == 300
        assert delays[-1] == 300

    def test_lost_connection_is_restarted(self, make_runtime, factory):
        runtime = make_runtime(
            {"a": [_binding("tg", "a", "telegram", bot_token=TOKEN_A)]}
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "tg") == "connected")
        first = factory.created[0]
        first._status = ChannelStatus.ERROR
        wait_for(lambda: len(factory.created) == 2)
        wait_for(lambda: _state(runtime, "tg") == "connected")
        assert first.disconnects >= 1
        bridge = runtime.app_state.channel_bridge
        assert bridge.get_channel("telegram") is factory.created[1]

    def test_slack_daemon_that_exits_is_restarted(self, make_runtime, procs):
        runtime = make_runtime(
            {"a": [_binding("sl", "a", "slack", bot_token="xoxb", app_token="xapp")]}
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "sl") == "connected")
        procs[0].returncode = 1
        wait_for(lambda: len(procs) == 2)
        wait_for(lambda: _state(runtime, "sl") == "connected")


class TestDuplicates:
    def test_same_token_starts_one_poller(self, make_runtime, factory):
        runtime = make_runtime(
            {
                "a": [_binding("first", "a", "telegram", bot_token=TOKEN_A)],
                "b": [_binding("second", "b", "telegram", bot_token=TOKEN_A)],
            }
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "first") == "connected")
        assert _state(runtime, "second") == "shared"
        assert runtime.status("second")["shared_with"] == "first"
        assert len(factory.created) == 1

    def test_shared_binding_takes_over_when_owner_is_removed(
        self, make_runtime, factory
    ):
        bindings = {
            "a": [_binding("first", "a", "telegram", bot_token=TOKEN_A)],
            "b": [_binding("second", "b", "telegram", bot_token=TOKEN_A)],
        }
        runtime = make_runtime(bindings)
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "first") == "connected")
        bindings["a"].clear()  # the row is deleted before the stop
        runtime.stop_binding("first")
        assert runtime.status("first") is None
        wait_for(lambda: _state(runtime, "second") == "connected")
        assert len(factory.created) == 2
        assert factory.created[0].disconnects >= 1

    def test_shared_binding_takes_over_when_owner_fails_for_good(
        self, make_runtime, factory
    ):
        calls: List[str] = []

        def probe(token: str) -> None:
            calls.append(token)
            if len(calls) == 1:
                raise FatalStartError("rejected")

        runtime = make_runtime(
            {
                "a": [_binding("first", "a", "telegram", bot_token=TOKEN_A)],
                "b": [_binding("second", "b", "telegram", bot_token=TOKEN_A)],
            },
            probe=probe,
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "second") == "connected")
        assert _state(runtime, "first") == "invalid_credentials"
        assert len(factory.created) == 1

    def test_config_channel_with_same_token_is_left_alone(self, make_runtime, factory):
        config_channel = FakeTelegram(bot_token=TOKEN_A)
        config_channel.connect()
        runtime = make_runtime(
            {
                "a": [
                    _binding("dup", "a", "telegram", bot_token=TOKEN_A),
                    _binding("other", "a", "telegram", bot_token=TOKEN_B),
                ]
            },
            channel_bridge=config_channel,
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "other") == "connected")
        assert _state(runtime, "dup") == "skipped"
        assert "config.toml" in runtime.status("dup")["last_error"]
        assert factory.for_token(TOKEN_A) == []

        # The config channel is wrapped, not dropped, so shutdown covers it.
        bridge = runtime.app_state.channel_bridge
        assert isinstance(bridge, ChannelBridge)
        assert bridge.get_channel("telegram") is config_channel
        bridge.disconnect()
        assert config_channel.disconnects == 1

    def test_one_sendblue_channel_serves_the_webhook(self, make_runtime):
        creds = {"api_key_id": "k", "api_secret_key": "s"}
        runtime = make_runtime(
            {
                "a": [_binding("sb1", "a", "sendblue", **creds)],
                "b": [_binding("sb2", "b", "sendblue", **creds)],
            }
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "sb1") == "connected")
        assert _state(runtime, "sb2") == "shared"


class TestMessages:
    def test_commands_and_chat_reach_the_right_place(
        self, make_runtime, factory, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
        from openjarvis.quick_lists import service as quick_lists_service

        runtime = make_runtime(
            {
                "agent-a": [
                    _binding(
                        "tg",
                        "agent-a",
                        "telegram",
                        bot_token=TOKEN_A,
                        allowed_chat_ids=[42, " 43 "],
                    )
                ]
            }
        )
        try:
            runtime.restore_all()
            wait_for(lambda: _state(runtime, "tg") == "connected")
            channel = factory.created[0]
            assert channel.kwargs["allowed_chat_ids"] == "42,43"
            assert runtime.status("tg")["warning"] == ""

            channel.deliver("/add shopping: oat milk")
            wait_for(lambda: len(channel.sent) == 1)
            assert channel.sent[0]["to"] == "42"
            assert channel.sent[0]["content"] == "Added #1 oat milk (shopping)"
            assert channel.sent[0]["conversation_id"] == "7"

            channel.deliver("what is on my list?")
            wait_for(lambda: len(channel.sent) == 2)
            assert channel.sent[1]["content"] == "agent-a says hi"
        finally:
            quick_lists_service.close_shared()


class TestStopAndShutdown:
    def test_unbind_stops_telegram(self, make_runtime, factory):
        runtime = make_runtime(
            {"a": [_binding("tg", "a", "telegram", bot_token=TOKEN_A)]}
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "tg") == "connected")
        assert runtime.stop_binding("tg") is True
        channel = factory.created[0]
        assert channel.disconnects == 1
        assert runtime.app_state.channel_bridge.get_channel("telegram") is None
        time.sleep(0.1)
        assert len(factory.created) == 1

    def test_shutdown_stops_everything_and_does_not_reconnect(
        self, make_runtime, factory, procs
    ):
        runtime = make_runtime(
            {
                "a": [
                    _binding("tg", "a", "telegram", bot_token=TOKEN_A),
                    _binding("sl", "a", "slack", bot_token="xoxb", app_token="xapp"),
                    _binding("sb", "a", "sendblue", api_key_id="k", api_secret_key="s"),
                ]
            }
        )
        runtime.restore_all()
        for binding_id in ("tg", "sl", "sb"):
            wait_for(lambda b=binding_id: _state(runtime, b) == "connected")
        runtime.shutdown()
        assert factory.created[0].disconnects >= 1
        assert procs[0].terminated
        assert runtime.app_state.sendblue_channel is None
        assert {s["state"] for s in runtime.statuses()} == {"stopped"}
        time.sleep(0.1)
        assert len(factory.created) == 1 and len(procs) == 1
        late = runtime.start_binding(
            _binding("late", "a", "telegram", bot_token=TOKEN_B)
        )
        assert late["state"] == "stopped"

    def test_imessage_runs_on_macos_and_stops(self, make_runtime):
        seen: Dict[str, Any] = {}

        def runner(**kwargs: Any) -> None:
            seen.update(kwargs)
            kwargs["stop_event"].wait()

        runtime = make_runtime(
            {"a": [_binding("im", "a", "imessage", identifier="+1555")]},
            platform="darwin",
            runner=runner,
        )
        runtime.restore_all()
        wait_for(lambda: _state(runtime, "im") == "connected")
        assert seen["chat_identifier"] == "+1555"
        assert seen["handler"]("hello") == "a says hi"
        runtime.stop_binding("im")
        assert seen["stop_event"].is_set()


# ---------------------------------------------------------------------------
# App wiring and routes
# ---------------------------------------------------------------------------


class TestAppWiring:
    def test_startup_restores_and_status_endpoint_reports(self, make_runtime):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        runtime = make_runtime(
            {
                "a": [
                    _binding("tg", "a", "telegram", bot_token=TOKEN_A),
                    _binding("bad", "a", "slack"),
                ]
            }
        )
        app = FastAPI()
        app.state.channel_runtime = runtime
        install_channel_runtime(app)
        with TestClient(app) as client:
            wait_for(lambda: _state(runtime, "tg") == "connected")
            body = client.get("/v1/channels/bindings/status").json()
            by_id = {b["binding_id"]: b for b in body["bindings"]}
            assert by_id["tg"]["state"] == "connected"
            assert by_id["tg"]["channel_type"] == "telegram"
            assert by_id["bad"]["state"] == "invalid_credentials"
            assert set(by_id["tg"]) >= {"state", "last_error", "attempts"}
            assert TOKEN_A not in str(body)
        # Leaving the client runs shutdown.
        assert _state(runtime, "tg") == "stopped"

    def test_create_app_installs_the_runtime(self):
        from openjarvis.server.app import create_app

        app = create_app(MagicMock(), "test-model")
        assert isinstance(app.state.channel_runtime, ChannelRuntime)
        paths = {getattr(r, "path", "") for r in app.routes}
        assert "/v1/channels/bindings/status" in paths

    def test_bind_and_unbind_routes_use_the_runtime(self, tmp_path, factory):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from openjarvis.agents.manager import AgentManager
        from openjarvis.server.agent_manager_routes import create_agent_manager_router

        manager = AgentManager(db_path=str(tmp_path / "agents.db"))
        try:
            app = FastAPI()
            for router in create_agent_manager_router(manager):
                app.include_router(router)
            app.state.agent_manager = manager
            app.state.bus = EventBus()
            app.state.channel_bridge = None
            runtime = ChannelRuntime(
                app.state,
                settle_seconds=0.01,
                health_interval=0.01,
                telegram_probe=lambda token: None,
                telegram_factory=factory,
                agent_factory=lambda state, agent_id: FakeAgent(agent_id),
            )
            app.state.channel_runtime = runtime
            client = TestClient(app)
            agent_id = client.post("/v1/managed-agents", json={"name": "tg"}).json()[
                "id"
            ]
            resp = client.post(
                f"/v1/managed-agents/{agent_id}/channels",
                json={
                    "channel_type": "telegram",
                    "config": {"bot_token": TOKEN_A, "allowed_chat_ids": "42"},
                },
            )
            assert resp.status_code == 200
            binding_id = resp.json()["id"]
            assert resp.json()["runtime"]["state"] == "connecting"
            wait_for(lambda: _state(runtime, binding_id) == "connected")

            resp = client.delete(f"/v1/managed-agents/{agent_id}/channels/{binding_id}")
            assert resp.status_code == 200
            assert factory.created[0].disconnects == 1
            assert runtime.status(binding_id) is None
            assert manager.list_channel_bindings(agent_id) == []
            runtime.shutdown()
        finally:
            manager.close()


# ---------------------------------------------------------------------------
# Network and process helpers
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_probe_classifies_responses(self, monkeypatch):
        import httpx

        responses: List[Any] = []

        def fake_get(url: str, timeout: float) -> Any:
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return SimpleNamespace(status_code=item)

        monkeypatch.setattr(httpx, "get", fake_get)
        responses.extend([200, 401, 502, httpx.ConnectError(f"fail {TOKEN_A}")])
        channel_restore.probe_telegram_token(TOKEN_A)
        with pytest.raises(FatalStartError):
            channel_restore.probe_telegram_token(TOKEN_A)
        with pytest.raises(RetryableStartError):
            channel_restore.probe_telegram_token(TOKEN_A)
        with pytest.raises(RetryableStartError) as info:
            channel_restore.probe_telegram_token(TOKEN_A)
        assert TOKEN_A not in str(info.value)

    def test_default_factory_passes_the_allow_list(self):
        channel = channel_restore._default_telegram_factory(
            bot_token=TOKEN_A, allowed_chat_ids="42", parse_mode="Markdown", bus=None
        )
        assert channel._allowed_chat_ids == "42"
        assert channel.status() == ChannelStatus.DISCONNECTED

    def test_stale_slack_cleanup_ignores_unrelated_processes(
        self, tmp_path, monkeypatch
    ):
        from openjarvis.channels import slack_daemon

        pid_file = tmp_path / "slack-daemon.pid"
        pid_file.write_text(str(os.getpid()))
        monkeypatch.setattr(slack_daemon, "_PID_FILE", str(pid_file))
        assert channel_restore.stop_stale_slack_daemon() is False
        assert not pid_file.exists()

    def test_redact(self):
        assert channel_restore._redact(f"bad {TOKEN_A}", [TOKEN_A]) == "bad <redacted>"
