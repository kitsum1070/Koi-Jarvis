"""Repository tests against a temporary SQLite file."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from datetime import date, timezone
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


# The table as it was before due dates, at version 1.
OLD_SCHEMA = """
    CREATE TABLE entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL CHECK (kind IN ('task', 'item')),
        title TEXT NOT NULL,
        list_name TEXT,
        state TEXT NOT NULL CHECK (state IN ('active', 'completed')),
        created_at TEXT NOT NULL,
        completed_at TEXT
    );
    CREATE INDEX entries_state_kind_list ON entries (state, kind, list_name);
    PRAGMA user_version = 1;
"""
OLD_ROWS = [
    (1, "task", "Book the dentist", None, "active", "2026-01-05T09:00:00+00:00", None),
    (
        4,
        "item",
        "a table for 24 December",
        "restaurants",
        "active",
        "2026-01-06T09:00:00+00:00",
        None,
    ),
    (
        7,
        "item",
        "oat milk by friday",
        "shopping",
        "completed",
        "2026-01-07T09:00:00+00:00",
        "2026-01-08T09:00:00+00:00",
    ),
]


@pytest.fixture
def old_db(db_path: Path) -> Path:
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.executescript(OLD_SCHEMA)
        conn.executemany("INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?)", OLD_ROWS)
    return db_path


def _rows(path: Path) -> list:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(
            "SELECT id, kind, title, list_name, state, created_at, completed_at"
            " FROM entries ORDER BY id"
        ).fetchall()


class TestUpgradeToDueDates:
    def test_old_entries_are_kept_without_a_date(self, old_db: Path, clock) -> None:
        with Repository.open(old_db, clock) as repo:
            assert {e.due_on for e in repo.list_entries(state=None)} == {None}
            dated = repo.set_due(1, date(2026, 3, 4))
            assert repo.get(1) == dated
            # Numbers carry on where they were.
            assert repo.add(Kind.TASK, "new").id == 8
        assert _rows(old_db)[:3] == OLD_ROWS

    def test_an_older_program_can_still_use_the_database(
        self, old_db: Path, clock
    ) -> None:
        with Repository.open(old_db, clock) as repo:
            repo.set_due(1, date(2026, 3, 4))
        # The statements of the version before due dates.
        with closing(sqlite3.connect(old_db)) as conn, conn:
            assert conn.execute("PRAGMA user_version").fetchone()[0] >= 1
            conn.execute(
                "INSERT INTO entries (kind, title, list_name, state, created_at)"
                " VALUES ('task', 'from the old one', NULL, 'active', ?)",
                (clock.now().isoformat(),),
            )
            conn.execute(
                "UPDATE entries SET kind = ?, title = ?, list_name = ?, state = ?,"
                " completed_at = ? WHERE id = ?",
                ("task", "Book the optician", None, "active", None, 1),
            )
        with Repository.open(old_db, clock) as repo:
            assert repo.get(1).title == "Book the optician"
            assert repo.get(1).due_on == date(2026, 3, 4)
            assert repo.get(8).due_on is None

    def test_a_failed_upgrade_changes_nothing(
        self, old_db: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from openjarvis.quick_lists import schema

        broken = (*MIGRATIONS, ("CREATE TABLE extra (id)", "not a statement"))
        monkeypatch.setattr(schema, "MIGRATIONS", broken)
        with closing(sqlite3.connect(old_db, isolation_level=None)) as conn:
            with pytest.raises(sqlite3.OperationalError):
                schema.apply_migrations(conn)
            assert not conn.in_transaction
            assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
            columns = [r[1] for r in conn.execute("PRAGMA table_info(entries)")]
            assert "due_on" not in columns
        assert _rows(old_db) == OLD_ROWS

    def test_programs_opening_it_together_upgrade_it_once(self, old_db: Path) -> None:
        start = threading.Barrier(6)
        errors: list = []

        def _open() -> None:
            start.wait()
            try:
                Repository.open(old_db).close()
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = [threading.Thread(target=_open) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        assert _rows(old_db) == OLD_ROWS


def test_due_date_round_trips_and_can_be_removed(repo: Repository) -> None:
    entry = repo.add(Kind.TASK, "essay", due_on=date(2027, 1, 14))
    assert repo.get(entry.id) == entry
    assert repo.complete(entry.id).due_on == date(2027, 1, 14)
    assert repo.reopen(entry.id) == entry
    assert repo.set_due(entry.id, None, "long essay").title == "long essay"
    assert repo.get(entry.id).due_on is None


def test_set_due_with_a_bad_title_changes_nothing(repo: Repository) -> None:
    entry = repo.add(Kind.TASK, "essay")
    with pytest.raises(ValidationError):
        repo.set_due(entry.id, date(2027, 1, 14), "x" * 301)
    assert repo.get(entry.id) == entry
