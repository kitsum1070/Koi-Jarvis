"""An agent's budget, counted from what its model calls really used."""

from __future__ import annotations

import sqlite3

import pytest

from openjarvis.agents.budget import budget_message, over_budget
from openjarvis.agents.errors import FatalError
from openjarvis.agents.manager import AgentManager
from openjarvis.agents.metering import SpendMeter
from openjarvis.core.events import EventBus, EventType
from openjarvis.core.types import Message, Role
from openjarvis.engine._stubs import StreamChunk
from openjarvis.engine.multi import MultiEngine
from openjarvis.telemetry.instrumented_engine import InstrumentedEngine
from tests.agents.fake_engine import FakeEngine

ASK = [Message(role=Role.USER, content="Read the news to me, please")]


class PaidEngine(FakeEngine):
    """A provider that charges the same for every reply."""

    is_cloud = True

    def __init__(self, cost: float, chunks: list[StreamChunk] | None = None) -> None:
        super().__init__([{"content": "Done."}])
        self._cost = cost
        self._chunks = chunks or []

    def generate(self, messages, **kwargs):
        return {**super().generate(messages, **kwargs), "cost_usd": self._cost}

    async def stream_full(self, messages, **kwargs):
        for chunk in self._chunks:
            yield chunk


def _agent(harness, engine, **config):
    harness.system.engine = engine
    config = {"instruction": "Read the news", "model": "gpt-4o", **config}
    agent = harness.manager.create_agent(
        "News", agent_type="monitor_operative", config=config
    )
    return agent["id"]


def _events(harness, kind):
    return [event for event in harness.bus.history if event.event_type == kind]


def test_a_scheduled_agent_stops_at_its_budget(scenario_harness):
    harness = scenario_harness
    engine = PaidEngine(0.03)
    agent = _agent(
        harness, engine, max_cost=0.05, schedule_type="interval", schedule_value="60"
    )
    harness.scheduler.sync()
    for _ in range(4):
        harness.scheduler._agents[agent]["next_fire"] = 0
        harness.scheduler._check_due_agents()

    saved = harness.manager.get_agent(agent)
    assert saved["status"] == "budget_exceeded"
    assert saved["total_cost"] == pytest.approx(0.06)
    assert engine.call_count == 2
    stopped = _events(harness, EventType.AGENT_BUDGET_EXCEEDED)
    assert [event.data["agent_name"] for event in stopped] == ["News"]


def test_raising_the_limit_starts_it_again(scenario_harness):
    harness = scenario_harness
    agent = _agent(harness, PaidEngine(1.0), max_cost=0.5)
    harness.executor.execute_tick(agent)
    harness.executor.execute_tick(agent)
    assert harness.manager.get_agent(agent)["total_runs"] == 1

    config = harness.manager.get_agent(agent)["config"]
    harness.manager.update_agent(agent, config={**config, "max_cost": 5})
    harness.scheduler.sync()
    assert harness.manager.get_agent(agent)["status"] == "idle"
    harness.executor.execute_tick(agent)
    assert harness.manager.get_agent(agent)["total_runs"] == 2


def test_a_run_that_fails_is_counted(scenario_harness):
    harness = scenario_harness
    engine = PaidEngine(0.2)
    agent = _agent(harness, engine, max_cost=0.1)

    def paid_then_broken(record):
        metered = harness.executor._toolkit_local.meter.wrap(engine)
        metered.generate(ASK, model="gpt-4o")
        raise FatalError("The provider refused the next step")

    harness.executor._run_with_retries = paid_then_broken
    harness.executor.execute_tick(agent)
    saved = harness.manager.get_agent(agent)
    assert saved["total_cost"] == pytest.approx(0.2)
    assert saved["status"] == "error"
    assert "refused the next step" in saved["summary_memory"]

    harness.executor.execute_tick(agent)
    saved = harness.manager.get_agent(agent)
    assert saved["status"] == "budget_exceeded"
    assert saved["total_cost"] == pytest.approx(0.2)


def test_a_free_model_costs_nothing(scenario_harness):
    harness = scenario_harness
    agent = _agent(harness, FakeEngine([{"content": "Done."}]), max_cost=0.01)
    harness.executor.execute_tick(agent)
    saved = harness.manager.get_agent(agent)
    assert (saved["status"], saved["total_cost"]) == ("idle", 0)
    assert saved["total_tokens"] == 15


def test_the_length_of_a_reply_is_not_a_limit_on_the_agent():
    assert not over_budget({"config": {"max_tokens": 10}, "total_tokens": 5000})
    assert over_budget({"config": {"max_total_tokens": 10}, "total_tokens": 5000})


