"""A bound channel follows its agent when it is edited, paused or deleted."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi", reason="openjarvis[server] not installed")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.agents import monitor_operative, orchestrator
from openjarvis.agents.manager import AgentManager
from openjarvis.channels._stubs import ChannelStatus
from openjarvis.core.events import EventBus
from openjarvis.core.registry import AgentRegistry
from openjarvis.server.agent_manager_routes import create_agent_manager_router
from openjarvis.server.channel_restore import ChannelRuntime
from tests.agents.fake_engine import FakeEngine

TOKEN = "111111:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


class Engine(FakeEngine):
    """Records which model and tools every question was asked with."""

    def __init__(self) -> None:
        super().__init__([{"content": "Done."}])
        self.asked: list[tuple[str, list[str]]] = []

    def generate(self, messages, *, model, **kwargs):
        tools = [tool["function"]["name"] for tool in kwargs.get("tools") or []]
        self.asked.append((model, tools))
        answer = super().generate(messages, model=model, **kwargs)
        return {**answer, "cost_usd": 0.3}


class Telegram:
    """Stands in for Telegram's own servers."""

    def __init__(self, **kwargs) -> None:
        self.sent: list[str] = []
        self.connected = False

    def connect(self) -> None:
        self.connected = True

    def disconnect(self) -> None:
        self.connected = False

    def status(self) -> ChannelStatus:
        return ChannelStatus.CONNECTED if self.connected else ChannelStatus.DISCONNECTED

    def on_message(self, handler) -> None:
        self.handler = handler

    def send(self, chat, text, **kwargs) -> bool:
        self.sent.append(text)
        return True


def _wait_for(ready) -> None:
    deadline = time.monotonic() + 10
    while not ready():
        assert time.monotonic() < deadline, "condition not reached in time"
        time.sleep(0.01)


class Server:
    def __init__(self, home) -> None:
        self.manager = AgentManager(str(home / "agents.db"))
        self.engine = Engine()
        self.bots: list[Telegram] = []
        app = FastAPI()
        state = app.state
        state.engine, state.model, state.bus = self.engine, "served", EventBus()
        state.agent_manager = self.manager
        state.memory_backend = SimpleNamespace()
        state.knowledge_db_path = str(home / "none.db")
        state._mcp_tools_cache = ([], {})
        self._state = state
        self._start()
        for router in create_agent_manager_router(self.manager):
            app.include_router(router)
        self.client = TestClient(app)

    def _start(self, follow_interval=60.0) -> None:
        self.runtime = self._state.channel_runtime = ChannelRuntime(
            self._state,
            settle_seconds=0.01,
            health_interval=0.01,
            follow_interval=follow_interval,
            telegram_probe=lambda token: None,
            telegram_factory=self._bot,
            stale_slack_cleanup=lambda: None,
        )

    def restart(self, **kwargs) -> None:
        self.runtime.shutdown()
        self._state.channel_bridge = None
        self._start(**kwargs)
        self.runtime.restore_all()

    def _bot(self, **kwargs) -> Telegram:
        self.bots.append(Telegram(**kwargs))
        return self.bots[-1]

    def add(self, name="News", **config) -> str:
        return self.manager.create_agent(
            name, agent_type="orchestrator", config=config
        )["id"]

    def bind(self, agent: str, token: str = TOKEN) -> str:
        response = self.client.post(
            f"/v1/managed-agents/{agent}/channels",
            json={
                "channel_type": "telegram",
                "config": {"bot_token": token, "allowed_chat_ids": "42"},
            },
        )
        return response.json()["id"]

    def connected(self, binding: str) -> None:
        _wait_for(lambda: self.state(binding) == "connected")

    def state(self, binding: str) -> str | None:
        return (self.runtime.status(binding) or {}).get("state")

    def say(self, text="Hello") -> str:
        bot = self.bots[-1]
        already = len(bot.sent)
        bot.handler(
            SimpleNamespace(
                sender="42", conversation_id="42", content=text, message_id="1"
            )
        )
        _wait_for(lambda: len(bot.sent) > already)
        return bot.sent[-1]


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    AgentRegistry.register_value("orchestrator", orchestrator.OrchestratorAgent)
    AgentRegistry.register_value(
        "monitor_operative", monitor_operative.MonitorOperativeAgent
    )
    made = Server(tmp_path)
    yield made
    made.runtime.shutdown()
    made.manager.close()


