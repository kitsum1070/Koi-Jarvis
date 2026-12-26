"""Settings, ``/add`` parsing, rendering and command replies."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from openjarvis.quick_lists.entries import Kind, State, ValidationError
from openjarvis.quick_lists.service import (
    ConfigError,
    QuickLists,
    QuickListSettings,
    canonical_list_name,
    close_shared,
    get_quick_lists,
    parse_add_text,
    parse_number,
)
from openjarvis.quick_lists.store import EntryNotFound


class TestSettings:
    def test_defaults(self, monkeypatch, tmp_path: Path) -> None:
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
        settings = QuickListSettings.from_values()
        assert settings.timezone.key == "Europe/London"
        assert settings.db_path == tmp_path / "quick_lists.db"

    def test_unknown_timezone_is_rejected(self) -> None:
        with pytest.raises(ConfigError, match="Mars/Olympus"):
            QuickListSettings.from_values(timezone="Mars/Olympus")

    def test_values_from_config_section(self, tmp_path: Path) -> None:
        config = SimpleNamespace(
            tools=SimpleNamespace(
                quick_lists=SimpleNamespace(
                    timezone="Europe/Paris", db_path=str(tmp_path / "ql.db")
                )
            )
        )
        settings = QuickListSettings.from_config(config)
        assert settings.timezone.key == "Europe/Paris"
        assert settings.db_path == tmp_path / "ql.db"

    def test_config_dataclass_has_the_section(self) -> None:
        from openjarvis.core.config import JarvisConfig

        section = JarvisConfig().tools.quick_lists
        assert section.timezone == "Europe/London"
        assert section.db_path == ""

    def test_shared_service_is_reused_per_path(self, tmp_path: Path) -> None:
        settings = QuickListSettings.from_values(db_path=str(tmp_path / "a.db"))
        try:
            first = get_quick_lists(settings=settings)
            assert get_quick_lists(settings=settings) is first
        finally:
            close_shared()


class TestParsing:
    def test_plain_text_is_a_task(self) -> None:
        req = parse_add_text("Book dentist")
        assert (req.kind, req.list_name, req.title) == (Kind.TASK, None, "Book dentist")

    def test_prefix_names_the_list(self) -> None:
        req = parse_add_text("Shopping: oat milk")
        assert (req.kind, req.list_name, req.title) == (
            Kind.ITEM,
            "shopping",
            " oat milk",
        )

    def test_multi_word_list_name(self) -> None:
        assert parse_add_text("date ideas: picnic").list_name == "date ideas"

    def test_long_prefix_is_part_of_the_title(self) -> None:
        req = parse_add_text("remember to ask the landlord: boiler")
        assert req.kind is Kind.TASK
        assert req.title == "remember to ask the landlord: boiler"

    def test_task_prefix_keeps_a_colon_in_the_title(self) -> None:
        req = parse_add_text("task: Call Bob: invoice")
        assert (req.kind, req.title) == (Kind.TASK, " Call Bob: invoice")

    def test_urls_are_not_list_names(self) -> None:
        assert parse_add_text("https://example.com").kind is Kind.TASK

    def test_numbers(self) -> None:
        assert parse_number("#12") == 12
        assert parse_number(" 7 ") == 7
        with pytest.raises(ValueError):
            parse_number("milk")


class TestCommands:
    def test_add_and_list_show_stable_numbers(self, lists: QuickLists) -> None:
        assert lists.handle_command("/add", "shopping: oat milk") == (
            "Added #1 oat milk (shopping)"
        )
        assert lists.handle_command("/add", "shopping: bread") == (
            "Added #2 bread (shopping)"
        )
        lists.handle_command("/done", "1")
        assert lists.handle_command("/list", "shopping") == "Shopping\n#2 bread"

    def test_an_open_entry_is_not_added_twice(self, lists: QuickLists) -> None:
        lists.handle_command("/add", "shopping: oat milk")
        again = lists.handle_command("/add", "Shopping:  Oat  Milk")
        assert again == (
            "Already on the list, so not added again: #1 oat milk (shopping)"
        )
        # On another list, as a task or once ticked off, it is another entry.
        assert lists.handle_command("/add", "oat milk") == "Added #2 oat milk (tasks)"
        assert "Added #3" in lists.handle_command("/add", "party: oat milk")
        assert "Added #4" in lists.handle_command("/add", "inbox: oat milk")
        lists.complete(1)
        assert "Added #5" in lists.handle_command("/add", "shopping: oat milk")

    def test_an_item_without_a_list_is_compared_with_the_inbox(self, lists) -> None:
        lists.capture("oat milk", "shopping")
        first = lists.capture("oat milk", kind=Kind.ITEM)
        assert not first.already and first.entry.list_name == "inbox"
        assert lists.capture("Oat milk", kind=Kind.ITEM).already

    def test_overview_groups_tasks_and_lists(self, lists: QuickLists) -> None:
        lists.handle_command("/add", "Book dentist")
        lists.handle_command("/add", "shopping: oat milk")
        lists.handle_command("/add", "accommodation: hotel in York")
        assert lists.handle_command("/list", "") == (
            "Tasks\n#1 Book dentist\n\n"
            "Accommodation\n#3 hotel in York\n\n"
            "Shopping\n#2 oat milk"
        )

    def test_empty_overview_explains_how_to_add(self, lists: QuickLists) -> None:
        assert "/add shopping: oat milk" in lists.handle_command("/list", "")

    def test_tasks_view(self, lists: QuickLists) -> None:
        lists.handle_command("/add", "Book dentist")
        lists.handle_command("/add", "shopping: milk")
        assert lists.handle_command("/list", "tasks") == "Tasks\n#1 Book dentist"

    def test_empty_named_list(self, lists: QuickLists) -> None:
        assert lists.handle_command("/list", "shopping") == "Shopping: nothing open."

    def test_done_is_idempotent(self, lists: QuickLists, clock) -> None:
        lists.handle_command("/add", "Book dentist")
        assert lists.handle_command("/done", "#1") == "Done: #1 Book dentist"
        first = lists.repository.get(1).completed_at
        clock.advance(hours=2)
        assert lists.handle_command("/done", "1") == "#1 Book dentist was already done."
        assert lists.repository.get(1).completed_at == first

    def test_done_several_numbers(self, lists: QuickLists) -> None:
        lists.handle_command("/add", "a")
        lists.handle_command("/add", "b")
        assert lists.handle_command("/done", "1, 2") == "Done: #1 a\nDone: #2 b"

    def test_reopen(self, lists: QuickLists) -> None:
        lists.handle_command("/add", "shopping: milk")
        assert lists.handle_command("/reopen", "1") == "#1 milk is already open."
        lists.handle_command("/done", "1")
        assert lists.handle_command("/reopen", "1") == "Reopened #1 milk (shopping)"
        assert lists.repository.get(1).state is State.ACTIVE

    def test_unknown_number(self, lists: QuickLists) -> None:
        assert lists.handle_command("/done", "42") == "No entry with number 42."

    def test_validation_errors_are_replies(self, lists: QuickLists) -> None:
        assert lists.handle_command("/add", "shopping:   ") == "Title cannot be blank."
        assert "too long" in lists.handle_command("/add", "x" * 301)
        assert "Usage" in lists.handle_command("/add", "")
        assert "Usage" in lists.handle_command("/done", "")
        assert "not an entry number" in lists.handle_command("/done", "milk")

    def test_done_view_shows_local_time(self, lists: QuickLists, clock) -> None:
        # 1 July 2026 12:30 UTC is 13:30 in London (BST).
        from datetime import datetime, timezone

        clock.current = datetime(2026, 7, 1, 12, 30, tzinfo=timezone.utc)
        lists.handle_command("/add", "shopping: milk")
        lists.handle_command("/done", "1")
        assert lists.handle_command("/list", "done") == (
            "Recently done (use /reopen <number> to undo)\n"
            "#1 milk (shopping) [done 1 Jul 2026, 13:30]"
        )

    def test_display_timezone_is_configurable(self, repo, clock) -> None:
        from datetime import datetime, timezone

        clock.current = datetime(2026, 1, 15, 23, 30, tzinfo=timezone.utc)
        tokyo = QuickLists(repo, ZoneInfo("Asia/Tokyo"))
        entry = tokyo.add("x")
        assert tokyo.format_time(entry.created_at) == "16 Jan 2026, 08:30"


class TestViewNamesAreNotLists:
    """'tasks' and 'done' are views, so nothing is stored in a list of that name."""

    @pytest.mark.parametrize("name", ["tasks", "Tasks", " task "])
    def test_adding_to_the_tasks_list_makes_a_task(
        self, lists: QuickLists, name: str
    ) -> None:
        entry = lists.add("cook dinner at 1630", list_name=name)
        assert (entry.kind, entry.list_name) == (Kind.TASK, None)
        assert lists.render_list("tasks") == "Tasks\n#1 cook dinner at 1630"
        assert lists.repository.list_names(state=None) == []

    def test_tasks_list_entry_shows_once_in_the_overview(
        self, lists: QuickLists
    ) -> None:
        lists.add("cook dinner", list_name="tasks")
        lists.add("milk", list_name="shopping")
        assert lists.render_overview() == "Tasks\n#1 cook dinner\n\nShopping\n#2 milk"

    @pytest.mark.parametrize("name", ["done", "Completed"])
    def test_done_view_cannot_hold_items(self, lists: QuickLists, name: str) -> None:
        with pytest.raises(ValidationError, match="completed entries"):
            lists.add("milk", list_name=name)
        assert lists.repository.list_entries(state=None) == []

    def test_add_command_with_a_done_prefix_is_refused(self, lists: QuickLists) -> None:
        assert "completed entries" in lists.handle_command("/add", "done: milk")
        assert lists.repository.list_entries(state=None) == []

    def test_add_command_with_a_tasks_prefix_is_still_a_task(
        self, lists: QuickLists
    ) -> None:
        assert lists.handle_command("/add", "tasks: Call Bob") == (
            "Added #1 Call Bob (tasks)"
        )

    def test_explicit_task_with_a_list_is_still_rejected(
        self, lists: QuickLists
    ) -> None:
        with pytest.raises(ValidationError):
            lists.add("milk", list_name="shopping", kind=Kind.TASK)


# Names the model sends for the tasks view instead of "tasks".
TASK_VIEW_FORMS = [
    "task list",
    "Tasks List",
    "my tasks",
    "My Task List",
    "the task list",
    "to-do",
    "my to-do list",
    "todo list",
    "to do list",
]


class TestSpokenListNames:
    """'my task list' and 'shopping list' name the same lists as 'tasks' and
    'shopping', so nothing ends up in a list no view shows."""

    @pytest.mark.parametrize(
        ("raw", "canonical"),
        [
            ("Shopping", "shopping"),
            ("my shopping list", "shopping"),
            ("  The   Shopping  List ", "shopping"),
            ("my task list", "task"),
            ("date ideas", "date ideas"),
            ("list", "list"),
            ("my list", "list"),
            ("multitasking", "multitasking"),
            ("", ""),
            (None, ""),
        ],
    )
    def test_canonical_list_name(self, raw, canonical: str) -> None:
        assert canonical_list_name(raw) == canonical

    @pytest.mark.parametrize("name", TASK_VIEW_FORMS)
    def test_task_view_forms_make_a_task(self, lists: QuickLists, name: str) -> None:
        entry = lists.add("book the dentist", list_name=name)
        assert (entry.kind, entry.list_name) == (Kind.TASK, None)
        assert lists.render_list("tasks") == "Tasks\n#1 book the dentist"
        assert lists.repository.list_names(state=None) == []

    @pytest.mark.parametrize("name", TASK_VIEW_FORMS)
    def test_task_view_forms_show_the_tasks(self, lists: QuickLists, name: str) -> None:
        lists.add("book the dentist")
        assert lists.render_list(name) == "Tasks\n#1 book the dentist"

    @pytest.mark.parametrize("name", ["shopping list", "My Shopping List"])
    def test_list_suffix_names_the_same_list(
        self, lists: QuickLists, name: str
    ) -> None:
        lists.add("milk", list_name="shopping")
        entry = lists.add("bread", list_name=name)
        assert entry.list_name == "shopping"
        assert lists.render_list("shopping") == "Shopping\n#1 milk\n#2 bread"
        assert lists.render_list(name) == "Shopping\n#1 milk\n#2 bread"
        assert lists.repository.list_names() == ["shopping"]

    @pytest.mark.parametrize("name", ["done list", "my completed list"])
    def test_done_view_forms_cannot_hold_items(
        self, lists: QuickLists, name: str
    ) -> None:
        with pytest.raises(ValidationError, match="completed entries"):
            lists.add("milk", list_name=name)

    def test_other_names_stay_lists(self, lists: QuickLists) -> None:
        entry = lists.add("revise", list_name="multitasking")
        assert (entry.kind, entry.list_name) == (Kind.ITEM, "multitasking")
        assert lists.render_list("tasks") == "Tasks: nothing open."

    @pytest.mark.parametrize(
        ("text", "kind", "list_name"),
        [
            ("task list: Call Bob", Kind.TASK, None),
            ("my to do list: Call Bob", Kind.TASK, None),
            ("my shopping list: oat milk", Kind.ITEM, "shopping"),
        ],
    )
    def test_add_command_prefixes(self, text: str, kind: Kind, list_name) -> None:
        req = parse_add_text(text)
        assert (req.kind, req.list_name, req.title.strip()) == (
            kind,
            list_name,
            text.partition(":")[2].strip(),
        )

    def test_add_command_with_a_task_list_prefix(self, lists: QuickLists) -> None:
        assert lists.handle_command("/add", "my task list: Call Bob") == (
            "Added #1 Call Bob (tasks)"
        )
        assert lists.handle_command("/list", "task list") == "Tasks\n#1 Call Bob"


class TestMove:
    def test_item_saved_under_tasks_moves_to_the_tasks_view(
        self, lists: QuickLists
    ) -> None:
        # How the 2026-11-22 entry was stored before the fix.
        stray = lists.repository.add(Kind.ITEM, "cook dinner at 1630", "tasks")
        assert lists.render_list("tasks") == "Tasks: nothing open."
        moved = lists.move(stray.id, "tasks")
        assert (moved.id, moved.kind, moved.list_name) == (stray.id, Kind.TASK, None)
        assert lists.render_list("tasks") == "Tasks\n#1 cook dinner at 1630"
        assert lists.render_overview() == "Tasks\n#1 cook dinner at 1630"

    def test_empty_list_name_means_tasks(self, lists: QuickLists) -> None:
        item = lists.add("milk", list_name="shopping")
        assert lists.move(item.id, "").kind is Kind.TASK
        assert lists.move(item.id, None).kind is Kind.TASK

    def test_task_moves_into_a_list(self, lists: QuickLists) -> None:
        task = lists.add("oat milk")
        moved = lists.move(task.id, " Shopping ")
        assert (moved.kind, moved.list_name) == (Kind.ITEM, "shopping")
        assert lists.describe(moved) == "#1 oat milk (shopping)"

    def test_move_keeps_state_and_times(self, lists: QuickLists, clock) -> None:
        item = lists.add("milk", list_name="shopping")
        clock.advance(hours=1)
        done, _ = lists.complete(item.id)
        moved = lists.move(item.id, "groceries")
        assert moved.state is State.COMPLETED
        assert (moved.created_at, moved.completed_at) == (
            done.created_at,
            done.completed_at,
        )

    def test_move_to_the_done_view_is_refused(self, lists: QuickLists) -> None:
        item = lists.add("milk", list_name="shopping")
        with pytest.raises(ValidationError):
            lists.move(item.id, "done")
        assert lists.repository.get(item.id) == item

    def test_move_unknown_number(self, lists: QuickLists) -> None:
        with pytest.raises(EntryNotFound):
            lists.move(42, "tasks")
