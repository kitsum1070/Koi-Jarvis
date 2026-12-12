"""Repository tests against a temporary SQLite file."""

from __future__ import annotations

import threading
from datetime import timezone
from pathlib import Path

import pytest

from openjarvis.quick_lists.entries import Kind, State, ValidationError
from openjarvis.quick_lists.schema import MIGRATIONS
from openjarvis.quick_lists.store import EntryNotFound, Repository


def test_added_entry_round_trips(repo: Repository, clock) -> None:
    added = repo.add(Kind.ITEM, "  oat   milk ", "Shopping")
    assert added.title == "oat milk"
    assert added.list_name == "shopping"
    assert added.state is State.ACTIVE
    assert added.created_at == clock.now()
    assert repo.get(added.id) == added


def test_task_without_list_round_trips(repo: Repository) -> None:
    added = repo.add(Kind.TASK, "Book dentist")
    assert added.list_name is None
    assert repo.get(added.id) == added


def test_ids_increase(repo: Repository) -> None:
    first = repo.add(Kind.TASK, "first")
    second = repo.add(Kind.TASK, "second")
    assert second.id > first.id


def test_unknown_id_is_reported(repo: Repository) -> None:
    with pytest.raises(EntryNotFound, match="999"):
        repo.get(999)


def test_invalid_input_is_not_stored(repo: Repository) -> None:
    with pytest.raises(ValidationError):
        repo.add(Kind.TASK, "   ")
    assert repo.list_entries(State.ACTIVE) == []


def test_active_view_excludes_completed(repo: Repository) -> None:
    keep = repo.add(Kind.TASK, "keep")
    done = repo.add(Kind.TASK, "done")
    repo.complete(done.id)
    assert [entry.id for entry in repo.list_entries(State.ACTIVE)] == [keep.id]
    assert [entry.id for entry in repo.list_entries(State.COMPLETED)] == [done.id]


def test_filter_by_kind_and_list(repo: Repository) -> None:
    task = repo.add(Kind.TASK, "task")
    milk = repo.add(Kind.ITEM, "milk", "shopping")
    idea = repo.add(Kind.ITEM, "idea")
    assert [e.id for e in repo.list_entries(State.ACTIVE, kind=Kind.TASK)] == [task.id]
    assert [e.id for e in repo.list_entries(State.ACTIVE, list_name=" Shopping ")] == [
        milk.id
    ]
    assert [e.id for e in repo.list_entries(State.ACTIVE, list_name="inbox")] == [
        idea.id
    ]


def test_list_names_only_include_lists_with_entries(repo: Repository) -> None:
    repo.add(Kind.ITEM, "milk", "shopping")
    hotel = repo.add(Kind.ITEM, "hotel", "accommodation")
    repo.complete(hotel.id)
    assert repo.list_names(State.ACTIVE) == ["shopping"]
    assert repo.list_names(state=None) == ["accommodation", "shopping"]


def test_complete_is_idempotent_and_keeps_first_completion_time(
    repo: Repository, clock
) -> None:
    entry = repo.add(Kind.TASK, "x")
    clock.advance(hours=1)
    first = repo.complete(entry.id)
    clock.advance(hours=1)
    second = repo.complete(entry.id)
    assert second == first
    assert repo.get(entry.id).completed_at == first.completed_at


def test_reopen_is_idempotent(repo: Repository) -> None:
    entry = repo.add(Kind.TASK, "x")
    repo.complete(entry.id)
    reopened = repo.reopen(entry.id)
    assert reopened.state is State.ACTIVE
    assert reopened.completed_at is None
    assert repo.reopen(entry.id) == reopened
    assert repo.get(entry.id) == reopened


def test_rename_persists(repo: Repository) -> None:
    entry = repo.add(Kind.ITEM, "bred", "shopping")
    repo.rename(entry.id, "  bread ")
    assert repo.get(entry.id).title == "bread"


def test_times_are_stored_as_utc_text(repo: Repository, db_path: Path) -> None:
    entry = repo.add(Kind.TASK, "x")
    raw = repo._conn.execute(
        "SELECT created_at FROM entries WHERE id = ?", (entry.id,)
    ).fetchone()[0]
    assert raw.endswith("+00:00")
    assert repo.get(entry.id).created_at.tzinfo is not None
    assert repo.get(entry.id).created_at.utcoffset() == timezone.utc.utcoffset(None)


def test_data_survives_restart(db_path: Path, clock) -> None:
    with Repository.open(db_path, clock) as repo:
        task = repo.add(Kind.TASK, "survive")
        item = repo.add(Kind.ITEM, "milk", "shopping")
        repo.complete(task.id)

    with Repository.open(db_path, clock) as repo:
        assert repo.get(task.id).state is State.COMPLETED
        assert repo.get(task.id).completed_at == clock.now()
        assert repo.list_entries(State.ACTIVE) == [item]


def test_migrations_set_user_version(repo: Repository) -> None:
    version = repo._conn.execute("PRAGMA user_version").fetchone()[0]
    assert version == len(MIGRATIONS)


def test_connection_is_usable_from_other_threads(repo: Repository) -> None:
    errors: list = []

    def _add(n: int) -> None:
        try:
            repo.add(Kind.ITEM, f"item {n}", "shopping")
        except Exception as exc:  # pragma: no cover - failure path
            errors.append(exc)

    threads = [threading.Thread(target=_add, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(repo.list_entries(State.ACTIVE, list_name="shopping")) == 8


def test_move_persists_kind_and_list(repo: Repository, clock) -> None:
    item = repo.add(Kind.ITEM, "cook dinner", "tasks")
    repo.complete(item.id)
    moved = repo.move(item.id, Kind.TASK)
    assert (moved.kind, moved.list_name) == (Kind.TASK, None)
    assert moved.state is State.COMPLETED
    assert moved.completed_at == clock.now()
    assert repo.get(item.id) == moved
    assert repo.list_names(state=None) == []


def test_move_unknown_entry(repo: Repository) -> None:
    with pytest.raises(EntryNotFound):
        repo.move(5, Kind.TASK)
