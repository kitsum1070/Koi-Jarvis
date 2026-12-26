"""Changing the schedule, budget and tools of a saved agent."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.agents.manager import AgentManager
from openjarvis.agents.scheduler import AgentScheduler
from openjarvis.core.tool_selection import FILE_ONLY
from openjarvis.server.agent_manager_routes import create_agent_manager_router


class Agents:
    def __init__(self, path) -> None:
        self.manager = AgentManager(db_path=str(path))
        self.ran: list[str] = []
        self.scheduler = AgentScheduler(self.manager, self)
        app = FastAPI()
        app.state.agent_scheduler = self.scheduler
        for router in create_agent_manager_router(self.manager):
            app.include_router(router)
        self.client = TestClient(app)

    def execute_tick(self, agent_id: str) -> None:
        self.ran.append(agent_id)

    def add(self, **config) -> str:
        agent = self.manager.create_agent(name="A", config=config)
        self.scheduler.register_agent(agent["id"])
        return agent["id"]

    def edit(self, agent_id: str, **changes):
        config = {**self.manager.get_agent(agent_id)["config"], **changes}
        return self.client.patch(
            f"/v1/managed-agents/{agent_id}", json={"config": config}
        )

    def config(self, agent_id: str) -> dict:
        return self.manager.get_agent(agent_id)["config"]

    def next_run(self, agent_id: str) -> float:
        return self.scheduler._agents[agent_id]["next_fire"]


@pytest.fixture
def agents(tmp_path):
    made = Agents(tmp_path / "agents.db")
    yield made
    made.manager.close()


def test_a_new_schedule_applies_without_a_restart(agents):
    agent = agents.add(schedule_type="manual")
    assert agents.next_run(agent) == float("inf")

    response = agents.edit(agent, schedule_type="interval", schedule_value="600")
    assert response.status_code == 200
    assert agents.next_run(agent) == pytest.approx(time.time() + 600, abs=30)

    agents.edit(agent, schedule_type="manual", schedule_value=None)
    assert agents.next_run(agent) == float("inf")


def test_other_changes_do_not_restart_the_wait(agents):
    agent = agents.add(schedule_type="interval", schedule_value="600")
    due = agents.next_run(agent)
    assert agents.edit(agent, instruction="Read the news").status_code == 200
    assert agents.next_run(agent) == due


def test_a_schedule_changed_during_a_run_is_kept(agents):
    agent = agents.add(schedule_type="interval", schedule_value="60")
    agents.scheduler._agents[agent]["next_fire"] = 0

    def edit_while_running(agent_id):
        agents.edit(agent_id, schedule_value="7200")

    agents.execute_tick = edit_while_running
    agents.scheduler._check_due_agents()

    assert agents.next_run(agent) == pytest.approx(time.time() + 7200, abs=30)


@pytest.mark.parametrize(
    "change",
    [
        {"schedule_type": "cron", "schedule_value": "every day"},
        {"schedule_type": "cron", "schedule_value": ""},
        {"schedule_type": "cron", "schedule_value": "0 9 * * *", "timezone": "Nope"},
        {"schedule_type": "interval", "schedule_value": "0"},
        {"schedule_type": "interval", "schedule_value": None},
        {"schedule_type": "sometimes"},
        {"max_cost": -1},
        {"max_cost": "5"},
    ],
)
def test_refuses_what_could_not_run(agents, change):
    agent = agents.add(schedule_type="interval", schedule_value="600")
    before, due = agents.config(agent), agents.next_run(agent)
    assert agents.edit(agent, **change).status_code == 400
    assert agents.config(agent) == before
    assert agents.next_run(agent) == due


def test_an_ordinary_tool_can_be_switched_on(agents):
    agent = agents.add(tools=["think"])
    assert agents.edit(agent, tools=["think", "weather"]).status_code == 200
    assert agents.config(agent)["tools"] == ["think", "weather"]


@pytest.mark.parametrize(
    "tools",
    [
        *(["think", name] for name in FILE_ONLY),
        ["browser"],
        "think,shell_exec",
        [{"type": "function", "function": {"name": "shell_exec"}}],
        ["no_such_tool"],
    ],
)
def test_a_tool_that_skips_approval_cannot_be_switched_on(agents, tools):
    agent = agents.add(tools=["think"])
    response = agents.edit(agent, tools=tools)
    assert response.status_code == 403
    assert agents.config(agent)["tools"] == ["think"]


def test_tools_from_mcp_servers_cannot_be_switched_on(agents):
    agent = agents.add(mcp_tools=False)
    assert agents.edit(agent, mcp_tools=True).status_code == 403
    assert agents.edit(agent, instruction="Hello").status_code == 200


def test_a_tool_the_agent_already_has_can_stay_or_go(agents):
    agent = agents.add(tools=["shell_exec", "browser"])
    kept = ["shell_exec", "browser", "weather"]
    assert agents.edit(agent, tools=kept).status_code == 200
    assert agents.edit(agent, tools=["browser_click"]).status_code == 200
    assert agents.edit(agent, tools=["shell_exec"]).status_code == 403


def test_a_higher_budget_lets_a_stopped_agent_run_again(agents):
    agent = agents.add(max_cost=1, schedule_type="interval", schedule_value="600")
    agents.scheduler._agents[agent]["next_fire"] = 0
    agents.manager.update_agent(agent, total_cost_increment=2, status="budget_exceeded")

    assert agents.edit(agent, max_cost=1.5).json()["status"] == "budget_exceeded"
    assert agents.edit(agent, max_cost=3).json()["status"] == "idle"
    agents.scheduler._check_due_agents()
    assert agents.ran == []
    assert agents.next_run(agent) > time.time()


def test_a_paused_agent_stays_paused(agents):
    agent = agents.add(max_cost=1)
    agents.manager.pause_agent(agent)
    assert agents.edit(agent, max_cost=3).json()["status"] == "paused"


@pytest.mark.parametrize("action", ["recover", "run", "resume"])
def test_starting_an_agent_again_restores_its_schedule(agents, action):
    config = {"schedule_type": "interval", "schedule_value": "600"}
    agent = agents.manager.create_agent(name="A", config=config)["id"]
    agents.manager.update_agent(agent, status="error")
    assert agents.client.post(f"/v1/managed-agents/{agent}/{action}").is_success
    assert agents.next_run(agent) == pytest.approx(time.time() + 600, abs=30)


def test_an_agent_with_an_unreadable_schedule_says_so(agents):
    config = {"schedule_type": "cron", "schedule_value": "9am every day"}
    broken = agents.manager.create_agent(name="Broken", config=config)["id"]
    working = agents.add(schedule_type="cron", schedule_value="0 9 * * *")
    listed = agents.client.get("/v1/managed-agents").json()["agents"]
    assert {agent["id"]: bool(agent["schedule_problem"]) for agent in listed} == {
        broken: True,
        working: False,
    }
    fixed = agents.edit(broken, schedule_value="0 9 * * *").json()
    assert fixed["schedule_problem"] == ""
    assert broken in agents.scheduler.registered_agents


def _change(agents, agent, **changes):
    return agents.client.patch(f"/v1/managed-agents/{agent}", json=changes)


OLD_FORMS = [
    ["think", "shell_exec"],
    "think, shell_exec",
    [{"type": "function", "function": {"name": "think", "x": 1}}, "shell_exec"],
]


@pytest.mark.parametrize("tools", OLD_FORMS)
def test_two_pages_can_change_different_settings(agents, tools):
    agent = agents.add(tools=tools, instruction="Old", note="kept", max_cost=1)
    # Both pages loaded the agent before either saved.
    for changes in (
        {"config_changes": {"instruction": "New"}},
        {"tools_on": ["weather"], "config_changes": {"max_cost": 2}},
        {"tools_off": ["shell_exec"], "config_changes": {"model": "m"}},
        {"config_changes": {"schedule_type": "interval", "schedule_value": "600"}},
    ):
        assert _change(agents, agent, **changes).status_code == 200
    saved = agents.config(agent)
    think = tools[0] if isinstance(tools, list) else "think"
    assert saved == {
        "tools": [think, "weather"],
        "instruction": "New",
        "note": "kept",
        "max_cost": 2,
        "model": "m",
        "schedule_type": "interval",
        "schedule_value": "600",
    }
    assert agents.next_run(agent) == pytest.approx(time.time() + 600, abs=30)


def test_null_removes_a_setting(agents):
    agent = agents.add(budget=5, tools=[])
    changes = {"budget": None, "max_cost": 5, "never_there": None}
    _change(agents, agent, config_changes=changes)
    assert agents.config(agent) == {"max_cost": 5, "tools": []}


def test_an_empty_change_leaves_the_settings_alone(agents):
    agent = agents.add(tools="think", budget=5)
    _change(agents, agent, config_changes={}, tools_on=[], tools_off=[])
    assert agents.config(agent) == {"tools": "think", "budget": 5}


@pytest.mark.parametrize(
    "changes",
    [
        {"tools_on": ["shell_exec"]},
        {"tools_on": ["browser"]},
        {"config_changes": {"tools": ["shell_exec"]}},
        {"config_changes": {"max_cost": -1}},
        {"config_changes": {"schedule_type": "cron", "schedule_value": "9am"}},
    ],
)
def test_a_single_change_gets_the_same_checks(agents, changes):
    agent = agents.add(tools=["think"])
    assert _change(agents, agent, **changes).status_code in (400, 403)
    assert agents.config(agent) == {"tools": ["think"]}


@pytest.fixture
def coding_type():
    from openjarvis.agents.claude_code import ClaudeCodeAgent
    from openjarvis.core.registry import AgentRegistry

    AgentRegistry.register_value("claude_code", ClaudeCodeAgent)


@pytest.mark.parametrize("value", [0, None, "", "no", []])
def test_only_false_switches_mcp_tools_off(agents, value):
    created = agents.client.post(
        "/v1/managed-agents", json={"name": "A", "config": {"mcp_tools": value}}
    )
    assert created.status_code == 403
    agent = agents.add(mcp_tools=False)
    assert agents.edit(agent, mcp_tools=value).status_code == 403
    assert agents.config(agent) == {"mcp_tools": False}


def test_a_type_that_runs_code_cannot_be_set_up_here(agents, coding_type):
    created = agents.client.post(
        "/v1/managed-agents", json={"name": "A", "agent_type": "claude_code"}
    )
    assert created.status_code == 400
    assert "runs code without asking" in created.json()["detail"]
    agent = agents.add()
    assert _change(agents, agent, agent_type="claude_code").status_code == 400


def test_an_existing_agent_that_runs_code_can_still_be_edited(agents, coding_type):
    agent = agents.manager.create_agent("Coder", agent_type="claude_code")["id"]
    changes = {"agent_type": "claude_code", "config_changes": {"instruction": "Hi"}}
    assert _change(agents, agent, **changes).status_code == 200
    assert agents.manager.get_agent(agent)["agent_type"] == "claude_code"
