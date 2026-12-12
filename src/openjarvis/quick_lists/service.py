"""Quick-lists service: settings, the shared store and plain-text rendering.

Both the deterministic channel commands (``/add``, ``/list``, ``/done``,
``/reopen``) and the agent tools go through :class:`QuickLists`, so the rules
and the wording are identical whichever way an entry is created.

Entry numbers are the database ids.  They never change when other entries are
added or completed, so a number seen in ``/list`` stays valid.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openjarvis.quick_lists.entries import (
    DEFAULT_LISTS,
    Clock,
    Entry,
    Kind,
    State,
    ValidationError,
)
from openjarvis.quick_lists.store import EntryNotFound, Repository

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "Europe/London"
DEFAULT_DB_FILENAME = "quick_lists.db"

# ``/list tasks`` and ``/list done`` are views, not list names.  Names are
# compared after canonical_list_name, so "my task list" is "task".
TASK_VIEW_NAMES = frozenset(
    {"task", "tasks", "to-do", "to-dos", "todo", "todos", "to do", "to dos"}
)
DONE_VIEW_NAMES = frozenset({"done", "completed"})
_LIST_NAME_LEADS = ("my ", "the ")
_LIST_NAME_TAIL = " list"
_MAX_LIST_PREFIX_WORDS = 3
_MAX_LIST_PREFIX_CHARS = 40
_RECENT_DONE_LIMIT = 20
_NUMBER_RE = re.compile(r"^#?(\d+)$")


class ConfigError(ValueError):
    """Raised when the quick-lists settings are invalid."""


@dataclass(frozen=True)
class QuickListSettings:
    db_path: Path
    timezone: ZoneInfo

    @classmethod
    def from_values(
        cls, *, db_path: str = "", timezone: str = ""
    ) -> "QuickListSettings":
        tz_name = (timezone or "").strip() or DEFAULT_TIMEZONE
        try:
            zone = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(
                f"Quick lists timezone {tz_name!r} is not a known IANA time zone."
            ) from exc
        raw_path = (db_path or "").strip()
        if raw_path:
            path = Path(raw_path).expanduser()
        else:
            from openjarvis.core.paths import get_data_dir

            path = get_data_dir() / DEFAULT_DB_FILENAME
        return cls(db_path=path, timezone=zone)

    @classmethod
    def from_config(cls, config: Any = None) -> "QuickListSettings":
        if config is None:
            try:
                from openjarvis.core.config import load_config

                config = load_config()
            except Exception:
                logger.debug("Config load failed; using quick-list defaults")
                config = None
        section = getattr(getattr(config, "tools", None), "quick_lists", None)
        return cls.from_values(
            db_path=getattr(section, "db_path", "") or "",
            timezone=getattr(section, "timezone", "") or "",
        )


@dataclass(frozen=True)
class AddRequest:
    kind: Kind
    title: str
    list_name: Optional[str]


def canonical_list_name(raw: Optional[str]) -> str:
    """Return the name a list is stored and looked up under.

    Case and spacing are ignored, and so are one leading "my" or "the" and a
    trailing "list": "My Shopping List" is "shopping" and "my task list" is
    "task", the tasks view.  A name that is only "list" stays "list".
    """
    name = " ".join((raw or "").split()).lower()
    for lead in _LIST_NAME_LEADS:
        if name.startswith(lead):
            name = name[len(lead) :]
            break
    if name.endswith(_LIST_NAME_TAIL) and len(name) > len(_LIST_NAME_TAIL):
        name = name[: -len(_LIST_NAME_TAIL)]
    return name


def parse_add_text(text: str) -> AddRequest:
    """Parse ``[list:] text`` into an add request.

    ``shopping: oat milk`` adds an item to *shopping*; text without a prefix
    becomes a task.  A prefix counts as a list name only when its canonical
    name is one to three words, so ``task: Call Bob: invoice`` can be used to
    keep a colon in a task title.
    """
    raw = (text or "").strip()
    prefix, sep, rest = raw.partition(":")
    name = canonical_list_name(prefix)
    if (
        sep
        and name
        and len(name.split()) <= _MAX_LIST_PREFIX_WORDS
        and len(name) <= _MAX_LIST_PREFIX_CHARS
        and "/" not in name
        and not rest.startswith("//")
    ):
        if name in TASK_VIEW_NAMES:
            return AddRequest(Kind.TASK, rest, None)
        return AddRequest(Kind.ITEM, rest, name)
    return AddRequest(Kind.TASK, raw, None)


def resolve_destination(
    list_name: Optional[str], kind: Optional[Kind] = None
) -> Tuple[Kind, Optional[str]]:
    """Return the kind and list an entry for *list_name* is stored under.

    The names of the tasks view (``tasks``, ``task list``, ``my to-do list``
    and so on, see :func:`canonical_list_name`) mean a task, because an item
    stored in a list of that name is never shown by ``/list tasks``.  The
    names of the done view cannot hold entries for the same reason.  Any other
    name means a list item, and no name means a task, unless *kind* says
    otherwise.
    """
    name = canonical_list_name(list_name)
    if name in TASK_VIEW_NAMES:
        return Kind.TASK, None
    if name in DONE_VIEW_NAMES:
        raise ValidationError(
            f"'{name}' shows completed entries and is not a list; "
            "leave the list empty for a task or use another list name."
        )
    if kind is None:
        kind = Kind.ITEM if name else Kind.TASK
    return kind, name or None


def parse_number(raw: str) -> int:
    match = _NUMBER_RE.match((raw or "").strip())
    if not match:
        raise ValidationError(f"{raw!r} is not an entry number; use the # from /list.")
    return int(match.group(1))


class QuickLists:
    """Operations and rendering on top of a :class:`Repository`."""

    def __init__(self, repo: Repository, timezone: ZoneInfo) -> None:
        self._repo = repo
        self._tz = timezone

    @property
    def repository(self) -> Repository:
        return self._repo

    @property
    def timezone(self) -> ZoneInfo:
        return self._tz

    # -- operations ---------------------------------------------------------

    def add(
        self,
        title: str,
        list_name: Optional[str] = None,
        kind: Optional[Kind] = None,
    ) -> Entry:
        kind, list_name = resolve_destination(list_name, kind)
        return self._repo.add(kind, title, list_name)

    def add_text(self, text: str) -> Entry:
        request = parse_add_text(text)
        return self.add(request.title, request.list_name, request.kind)

    def move(self, number: int, list_name: Optional[str]) -> Entry:
        """Move an entry to *list_name*, or to the tasks when it is empty."""
        kind, name = resolve_destination(list_name)
        return self._repo.move(number, kind, name)

    def complete(self, number: int) -> Tuple[Entry, bool]:
        """Complete an entry; the flag is False when it was already complete."""
        before = self._repo.get(number)
        after = self._repo.complete(number)
        return after, before.is_active

    def reopen(self, number: int) -> Tuple[Entry, bool]:
        """Reopen an entry; the flag is False when it was already open."""
        before = self._repo.get(number)
        after = self._repo.reopen(number)
        return after, not before.is_active

    def rename(self, number: int, title: str) -> Entry:
        return self._repo.rename(number, title)

    # -- rendering ----------------------------------------------------------

    def format_time(self, moment: datetime) -> str:
        local = moment.astimezone(self._tz)
        return f"{local.day} {local:%b %Y, %H:%M}"

    def format_entry(self, entry: Entry, *, show_list: bool = False) -> str:
        line = f"#{entry.id} {entry.title}"
        if show_list and entry.list_name:
            line += f" ({entry.list_name})"
        if entry.completed_at is not None:
            line += f" [done {self.format_time(entry.completed_at)}]"
        return line

    def describe(self, entry: Entry) -> str:
        where = "tasks" if entry.kind is Kind.TASK else entry.list_name
        return f"#{entry.id} {entry.title} ({where})"

    def render_overview(self) -> str:
        tasks = self._repo.list_entries(State.ACTIVE, kind=Kind.TASK)
        lines: List[str] = []
        if tasks:
            lines.append("Tasks")
            lines.extend(self.format_entry(e) for e in tasks)
        for name in self._repo.list_names(State.ACTIVE):
            items = self._repo.list_entries(State.ACTIVE, Kind.ITEM, name)
            if lines:
                lines.append("")
            lines.append(name.capitalize())
            lines.extend(self.format_entry(e) for e in items)
        if not lines:
            return (
                "Nothing open. Add a task with /add Book dentist, "
                "or a list item with /add shopping: oat milk"
            )
        return "\n".join(lines)

    def render_list(
        self, name: Optional[str], *, include_completed: bool = False
    ) -> str:
        key = canonical_list_name(name)
        if not key:
            return self.render_overview()
        if key in DONE_VIEW_NAMES:
            return self.render_recently_done()
        state = None if include_completed else State.ACTIVE
        if key in TASK_VIEW_NAMES:
            entries = self._repo.list_entries(state, kind=Kind.TASK)
            title = "Tasks"
        else:
            entries = self._repo.list_entries(state, kind=Kind.ITEM, list_name=key)
            title = key.capitalize()
        if not entries:
            return f"{title}: nothing open."
        return "\n".join([title, *(self.format_entry(e) for e in entries)])

    def render_recently_done(self, limit: int = _RECENT_DONE_LIMIT) -> str:
        done = self._repo.list_entries(State.COMPLETED)
        done.sort(key=lambda e: e.completed_at or e.created_at, reverse=True)
        if not done:
            return "Nothing completed yet."
        lines = ["Recently done (use /reopen <number> to undo)"]
        lines.extend(self.format_entry(e, show_list=True) for e in done[:limit])
        return "\n".join(lines)

    def known_lists(self) -> List[str]:
        names = set(DEFAULT_LISTS) | set(self._repo.list_names(state=None))
        return sorted(names)

    def to_dict(self, entry: Entry) -> Dict[str, Any]:
        return {
            "number": entry.id,
            "kind": entry.kind.value,
            "title": entry.title,
            "list": entry.list_name,
            "state": entry.state.value,
            "created_at": entry.created_at.isoformat(),
            "completed_at": (
                entry.completed_at.isoformat() if entry.completed_at else None
            ),
        }

    # -- command handling ---------------------------------------------------

    def handle_command(self, command: str, argument: str) -> str:
        """Run ``/add``, ``/list``, ``/done`` or ``/reopen`` and return a reply."""
        command = command.lower()
        argument = (argument or "").strip()
        try:
            if command == "/add":
                if not argument:
                    return (
                        "Usage: /add [list:] text, for example /add shopping: oat milk"
                    )
                entry = self.add_text(argument)
                return f"Added {self.describe(entry)}"
            if command == "/list":
                return self.render_list(argument or None)
            if command in ("/done", "/reopen"):
                if not argument:
                    return f"Usage: {command} <number>, using the # from /list"
                numbers = [parse_number(p) for p in re.split(r"[\s,]+", argument) if p]
                replies = [self._toggle(command, n) for n in numbers]
                return "\n".join(replies)
        except (ValidationError, EntryNotFound) as exc:
            return str(exc)
        return f"Unknown command {command}"

    def _toggle(self, command: str, number: int) -> str:
        try:
            if command == "/done":
                entry, changed = self.complete(number)
                if not changed:
                    return f"#{entry.id} {entry.title} was already done."
                return f"Done: #{entry.id} {entry.title}"
            entry, changed = self.reopen(number)
            if not changed:
                return f"#{entry.id} {entry.title} is already open."
            return f"Reopened {self.describe(entry)}"
        except EntryNotFound as exc:
            return str(exc)


QUICK_LIST_COMMANDS = frozenset({"/add", "/list", "/done", "/reopen"})

_shared_lock = threading.Lock()
_shared: Dict[Path, QuickLists] = {}


def get_quick_lists(
    config: Any = None,
    *,
    settings: Optional[QuickListSettings] = None,
    clock: Optional[Clock] = None,
) -> QuickLists:
    """Return the process-wide service for the configured database path."""
    if settings is None:
        settings = QuickListSettings.from_config(config)
    key = settings.db_path.resolve()
    with _shared_lock:
        service = _shared.get(key)
        if service is None or service.timezone != settings.timezone:
            if service is not None:
                repo = service.repository
            else:
                repo = Repository.open(settings.db_path, clock)
            service = QuickLists(repo, settings.timezone)
            _shared[key] = service
        return service


def close_shared() -> None:
    """Close every shared repository (used by tests and shutdown)."""
    with _shared_lock:
        for service in _shared.values():
            try:
                service.repository.close()
            except Exception:
                logger.debug("Quick-lists close failed", exc_info=True)
        _shared.clear()


__all__ = [
    "AddRequest",
    "ConfigError",
    "DEFAULT_TIMEZONE",
    "QUICK_LIST_COMMANDS",
    "QuickListSettings",
    "QuickLists",
    "canonical_list_name",
    "close_shared",
    "get_quick_lists",
    "parse_add_text",
    "parse_number",
    "resolve_destination",
]