def test_the_next_message_uses_the_edited_agent(server):
    agent = server.add(tools=["think", "quick_list_add"], model="first")
    server.connected(server.bind(agent))
    assert server.say() == "Done."
    server.client.patch(
        f"/v1/managed-agents/{agent}",
        json={"config": {"tools": ["think"], "model": "second"}},
    )
    server.say()
    # An edit made in a terminal goes straight to the database.
    config = {"tools": "quick_list_show", "model": "third"}
    server.manager.update_agent(agent, config=config)
    server.say()
    assert server.engine.asked == [
        ("first", ["think", "quick_list_add"]),
        ("second", ["think"]),
        ("third", ["quick_list_show"]),
    ]
    assert len(server.bots) == 1


def test_an_agent_that_did_not_change_is_not_built_again(server):
    agent = server.add(tools=["think"])
    server.connected(server.bind(agent))
    answering = server.runtime.app_state.channel_bridge._channel_agents["telegram"]
    before = answering.current()
    server.say()
    server.manager.update_agent(agent, name="Morning news")
    server.say()
    assert answering.current() is before


def test_messages_count_towards_the_budget_and_stop_at_it(server):
    agent = server.add(tools=["think"], max_cost=0.5)
    server.connected(server.bind(agent))
    assert [server.say(), server.say()] == ["Done.", "Done."]
    assert "used up its budget of $0.50" in server.say()
    assert len(server.engine.asked) == 2
    saved = server.manager.get_agent(agent)
    assert saved["total_cost"] == pytest.approx(0.6)
    assert saved["status"] == "budget_exceeded"


def test_a_deleted_agent_stops_answering(server):
    agent = server.add(tools=["think"])
    binding = server.bind(agent)
    server.connected(binding)
    bot = server.bots[-1]
    assert server.client.delete(f"/v1/managed-agents/{agent}").status_code == 200
    assert not bot.connected
    assert server.state(binding) is None
    assert server.runtime.app_state.channel_bridge.get_channel("telegram") is None


def test_an_agent_deleted_in_a_terminal_only_says_so(server):
    agent = server.add(tools=["think"])
    server.connected(server.bind(agent))
    server.manager.delete_agent(agent)
    assert server.say() == "This agent was deleted."
    assert server.engine.asked == []


def test_another_agent_takes_over_a_deleted_agents_bot(server):
    first, second = server.add("First", model="a"), server.add("Second", model="b")
    server.connected(server.bind(first))
    own_duplicate, waiting = server.bind(first), server.bind(second)
    assert server.state(waiting) == "shared"
    server.client.delete(f"/v1/managed-agents/{first}")
    server.connected(waiting)
    assert server.state(own_duplicate) is None
    assert server.say() == "Done."
    assert server.engine.asked == [("b", [])]
    assert [bot.connected for bot in server.bots] == [False, True]


SENDBLUE = {"api_key_id": "key", "api_secret_key": "secret", "from_number": "+1555"}


def _restart(server, agent, binding):
    return server.client.post(f"/v1/managed-agents/{agent}/channels/{binding}/restart")


def test_reconnecting_keeps_the_saved_keys(server):
    agent = server.add()
    binding = server.manager.bind_channel(agent, "sendblue", config=SENDBLUE)["id"]
    state = server.runtime.app_state
    for _ in range(2):
        # The second time, the channel is already running and is replaced.
        before = getattr(state, "sendblue_channel", None)
        assert _restart(server, agent, binding).json()["state"] == "connected"
        assert state.sendblue_channel not in (None, before)
    (saved,) = server.manager.list_channel_bindings(agent)
    assert (saved["id"], saved["config"]) == (binding, SENDBLUE)


def test_a_failed_reconnect_says_why_and_keeps_the_channel(server):
    agent = server.add()
    keys = {"from_number": "+1555"}
    binding = server.manager.bind_channel(agent, "sendblue", config=keys)["id"]
    answer = _restart(server, agent, binding).json()
    assert answer["state"] == "invalid_credentials"
    assert "api_key_id" in answer["last_error"]
    assert len(server.manager.list_channel_bindings(agent)) == 1
    assert _restart(server, agent, "other").status_code == 404


def _pause(server, agent):
    return server.client.post(f"/v1/managed-agents/{agent}/pause")


def _resume(server, agent):
    return server.client.post(f"/v1/managed-agents/{agent}/resume")


