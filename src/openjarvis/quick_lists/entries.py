"""Entry model for quick lists: kinds, states, validation and transitions.

An entry is either a *task* (no list) or a list *item* that belongs to a named
list.  Items without a list go to ``inbox``.  Titles are normalised by
collapsing whitespace, blank titles are rejected and titles are capped at
``MAX_TITLE_LENGTH`` characters.  Completing and reopening are idempotent, and
completing an entry that is already complete keeps the first completion time.
A due date is optional and is a day, without a time.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from enum import Enum
from typing import Iterable, List, Optional, Protocol

DEFAULT_LIST = "inbox"
DEFAULT_LISTS = ("inbox", "shopping", "accommodation")
MAX_TITLE_LENGTH = 300


class ValidationError(ValueError):
    """Raised when an entry, title or list name breaks a quick-list rule."""


class Kind(str, Enum):
    TASK = "task"
    ITEM = "item"

    def __str__(self) -> str:
        return self.value


class State(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"

    def __str__(self) -> str:
        return self.value


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    """Real clock returning timezone-aware UTC times."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


def parse_kind(raw: str) -> Kind:
    try:
        return Kind(raw.strip().lower())
    except ValueError:
        supported = ", ".join(kind.value for kind in Kind)
        raise ValidationError(
            f"Unsupported kind {raw!r}; use one of: {supported}."
        ) from None


def normalise_title(raw: str) -> str:
    title = " ".join((raw or "").split())
    if not title:
        raise ValidationError("Title cannot be blank.")
    if len(title) > MAX_TITLE_LENGTH:
        raise ValidationError(
            f"Title is too long ({len(title)} characters; "
            f"the limit is {MAX_TITLE_LENGTH})."
        )
    return title


def normalise_list_name(raw: Optional[str], kind: Kind) -> Optional[str]:
    name = " ".join(raw.split()).lower() if raw else ""
    if kind is Kind.TASK:
        if name:
            raise ValidationError(
                "Tasks do not belong to a list; add a list item instead."
            )
        return None
    return name or DEFAULT_LIST


@dataclass(frozen=True)
class Entry:
    id: int
    kind: Kind
    title: str
    list_name: Optional[str]
    state: State
    created_at: datetime
    completed_at: Optional[datetime] = None
    due_on: Optional[date] = None

    @property
    def is_active(self) -> bool:
        return self.state is State.ACTIVE

    def complete(self, now: datetime) -> "Entry":
        if not self.is_active:
            return self
        return replace(self, state=State.COMPLETED, completed_at=now)

    def reopen(self) -> "Entry":
        if self.is_active:
            return self
        return replace(self, state=State.ACTIVE, completed_at=None)

    def rename(self, title: str) -> "Entry":
        return replace(self, title=normalise_title(title))

    def with_due(self, due_on: Optional[date]) -> "Entry":
        return replace(self, due_on=due_on)

    def move(self, kind: Kind, list_name: Optional[str] = None) -> "Entry":
        """Return the entry as *kind* in *list_name*; state and times are kept."""
        return replace(self, kind=kind, list_name=normalise_list_name(list_name, kind))


def soonest_first(entries: Iterable[Entry]) -> List[Entry]:
    """Entries by due date. Those without one follow, in the order they came."""
    return sorted(entries, key=lambda e: (e.due_on is None, e.due_on or date.min))


__all__ = [
    "DEFAULT_LIST",
    "DEFAULT_LISTS",
    "MAX_TITLE_LENGTH",
    "Clock",
    "Entry",
    "Kind",
    "State",
    "SystemClock",
    "ValidationError",
    "normalise_list_name",
    "normalise_title",
    "parse_kind",
    "soonest_first",
]