@pytest.mark.parametrize("limit", [None, 0, "5", True, {}])
def test_an_unusable_limit_is_no_limit(limit):
    agent = {"config": {"max_cost": limit}, "total_cost": 100.0}
    assert not over_budget(agent)


def test_the_message_names_the_limit_that_was_passed():
    agent = {"name": "News", "config": {"max_cost": 2.5}, "total_cost": 3}
    assert "News has used up its budget of $2.50." in budget_message(agent)
    agent = {"name": "News", "config": {"max_total_tokens": 10}, "total_tokens": 11}
    assert "its token limit" in budget_message(agent)


# How an agent ends up after a run


@pytest.mark.parametrize("after", ["idle", "error", "needs_attention"])
def test_a_paused_agent_is_paused_again_after_a_run(tmp_path, after):
    manager = AgentManager(str(tmp_path / "a.db"))
    agent = manager.create_agent("A")["id"]
    manager.pause_agent(agent)
    manager.start_tick(agent)
    manager.end_tick(agent, after)
    assert manager.get_agent(agent)["status"] == "paused"

    manager.resume_agent(agent)
    manager.start_tick(agent)
    manager.end_tick(agent, after)
    assert manager.get_agent(agent)["status"] == after


def test_a_restart_during_a_run_leaves_a_paused_agent_paused(tmp_path):
    path = str(tmp_path / "a.db")
    manager = AgentManager(path)
    paused, idle = (manager.create_agent(name)["id"] for name in "AB")
    manager.pause_agent(paused)
    manager.start_tick(paused)
    manager.start_tick(idle)
    manager.close()

    manager = AgentManager(path, clear_stale_running=True)
    assert manager.get_agent(paused)["status"] == "paused"
    assert manager.get_agent(idle)["status"] == "idle"


def test_a_failing_run_does_not_bring_a_deleted_agent_back(tmp_path):
    manager = AgentManager(str(tmp_path / "a.db"))
    agent = manager.create_agent("A", config={"max_cost": 0.1})["id"]
    manager.start_tick(agent)
    manager.delete_agent(agent)
    manager.end_tick(agent, "error")
    manager.update_agent(agent, total_cost_increment=1.0)
    assert not manager.stop_if_over_budget(agent)
    assert manager.get_agent(agent)["status"] == "archived"


def test_a_database_from_before_opens(tmp_path):
    path = str(tmp_path / "a.db")
    manager = AgentManager(path)
    agent = manager.create_agent("Old", config={"budget": 5})["id"]
    manager.close()
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE managed_agents DROP COLUMN was_paused")

    manager = AgentManager(path)
    manager.start_tick(agent)
    manager.end_tick(agent)
    saved = manager.get_agent(agent)
    assert (saved["status"], saved["config"]) == ("idle", {"budget": 5})


# Streamed replies


async def _read(engine, stop_after=None, **kwargs):
    meter = SpendMeter()
    stream = meter.wrap(engine).stream_full(ASK, model="gpt-4o", **kwargs)
    seen = 0
    async for _ in stream:
        seen += 1
        if seen == stop_after:
            return meter.take(), stream, meter
    return meter.take(), stream, meter


@pytest.mark.asyncio
async def test_a_streamed_reply_uses_the_reported_cost():
    usage = {"prompt_tokens": 100, "completion_tokens": 20, "cost_usd": 0.4}
    engine = PaidEngine(0, [StreamChunk(content="Hi"), StreamChunk(usage=usage)])
    spend, _, _ = await _read(engine)
    assert (spend.cost, spend.input_tokens, spend.output_tokens) == (0.4, 100, 20)


@pytest.mark.asyncio
async def test_a_reply_closed_half_way_is_counted_once():
    engine = PaidEngine(0, [StreamChunk(content="word " * 200)] * 3)
    spend, stream, meter = await _read(engine, stop_after=1)
    assert spend.cost > 0
    assert 200 <= spend.output_tokens <= 300
    await stream.aclose()
    assert meter.take().cost == 0


@pytest.mark.asyncio
async def test_a_local_model_among_paid_ones_is_free():
    chunks = [StreamChunk(content="word " * 200)]
    paid, local = PaidEngine(0, chunks), PaidEngine(0, chunks)
    local.is_cloud = False
    paid.list_models = lambda: ["gpt-4o"]
    engine = MultiEngine([("paid", paid), ("local", local)])
    meter = SpendMeter()
    wrapped = meter.wrap(InstrumentedEngine(engine, EventBus()))
    for model, costs in (("fake-model", False), ("gpt-4o", True)):
        async for _ in wrapped.stream_full(ASK, model=model):
            pass
        spend = meter.take()
        assert spend.output_tokens == 250
        assert bool(spend.cost) is costs
