"""Which agent answers chat on a bound channel (``build_channel_agent``)."""

from __future__ import annotations

import gc
import logging
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi", reason="openjarvis[server] not installed")

# Agent classes are read from their modules at run time, never bound at import:
# other tests reload the agent modules, which replaces the class objects.
from openjarvis.agents import deep_research, monitor_operative, orchestrator, simple
from openjarvis.channels._stubs import ChannelStatus
from openjarvis.core.config import MemoryFilesConfig
from openjarvis.core.events import EventBus
from openjarvis.core.registry import AgentRegistry
from openjarvis.server.channel_restore import ChannelRuntime, build_channel_agent

TOKEN = "111111:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
KNOWLEDGE_TOOLS = ["knowledge_search", "knowledge_sql", "scan_chunks", "think"]
QUICK_LIST_TOOLS = [
    "quick_list_add",
    "quick_list_show",
    "quick_list_complete",
    "quick_list_reopen",
    "quick_list_rename",
]


class _NoToolsAgent(simple.SimpleAgent):
    """An agent type that cannot call tools and has no tool-loop fallback."""

    agent_id = "no_tools"
    supports_managed_tool_fallback = False


@pytest.fixture(autouse=True)
def _agent_types() -> None:
    # The suite clears every registry before each test.
    for name, cls in (
        ("monitor_operative", monitor_operative.MonitorOperativeAgent),
        ("deep_research", deep_research.DeepResearchAgent),
        ("orchestrator", orchestrator.OrchestratorAgent),
        ("simple", simple.SimpleAgent),
        ("no_tools", _NoToolsAgent),
    ):
        AgentRegistry.register_value(name, cls)


class FakeManager:
    def __init__(self, agents: Dict[str, Dict[str, Any]]) -> None:
        self.agents = agents
        self.bindings: Dict[str, List[Dict[str, Any]]] = {}

    def get_agent(self, agent_id: str) -> Optional[Dict[str, Any]]:
        return self.agents.get(agent_id)

    def list_agents(self) -> List[Dict[str, Any]]:
        return [{"id": agent_id} for agent_id in self.agents]

    def list_channel_bindings(self, agent_id: str) -> List[Dict[str, Any]]:
        return list(self.bindings.get(agent_id, []))


def _record(agent_id: str, agent_type: str = "monitor_operative", **config: Any):
    return {
        "id": agent_id,
        "name": agent_id,
        "agent_type": agent_type,
        "config": config,
    }


def _state(
    tmp_path: Path,
    *agents: Dict[str, Any],
    manager: Any = "default",
    knowledge_db: Optional[Path] = None,
) -> SimpleNamespace:
    if manager == "default":
        manager = FakeManager({a["id"]: a for a in agents})
    return SimpleNamespace(
        engine=MagicMock(name="engine"),
        model="server-model",
        bus=EventBus(),
        agent_manager=manager,
        capability_policy=None,
        rate_limiter=None,
        config=None,
        memory_backend=MagicMock(name="memory"),
        channel_bridge=None,
        knowledge_db_path=str(knowledge_db or tmp_path / "missing-knowledge.db"),
        # No MCP servers: skip discovery.
        _mcp_tools_cache=([], {}),
    )


def _tool_names(agent: Any) -> List[str]:
    return [tool.spec.name for tool in agent._tools]


def _knowledge_db(tmp_path: Path) -> Path:
    from openjarvis.connectors.store import KnowledgeStore

    path = tmp_path / "knowledge.db"
    store = KnowledgeStore(str(path))
    store.store("oat milk is on the shopping list", source="test", doc_type="note")
    store.close()
    return path


