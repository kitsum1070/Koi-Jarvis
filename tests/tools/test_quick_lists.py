"""Agent tools for quick lists."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import pytest

from openjarvis.core.types import ToolCall
from openjarvis.quick_lists.service import QuickLists
from openjarvis.quick_lists.store import Repository
from openjarvis.security.capabilities import (
    DEFAULT_TOOL_CAPABILITIES,
    CapabilityPolicy,
    canonical_tool_capabilities,
)
from openjarvis.tools._stubs import ToolExecutor
from openjarvis.tools.quick_lists import (
    QuickListAddTool,
    QuickListCompleteTool,
    QuickListRenameTool,
    QuickListReopenTool,
    QuickListShowTool,
    build_quick_list_tools,
)


@pytest.fixture
def service(tmp_path):
    repo = Repository.open(tmp_path / "ql.db")
    yield QuickLists(repo, ZoneInfo("Europe/London"))
    repo.close()


def _tools(service):
    return {t.spec.name: t for t in build_quick_list_tools(service)}


def test_tool_names_and_capability_inventory(service) -> None:
    tools = _tools(service)
    assert set(tools) == {
        "quick_list_add",
        "quick_list_show",
        "quick_list_complete",
        "quick_list_reopen",
        "quick_list_rename",
    }
    assert DEFAULT_TOOL_CAPABILITIES["quick_list_show"] == ["memory:read"]
    for name in ("add", "complete", "reopen", "rename"):
        assert DEFAULT_TOOL_CAPABILITIES[f"quick_list_{name}"] == ["memory:write"]
    for name, tool in tools.items():
        assert canonical_tool_capabilities(tool) == DEFAULT_TOOL_CAPABILITIES[name]
        assert tool.spec.required_capabilities == DEFAULT_TOOL_CAPABILITIES[name]


def test_add_item_and_show_list(service) -> None:
    tools = _tools(service)
    added = tools["quick_list_add"].execute(title="oat milk", list="Shopping")
    assert added.success
    assert added.content == "Added #1 oat milk (shopping)"
    assert added.metadata["entry"]["list"] == "shopping"

    shown = tools["quick_list_show"].execute(list="shopping")
    assert shown.success
    assert shown.content == "Shopping\n#1 oat milk"
    assert "accommodation" in shown.metadata["lists"]


def test_add_without_list_is_a_task(service) -> None:
    result = _tools(service)["quick_list_add"].execute(title="Book dentist")
    assert result.content == "Added #1 Book dentist (tasks)"
    assert result.metadata["entry"]["kind"] == "task"


def test_complete_reopen_and_rename(service) -> None:
    tools = _tools(service)
    tools["quick_list_add"].execute(title="bred", list="shopping")
    assert tools["quick_list_rename"].execute(number=1, title="bread").content == (
        "Renamed to #1 bread (shopping)"
    )
    assert tools["quick_list_complete"].execute(number="#1").content == (
        "Done: #1 bread (shopping)"
    )
    again = tools["quick_list_complete"].execute(number=1)
    assert again.success and "already done" in again.content
    shown = tools["quick_list_show"].execute(list="shopping", include_completed=True)
    assert "[done " in shown.content
    assert tools["quick_list_reopen"].execute(number=1).content == (
        "Reopened #1 bread (shopping)"
    )


def test_errors_are_failed_results(service) -> None:
    tools = _tools(service)
    assert not tools["quick_list_add"].execute(title="   ").success
    missing = tools["quick_list_complete"].execute(number=9)
    assert not missing.success and "9" in missing.content
    assert not tools["quick_list_complete"].execute().success
    assert not tools["quick_list_rename"].execute(number=True, title="x").success


def test_executor_enforces_memory_capabilities(service) -> None:
    policy = CapabilityPolicy(default_deny=True)
    policy.grant("reader", "memory:read")
    executor = ToolExecutor(
        build_quick_list_tools(service),
        capability_policy=policy,
        agent_id="reader",
    )
    denied = executor.execute(
        ToolCall(id="1", name="quick_list_add", arguments='{"title": "x"}')
    )
    assert not denied.success
    allowed = executor.execute(ToolCall(id="2", name="quick_list_show", arguments="{}"))
    assert allowed.success


def test_tools_use_the_shared_service_by_default(monkeypatch, tmp_path) -> None:
    from openjarvis.quick_lists import service as service_module

    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    try:
        tool = QuickListAddTool()
        assert tool.execute(title="x").success
        assert (tmp_path / "quick_lists.db").exists()
    finally:
        service_module.close_shared()


def test_all_classes_are_exported() -> None:
    for cls in (
        QuickListAddTool,
        QuickListShowTool,
        QuickListCompleteTool,
        QuickListReopenTool,
        QuickListRenameTool,
    ):
        assert cls().spec.category == "memory"
