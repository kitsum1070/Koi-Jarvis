"""Agent tools for quick lists."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import pytest

from openjarvis.core.types import ToolCall
from openjarvis.quick_lists.entries import Kind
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


@pytest.mark.parametrize("name", ["購物", "購物清單", "购物清单", "我嘅購物清單"])
def test_the_shopping_list_is_one_list_in_both_languages(service, name: str) -> None:
    tools = _tools(service)
    tools["quick_list_add"].execute(title="牛奶", list=name)
    tools["quick_list_add"].execute(title="eggs", list="shopping")
    for shown in (name, "shopping"):
        content = tools["quick_list_show"].execute(list=shown).content
        assert "牛奶" in content and "eggs" in content


def test_a_chinese_list_from_before_is_still_found(service) -> None:
    service.repository.add(Kind.ITEM, "牛奶", "購物清單")
    service.repository.add(Kind.ITEM, "交電費", "任務")
    show = _tools(service)["quick_list_show"]
    for name in ("購物清單", "shopping"):
        assert "牛奶" in show.execute(list=name).content
    for name in ("任務", "tasks"):
        assert "交電費" in show.execute(list=name).content
    assert "牛奶" not in show.execute(list="tasks").content


def test_other_chinese_lists_keep_their_names(service) -> None:
    tools = _tools(service)
    tools["quick_list_add"].execute(title="護照", list="旅行清單")
    tools["quick_list_add"].execute(title="交電費", list="待辦事項")
    assert "護照" in tools["quick_list_show"].execute(list="旅行清單").content
    assert "交電費" in tools["quick_list_show"].execute(list="tasks").content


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


def test_an_entry_is_known_by_its_title(service) -> None:
    """A question about a call names the entry, never its number."""
    from openjarvis.core.types import ToolCall
    from openjarvis.tools._stubs import ToolExecutor

    tools = _tools(service)
    tools["quick_list_add"].execute(title="oat milk", list="shopping")
    executor = ToolExecutor(list(tools.values()))

    def known_as(name: str, arguments: str) -> str:
        return executor.known_as(ToolCall(id="c", name=name, arguments=arguments))

    assert known_as("quick_list_complete", '{"number": 1}') == "oat milk"
    assert known_as("quick_list_rename", '{"number": "#1", "title": "x"}') == "oat milk"
    assert known_as("quick_list_complete", '{"number": 7}') == ""
    assert known_as("quick_list_complete", "not json") == ""
    assert known_as("quick_list_add", '{"title": "eggs"}') == ""
    assert known_as("quick_list_show", "{}") == ""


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


def test_no_entry_is_called_by_the_letter_of_the_examples(service) -> None:
    """The description says 'add X to shopping', and a model may copy it."""
    add = _tools(service)["quick_list_add"]
    for title in ("X", " X "):
        result = add.execute(title=title, list="shopping")
        assert not result.success and "only stands for" in result.content
    assert not service.repository.list_entries()
    assert add.execute(title="X-ray appointment").success