class TestChosenAgent:
    def test_chosen_type_and_tools_are_used(self, tmp_path):
        record = _record(
            "a1",
            "orchestrator",
            tools=["quick_list_add", "reminder_set", "open_on_pc"],
            model="agent-model",
        )
        agent = build_channel_agent(_state(tmp_path, record), "a1")

        assert type(agent) is orchestrator.OrchestratorAgent
        assert _tool_names(agent) == ["quick_list_add", "reminder_set", "open_on_pc"]
        assert agent._model == "agent-model"
        assert agent._executor._agent_id == "a1"
        # Nobody can approve a tool prompt from a chat app.
        assert agent._executor._interactive is True
        assert agent._executor._confirm_callback("run it?") is True

    def test_wizard_agent_with_picked_tools_keeps_its_type(self, tmp_path):
        # The Agents wizard stores monitor_operative plus the ticked tools.
        record = _record(
            "a1", tools=["quick_list_add", "quick_list_show", "igdigest_list"]
        )
        agent = build_channel_agent(_state(tmp_path, record), "a1")

        assert type(agent) is monitor_operative.MonitorOperativeAgent
        assert _tool_names(agent) == [
            "quick_list_add",
            "quick_list_show",
            "igdigest_list",
        ]
        assert agent._model == "server-model"

    def test_comma_separated_tools_are_accepted(self, tmp_path):
        record = _record("a1", "orchestrator", tools="think, quick_list_add")
        agent = build_channel_agent(_state(tmp_path, record), "a1")
        assert _tool_names(agent) == ["think", "quick_list_add"]

    def test_deep_research_gets_its_knowledge_tools_plus_chosen_ones(self, tmp_path):
        db = _knowledge_db(tmp_path)
        record = _record("a1", "deep_research", tools=["quick_list_add"])
        agent = build_channel_agent(_state(tmp_path, record, knowledge_db=db), "a1")

        assert type(agent) is deep_research.DeepResearchAgent
        assert _tool_names(agent) == [*KNOWLEDGE_TOOLS, "quick_list_add"]
        scan = next(t for t in agent._tools if t.spec.name == "scan_chunks")
        assert scan._model == "server-model"

        # The knowledge store must stay open for as long as the channel runs.
        gc.collect()
        sql = next(t for t in agent._tools if t.spec.name == "knowledge_sql")
        result = sql.execute(query="SELECT COUNT(*) AS n FROM knowledge_chunks")
        assert result.success, result.content

    def test_settings_from_the_agent_are_applied(self, tmp_path):
        record = _record(
            "a1",
            "orchestrator",
            tools=["think"],
            max_turns=3,
            temperature=0.2,
            max_tokens=777,
            system_prompt="Answer in one line.",
        )
        agent = build_channel_agent(_state(tmp_path, record), "a1")

        assert agent._max_turns == 3
        assert agent._temperature == 0.2
        assert agent._max_tokens == 777
        assert agent._system_prompt == "Answer in one line."

    def test_persona_is_added_without_losing_the_agents_prompt(self, tmp_path):
        (tmp_path / "SOUL.md").write_text("Speak British English.", encoding="utf-8")
        app_config = SimpleNamespace(
            agent=SimpleNamespace(default_system_prompt="Default prompt."),
            memory_files=MemoryFilesConfig(
                soul_path=str(tmp_path / "SOUL.md"),
                memory_path=str(tmp_path / "MEMORY.md"),
                user_path=str(tmp_path / "USER.md"),
            ),
            system_prompt=None,
        )
        record = _record(
            "a1", "orchestrator", tools=["think"], system_prompt="Answer briefly."
        )
        state = _state(tmp_path, record)
        state.config = app_config
        prompt = build_channel_agent(state, "a1")._prompt_builder.build()
        assert "Answer briefly." in prompt
        assert "Speak British English." in prompt

        # deep_research writes its own research prompt, which a builder would
        # replace, so it gets none (as in the main chat).
        state = _state(tmp_path, _record("a2", "deep_research", tools=["think"]))
        state.config = app_config
        assert build_channel_agent(state, "a2")._prompt_builder is None

    def test_tool_less_type_with_tools_runs_them_through_a_tool_loop(self, tmp_path):
        record = _record("a1", "simple", tools=["quick_list_add"])
        agent = build_channel_agent(_state(tmp_path, record), "a1")

        assert type(agent) is orchestrator.OrchestratorAgent
        assert _tool_names(agent) == ["quick_list_add"]

    def test_chosen_type_without_tools_is_honoured(self, tmp_path):
        record = _record("a1", "simple")
        agent = build_channel_agent(_state(tmp_path, record), "a1")
        assert type(agent) is simple.SimpleAgent

    def test_type_that_cannot_use_tools_is_still_honoured(self, tmp_path, caplog):
        record = _record("a1", "no_tools", tools=["quick_list_add"])
        with caplog.at_level(logging.WARNING):
            agent = build_channel_agent(_state(tmp_path, record), "a1")

        assert type(agent) is _NoToolsAgent
        assert "cannot use tools" in caplog.text

    def test_mcp_tools_follow_the_agent_setting(self, tmp_path):
        mcp_tool = MagicMock()
        mcp_tool.spec.name = "mcp_weather"
        mcp_tool.to_openai_function.return_value = {
            "type": "function",
            "function": {"name": "mcp_weather", "parameters": {}},
        }

        with_mcp = _state(tmp_path, _record("a1", "orchestrator", tools=["think"]))
        with_mcp._mcp_tools_cache = ([], {"mcp_weather": mcp_tool})
        agent = build_channel_agent(with_mcp, "a1")
        assert _tool_names(agent) == ["think", "mcp_weather"]

        without = _state(
            tmp_path, _record("a1", "orchestrator", tools=["think"], mcp_tools=False)
        )
        without._mcp_tools_cache = ([], {"mcp_weather": mcp_tool})
        assert _tool_names(build_channel_agent(without, "a1")) == ["think"]


