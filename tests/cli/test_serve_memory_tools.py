"""``jarvis serve`` must hand the memory backend to the agent's memory tools.

The agent's tools used to be built before the memory backend existed, so
``memory_search`` on the served agent always answered "No memory backend
configured." and Jarvis could not look anything up in the indexed notes.
"""

from __future__ import annotations

import importlib
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from openjarvis.cli import cli

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

serve_mod = importlib.import_module("openjarvis.cli.serve")


def test_served_agent_memory_search_has_the_backend(tmp_path, monkeypatch):
    from openjarvis.agents.orchestrator import OrchestratorAgent
    from openjarvis.core.config import JarvisConfig
    from openjarvis.core.registry import AgentRegistry, MemoryRegistry, ToolRegistry
    from openjarvis.tools.storage.sqlite import SQLiteMemory
    from openjarvis.tools.storage_tools import MemorySearchTool

    # conftest clears registries per test; register what this test needs.
    if not AgentRegistry.contains("orchestrator"):
        AgentRegistry.register_value("orchestrator", OrchestratorAgent)
    if not ToolRegistry.contains("memory_search"):
        ToolRegistry.register_value("memory_search", MemorySearchTool)
    if not MemoryRegistry.contains("sqlite"):
        MemoryRegistry.register_value("sqlite", SQLiteMemory)

    config = JarvisConfig()
    config.server.host = "127.0.0.1"
    config.server.port = 8123
    config.intelligence.default_model = "test-model"
    config.tools.enabled = "memory_search"
    config.memory.default_backend = "sqlite"
    config.memory.db_path = str(tmp_path / "memory.db")
    config.telemetry.enabled = False
    config.agent_manager.enabled = False
    config.sessions.enabled = False
    config.channel.enabled = False
    config.skills.enabled = False
    config.agent.context_from_memory = False

    engine = MagicMock()
    engine.list_models.return_value = ["test-model"]
    engine.health.return_value = True
    engine.engine_id = "mock"
    monkeypatch.setattr(serve_mod, "load_config", lambda *a, **k: config)
    monkeypatch.setattr(serve_mod, "get_engine", lambda *a, **k: ("mock", engine))
    monkeypatch.setattr(serve_mod, "discover_engines", lambda *a, **k: {})
    monkeypatch.setattr(serve_mod, "discover_models", lambda *a, **k: {})
    sec = MagicMock()
    sec.engine = engine
    sec.capability_policy = None
    sec.audit_logger = None
    monkeypatch.setattr("openjarvis.security.setup_security", lambda *a, **k: sec)

    captured: dict = {}

    def _capture_create_app(*args, **kwargs):
        captured["agent"] = kwargs.get("agent")
        captured["memory_backend"] = kwargs.get("memory_backend")
        return MagicMock(name="app")

    with (
        patch("openjarvis.server.app.create_app", side_effect=_capture_create_app),
        patch("openjarvis.server.daemon.run_server", lambda *a, **k: None),
    ):
        result = CliRunner().invoke(
            cli, ["serve", "--agent", "orchestrator"], catch_exceptions=False
        )

    assert result.exit_code == 0, result.output
    agent = captured["agent"]
    tools = [t for t in agent._tools if t.spec.name == "memory_search"]
    assert tools, "memory_search was not given to the served agent"
    assert captured["memory_backend"] is not None
    assert tools[0]._backend is captured["memory_backend"]
