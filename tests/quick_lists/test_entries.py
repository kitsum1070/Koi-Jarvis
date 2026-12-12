"""Entry rules: titles, list names, kinds and state transitions."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from openjarvis.quick_lists.entries import (
    DEFAULT_LIST,
    DEFAULT_LISTS,
    MAX_TITLE_LENGTH,
    Entry,
    Kind,
    State,
    ValidationError,
    normalise_list_name,
    normalise_title,
    parse_kind,
)

NOW = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)
LATER = datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)
ACTIVE_TASK = Entry(
    id=1,
    kind=Kind.TASK,
    title="Book dentist",
    list_name=None,
    state=State.ACTIVE,
    created_at=NOW,
)


def test_default_lists() -> None:
    assert DEFAULT_LIST == "inbox"
    assert DEFAULT_LISTS == ("inbox", "shopping", "accommodation")


def test_title_whitespace_is_collapsed() -> None:
    assert normalise_title("  buy   milk\n") == "buy milk"


def test_blank_title_is_rejected() -> None:
    with pytest.raises(ValidationError, match="blank"):
        normalise_title("   ")


def test_title_at_the_limit_is_accepted() -> None:
    assert len(normalise_title("x" * MAX_TITLE_LENGTH)) == MAX_TITLE_LENGTH


def test_over_long_title_is_rejected() -> None:
    with pytest.raises(ValidationError, match="too long"):
        normalise_title("x" * (MAX_TITLE_LENGTH + 1))


def test_unsupported_kind_is_rejected() -> None:
    with pytest.raises(ValidationError, match="Unsupported kind"):
        parse_kind("note")


def test_kind_parsing_ignores_case_and_whitespace() -> None:
    assert parse_kind(" Task ") is Kind.TASK


def test_item_without_list_goes_to_default_list() -> None:
    assert normalise_list_name(None, Kind.ITEM) == DEFAULT_LIST
    assert normalise_list_name("   ", Kind.ITEM) == DEFAULT_LIST


def test_list_name_is_normalised() -> None:
    assert normalise_list_name("  Shopping ", Kind.ITEM) == "shopping"


def test_any_other_list_name_is_accepted() -> None:
    assert normalise_list_name("Date   Ideas", Kind.ITEM) == "date ideas"


def test_task_has_no_list() -> None:
    assert normalise_list_name(None, Kind.TASK) is None


def test_task_with_list_is_rejected() -> None:
    with pytest.raises(ValidationError, match="Tasks do not belong to a list"):
        normalise_list_name("shopping", Kind.TASK)


def test_complete_records_completion_time() -> None:
    completed = ACTIVE_TASK.complete(LATER)
    assert completed.state is State.COMPLETED
    assert completed.completed_at == LATER


def test_completing_a_completed_entry_keeps_first_completion() -> None:
    completed = ACTIVE_TASK.complete(NOW)
    assert completed.complete(LATER) == completed


def test_reopen_clears_completion() -> None:
    reopened = ACTIVE_TASK.complete(NOW).reopen()
    assert reopened.state is State.ACTIVE
    assert reopened.completed_at is None


def test_reopening_an_active_entry_is_unchanged() -> None:
    assert ACTIVE_TASK.reopen() == ACTIVE_TASK


def test_rename_normalises_the_new_title() -> None:
    assert ACTIVE_TASK.rename("  Call   dentist ").title == "Call dentist"


def test_rename_to_blank_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ACTIVE_TASK.rename(" ")


def test_move_to_a_list_makes_an_item() -> None:
    moved = ACTIVE_TASK.move(Kind.ITEM, "  Shopping ")
    assert (moved.id, moved.kind, moved.list_name) == (1, Kind.ITEM, "shopping")
    assert (moved.title, moved.state, moved.created_at) == (
        ACTIVE_TASK.title,
        ACTIVE_TASK.state,
        ACTIVE_TASK.created_at,
    )


def test_move_to_tasks_drops_the_list() -> None:
    item = ACTIVE_TASK.move(Kind.ITEM, "shopping")
    assert item.move(Kind.TASK, None) == ACTIVE_TASK


def test_move_task_into_a_list_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ACTIVE_TASK.move(Kind.TASK, "shopping")