def test_pausing_an_agent_stops_its_messaging_and_resuming_brings_it_back(server):
    agent = server.add(tools=["think"])
    binding = server.bind(agent)
    server.connected(binding)
    saved = server.manager.list_channel_bindings(agent)

    assert _pause(server, agent).json() == {"status": "paused"}
    assert not server.bots[-1].connected
    assert server.state(binding) == "paused"
    assert server.runtime.app_state.channel_bridge.get_channel("telegram") is None

    assert _resume(server, agent).json() == {"status": "idle"}
    server.connected(binding)
    assert server.say() == "Done."
    assert [bot.connected for bot in server.bots] == [False, True]
    assert server.manager.list_channel_bindings(agent) == saved


def test_pausing_leaves_other_agents_alone(server):
    paused, other = server.add("Paused"), server.add("Other")
    server.connected(server.bind(paused))
    kept = server.bind(other, token=TOKEN.replace("1", "2"))
    server.connected(kept)
    _pause(server, paused)
    assert server.state(kept) == "connected"
    assert [bot.connected for bot in server.bots] == [False, True]


def test_a_shared_bot_goes_back_to_the_agent_that_had_it(server):
    first, second = server.add("First", model="a"), server.add("Second", model="b")
    owner = server.bind(first)
    server.connected(owner)
    waiting = server.bind(second)
    _pause(server, first)
    assert (server.state(owner), server.state(waiting)) == ("paused", "shared")
    _resume(server, first)
    server.connected(owner)
    assert server.state(waiting) == "shared"
    server.say()
    assert server.engine.asked == [("a", [])]


def test_a_paused_agent_stays_quiet_after_a_restart(server):
    agent = server.add()
    binding = server.bind(agent)
    server.connected(binding)
    _pause(server, agent)
    server.restart()
    assert server.state(binding) == "paused"
    assert len(server.bots) == 1
    _resume(server, agent)
    server.connected(binding)


def test_a_restart_keeps_which_agent_has_a_shared_bot(server):
    first, second = server.add("First"), server.add("Second")
    owner, waiting = server.bind(first), server.bind(second)
    server.connected(owner)
    _pause(server, second)
    server.restart()
    server.connected(owner)
    assert server.state(waiting) == "shared"


def test_a_channel_added_to_a_paused_agent_waits_for_it(server):
    agent = server.add()
    _pause(server, agent)
    binding = server.bind(agent)
    assert server.state(binding) == "paused"
    assert _restart(server, agent, binding).json()["state"] == "paused"
    assert server.bots == []
    _resume(server, agent)
    server.connected(binding)


def test_a_chat_with_a_paused_agent_does_not_start_its_messaging(server):
    agent = server.add()
    binding = server.bind(agent)
    server.connected(binding)
    _pause(server, agent)
    server.manager.start_tick(agent)
    server.runtime.follow_agents()
    assert server.state(binding) == "paused"
    server.manager.end_tick(agent)
    server.runtime.follow_agents()
    assert server.state(binding) == "paused"


def test_a_pause_in_a_terminal_is_noticed(server):
    agent = server.add()
    binding = server.bind(agent)
    server.connected(binding)
    server.manager.pause_agent(agent)
    # Until then, whoever writes is told.
    assert server.say() == "This agent is paused."
    server.runtime.follow_agents()
    assert server.state(binding) == "paused"
    server.manager.resume_agent(agent)
    server.runtime.follow_agents()
    server.connected(binding)
    server.manager.delete_agent(agent)
    server.runtime.follow_agents()
    assert server.state(binding) is None
    assert not any(bot.connected for bot in server.bots)


def test_the_runtime_follows_by_itself(server):
    server.runtime.shutdown()
    server.restart(follow_interval=0.01)
    agent = server.add()
    binding = server.bind(agent)
    server.connected(binding)
    server.manager.pause_agent(agent)
    _wait_for(lambda: server.state(binding) == "paused")


def test_a_refused_key_still_shows_while_paused(server):
    agent = server.add()
    keys = {"from_number": "+1555"}
    binding = server.manager.bind_channel(agent, "sendblue", config=keys)["id"]
    _restart(server, agent, binding)
    _pause(server, agent)
    assert server.state(binding) == "invalid_credentials"


def test_text_messages_are_refused_while_paused(server):
    agent = server.add()
    binding = server.manager.bind_channel(agent, "sendblue", config=SENDBLUE)["id"]
    _restart(server, agent, binding)
    state = server.runtime.app_state
    _pause(server, agent)
    assert state.sendblue_channel is None
    assert not server.client.get("/v1/channels/sendblue/health").json()["ready"]
    _resume(server, agent)
    _wait_for(lambda: server.state(binding) == "connected")
    assert state.sendblue_channel is not None