class TestDefaultAgent:
    def _assert_default(self, agent: Any, knowledge: bool = False) -> None:
        assert type(agent) is deep_research.DeepResearchAgent
        expected = [*KNOWLEDGE_TOOLS] if knowledge else []
        assert _tool_names(agent) == [*expected, *QUICK_LIST_TOOLS]

    def test_agent_left_at_creation_defaults_keeps_the_default(self, tmp_path):
        record = _record("a1", tools=[])
        self._assert_default(build_channel_agent(_state(tmp_path, record), "a1"))

    def test_unknown_agent_keeps_the_default(self, tmp_path):
        self._assert_default(build_channel_agent(_state(tmp_path), "gone"))

    def test_no_agent_manager_keeps_the_default(self, tmp_path):
        state = _state(tmp_path, manager=None)
        self._assert_default(build_channel_agent(state, "a1"))

    def test_unreadable_agent_keeps_the_default(self, tmp_path):
        manager = MagicMock()
        manager.get_agent.side_effect = RuntimeError("database is locked")
        state = _state(tmp_path, manager=manager)
        self._assert_default(build_channel_agent(state, "a1"))

    def test_unregistered_type_keeps_the_default(self, tmp_path, caplog):
        record = _record("a1", "retired_type", tools=["think"])
        with caplog.at_level(logging.WARNING):
            agent = build_channel_agent(_state(tmp_path, record), "a1")
        self._assert_default(agent)
        assert "retired_type" in caplog.text

    def test_default_includes_knowledge_tools_with_the_served_model(self, tmp_path):
        db = _knowledge_db(tmp_path)
        state = _state(tmp_path, _record("a1"), knowledge_db=db)
        agent = build_channel_agent(state, "a1")

        self._assert_default(agent, knowledge=True)
        scan = next(t for t in agent._tools if t.spec.name == "scan_chunks")
        assert scan._model == "server-model"

    def test_no_engine_means_no_agent(self, tmp_path):
        state = _state(tmp_path, _record("a1", "orchestrator", tools=["think"]))
        state.engine = None
        assert build_channel_agent(state, "a1") is None


# ---------------------------------------------------------------------------
# A real Telegram binding start uses the bound agent's own setup
# ---------------------------------------------------------------------------


class FakeTelegram:
    channel_id = "telegram"

    def __init__(self, bot_token: str = "", **kwargs: Any) -> None:
        self._token = bot_token
        self._status = ChannelStatus.DISCONNECTED
        self.handlers: List[Callable] = []

    def connect(self) -> None:
        self._status = ChannelStatus.CONNECTED

    def disconnect(self) -> None:
        self._status = ChannelStatus.DISCONNECTED

    def status(self) -> ChannelStatus:
        return self._status

    def on_message(self, handler: Callable) -> None:
        self.handlers.append(handler)

    def send(self, *args: Any, **kwargs: Any) -> bool:
        return True


def _wait_for(predicate: Callable[[], bool], timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached in time")


def test_telegram_binding_chats_with_the_bound_agents_setup(tmp_path):
    record = _record("a1", "orchestrator", tools=["quick_list_add", "reminder_set"])
    state = _state(tmp_path, record)
    state.agent_manager.bindings["a1"] = [
        {
            "id": "tg",
            "agent_id": "a1",
            "channel_type": "telegram",
            "config": {"bot_token": TOKEN, "allowed_chat_ids": "42"},
        }
    ]
    state.sendblue_channel = None
    runtime = ChannelRuntime(
        state,
        settle_seconds=0.01,
        health_interval=0.01,
        telegram_probe=lambda token: None,
        telegram_factory=FakeTelegram,
        stale_slack_cleanup=lambda: None,
    )
    try:
        runtime.restore_all()
        _wait_for(lambda: (runtime.status("tg") or {}).get("state") == "connected")
        agent = state.channel_bridge._channel_agents["telegram"].current()
        assert type(agent) is orchestrator.OrchestratorAgent
        assert _tool_names(agent) == ["quick_list_add", "reminder_set"]
    finally:
        runtime.shutdown()
