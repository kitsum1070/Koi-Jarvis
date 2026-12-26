"""A saved agent's budget when it is used from the dashboard."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.agents.manager import AgentManager
from openjarvis.engine._stubs import StreamChunk
from openjarvis.server import agent_manager_routes as routes
from tests.agents.fake_engine import FakeEngine


class PaidEngine(FakeEngine):
    async def stream_full(self, messages, **kwargs):
        self._call_count += 1
        yield StreamChunk(content="Hello")
        yield StreamChunk(finish_reason="stop")
        yield StreamChunk(
            usage={"prompt_tokens": 7, "completion_tokens": 3, "cost_usd": 0.3}
        )


@pytest.fixture
def chat(tmp_path):
    manager = AgentManager(db_path=str(tmp_path / "agents.db"))
    app = FastAPI()
    app.state.engine = PaidEngine([{"content": "Hello"}])
    app.state.bus = None
    for router in routes.create_agent_manager_router(manager):
        app.include_router(router)
    with TestClient(app) as client:
        yield manager, client, app.state.engine
    manager.close()


def _send(client, agent, **options):
    return client.post(
        f"/v1/managed-agents/{agent}/messages", json={"content": "Hi", **options}
    )


def test_chats_count_towards_the_budget_and_stop_at_it(chat):
    manager, client, engine = chat
    config = {"max_cost": 0.5, "model": "fake-model"}
    agent = manager.create_agent("News", agent_type="simple", config=config)["id"]

    for status in ("idle", "budget_exceeded"):
        assert _send(client, agent, stream=True).status_code == 200
        assert manager.get_agent(agent)["status"] == status
    saved = manager.get_agent(agent)
    assert saved["total_cost"] == pytest.approx(0.6)
    assert saved["total_tokens"] == 20

    calls = engine.call_count
    for refused in (
        _send(client, agent, stream=True),
        _send(client, agent, mode="immediate"),
        client.post(f"/v1/managed-agents/{agent}/run"),
    ):
        assert refused.status_code == 409
        assert "used up its budget of $0.50" in refused.json()["detail"]
    assert engine.call_count == calls
    assert manager.get_agent(agent)["status"] == "budget_exceeded"

    raised = client.patch(
        f"/v1/managed-agents/{agent}", json={"config": {**config, "max_cost": 5}}
    )
    assert raised.json()["status"] == "idle"
    assert _send(client, agent, stream=True).status_code == 200


def test_a_lower_limit_stops_the_agent_at_once(chat):
    manager, client, _ = chat
    agent = manager.create_agent("News", config={"max_cost": 5})["id"]
    manager.update_agent(agent, total_cost_increment=2.0)
    lowered = client.patch(
        f"/v1/managed-agents/{agent}", json={"config": {"max_cost": 1}}
    )
    assert lowered.json()["status"] == "budget_exceeded"


def test_a_chat_leaves_a_paused_agent_paused(chat):
    manager, client, _ = chat
    agent = manager.create_agent("News", agent_type="simple")["id"]
    manager.pause_agent(agent)
    assert _send(client, agent, stream=True).status_code == 200
    assert manager.get_agent(agent)["status"] == "paused"


def test_an_agent_with_the_old_budget_setting_still_answers(chat):
    manager, client, _ = chat
    agent = manager.create_agent("Old", agent_type="simple", config={"budget": 0.1})
    for _ in range(2):
        assert _send(client, agent["id"], stream=True).status_code == 200
    saved = manager.get_agent(agent["id"])
    assert (saved["status"], saved["config"]) == ("idle", {"budget": 0.1})


@pytest.mark.asyncio
async def test_a_chat_closed_half_way_is_counted(chat):
    manager, _, _ = chat
    agent = manager.create_agent("News", agent_type="simple")
    manager.start_tick(agent["id"])
    shown = asyncio.Event()

    class Endless(FakeEngine):
        async def stream_full(self, messages, **kwargs):
            while True:
                yield StreamChunk(content="word " * 40)
                await asyncio.sleep(0)

    async def receive():
        await shown.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if b"word" in message.get("body", b""):
            shown.set()

    response = await routes._stream_managed_agent(
        manager=manager,
        agent_record=agent,
        user_content="Hi",
        message_id="m",
        engine=Endless([{"content": ""}]),
        bus=None,
        on_complete=lambda: manager.end_tick(agent["id"]),
    )
    # As the server runs it when the browser closes the page.
    scope = {"type": "http", "asgi": {"spec_version": "2.3"}}
    await asyncio.wait_for(response(scope, receive, send), timeout=10)
    saved = manager.get_agent(agent["id"])
    assert saved["status"] == "idle"
    assert saved["total_tokens"] > 50
