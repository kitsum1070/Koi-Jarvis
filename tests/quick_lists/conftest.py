"""Fixed clock and temporary-database fixtures for quick-list tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

import pytest

from openjarvis.quick_lists.service import QuickLists
from openjarvis.quick_lists.store import Repository


class FixedClock:
    def __init__(self, start: datetime) -> None:
        self.current = start

    def now(self) -> datetime:
        return self.current

    def advance(self, **delta: float) -> None:
        self.current += timedelta(**delta)


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc))


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "quick_lists.db"


@pytest.fixture
def repo(db_path: Path, clock: FixedClock) -> Iterator[Repository]:
    with Repository.open(db_path, clock) as repository:
        yield repository


@pytest.fixture
def lists(repo: Repository) -> QuickLists:
    return QuickLists(repo, ZoneInfo("Europe/London"))
