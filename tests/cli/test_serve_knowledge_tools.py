"""``jarvis serve`` must hand the knowledge store to knowledge_search.

The served agent built knowledge_search with no store, so every call
answered "No knowledge store configured." even with knowledge.db present.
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


def _serve_agent(config, monkeypatch):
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
        return MagicMock(name="app")

    with (
        patch("openjarvis.server.app.create_app", side_effect=_capture_create_app),
        patch("openjarvis.server.daemon.run_server", lambda *a, **k: None),
    ):
        result = CliRunner().invoke(
            cli, ["serve", "--agent", "orchestrator"], catch_exceptions=False
        )
    assert result.exit_code == 0, result.output
    return captured["agent"]


def test_served_knowledge_search_reads_the_knowledge_store(tmp_path, monkeypatch):
    from openjarvis.agents.orchestrator import OrchestratorAgent
    from openjarvis.connectors.store import KnowledgeStore
    from openjarvis.core.config import JarvisConfig
    from openjarvis.core.registry import AgentRegistry, ToolRegistry
    from openjarvis.tools.knowledge_search import KnowledgeSearchTool

    if not AgentRegistry.contains("orchestrator"):
        AgentRegistry.register_value("orchestrator", OrchestratorAgent)
    if not ToolRegistry.contains("knowledge_search"):
        ToolRegistry.register_value("knowledge_search", KnowledgeSearchTool)

    monkeypatch.setattr("openjarvis.core.config.DEFAULT_CONFIG_DIR", tmp_path)
    with KnowledgeStore(str(tmp_path / "knowledge.db")) as seed:
        seed.store(
            "The NLP coursework is due on Friday at noon.",
            source="gmail",
            doc_type="email",
            title="NLP coursework deadline",
        )

    config = JarvisConfig()
    config.server.host = "127.0.0.1"
    config.server.port = 8124
    config.intelligence.default_model = "test-model"
    config.tools.enabled = "knowledge_search"
    config.memory.db_path = str(tmp_path / "memory.db")
    config.telemetry.enabled = False
    config.agent_manager.enabled = False
    config.sessions.enabled = False
    config.channel.enabled = False
    config.skills.enabled = False
    config.agent.context_from_memory = False

    agent = _serve_agent(config, monkeypatch)

    tools = [t for t in agent._tools if t.spec.name == "knowledge_search"]
    assert tools, "knowledge_search was not given to the served agent"
    result = tools[0].execute(query="coursework deadline")
    assert result.success, result.content
    assert "NLP coursework deadline" in result.content
