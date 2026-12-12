"""quick_list_add with the list names the model uses for tasks."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import pytest

from openjarvis.quick_lists.service import QuickLists
from openjarvis.quick_lists.store import Repository
from openjarvis.tools.quick_lists import build_quick_list_tools


@pytest.fixture
def tools(tmp_path):
    repo = Repository.open(tmp_path / "ql.db")
    service = QuickLists(repo, ZoneInfo("Europe/London"))
    yield {t.spec.name: t for t in build_quick_list_tools(service)}
    repo.close()


def test_add_to_tasks_is_found_by_show_tasks(tools) -> None:
    # The call the model made on 2026-11-22 for "Remind me to cook dinner at 1630".
    added = tools["quick_list_add"].execute(title="cook dinner at 1630", list="tasks")
    assert added.success
    assert added.content == "Added #1 cook dinner at 1630 (tasks)"
    assert added.metadata["entry"]["kind"] == "task"
    assert added.metadata["entry"]["list"] is None

    shown = tools["quick_list_show"].execute(list="tasks")
    assert shown.content == "Tasks\n#1 cook dinner at 1630"
    assert "tasks" not in shown.metadata["lists"]


@pytest.mark.parametrize("name", ["task list", "my tasks", "my to-do list"])
def test_add_to_a_task_list_is_found_by_show_tasks(tools, name: str) -> None:
    added = tools["quick_list_add"].execute(title="book the dentist", list=name)
    assert added.success
    assert added.metadata["entry"]["kind"] == "task"
    assert tools["quick_list_show"].execute(list="tasks").content == (
        "Tasks\n#1 book the dentist"
    )
    assert tools["quick_list_show"].execute(list=name).content == (
        "Tasks\n#1 book the dentist"
    )


def test_add_to_shopping_list_is_found_by_show_shopping(tools) -> None:
    tools["quick_list_add"].execute(title="milk", list="shopping")
    added = tools["quick_list_add"].execute(title="bread", list="my shopping list")
    assert added.content == "Added #2 bread (shopping)"
    shown = tools["quick_list_show"].execute(list="shopping")
    assert shown.content == "Shopping\n#1 milk\n#2 bread"
    assert "shopping list" not in shown.metadata["lists"]


def test_add_to_done_is_a_failed_result(tools) -> None:
    result = tools["quick_list_add"].execute(title="milk", list="done")
    assert not result.success
    assert "completed entries" in result.content
