"""Quick-lists service: settings, the shared store and plain-text rendering.

Both the deterministic channel commands (``/add``, ``/list``, ``/due``,
``/done``, ``/reopen``) and the agent tools go through :class:`QuickLists`, so
the rules and the wording are identical whichever way an entry is created.

Entry numbers are the database ids.  They never change when other entries are
added or completed, so a number seen in ``/list`` stays valid.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openjarvis.quick_lists.due import (
    DueError,
    describe_day,
    due_label,
    is_no_date,
    is_part_of,
    read_due,
    split_due,
    with_words,
)
from openjarvis.quick_lists.entries import (
    DEFAULT_LISTS,
    Clock,
    Entry,
    Kind,
    State,
    ValidationError,
    normalise_list_name,
    normalise_title,
    soonest_first,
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
# ``/list due`` is a view too, unless a list of that name is already in use.
DUE_VIEW_NAME = "due"
_LIST_NAME_LEADS = ("my ", "the ")
_LIST_NAME_TAIL = " list"
# What the lists that everyone has are called in Chinese: 購物清單 is "shopping".
_ZH_LIST_NAME_RE = re.compile(
    r"(?:我[嘅的]?)?(?:(?P<shopping>[購购]物)|(?P<tasks>待[辦办](?:事[項项])?|任[務务]))"
    r"(?:清[單单]|列表)?"
)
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
class Change:
    """An entry as it is now, and anything about its due date worth saying."""

    entry: Entry
    note: str = ""
    #: It was open on the list before, so nothing was added.
    already: bool = False


@dataclass(frozen=True)
class AddRequest:
    kind: Kind
    title: str
    list_name: Optional[str]


def canonical_list_name(raw: Optional[str]) -> str:
    """Return the name a list is stored and looked up under.

    Case and spacing are ignored, and so are one leading "my" or "the" and a
    trailing "list": "My Shopping List" is "shopping" and "my task list" is
    "task", the tasks view.  A name that is only "list" stays "list".  購物清單
    is "shopping" and 待辦事項 is "tasks", so neither gets a second list.
    """
    name = " ".join((raw or "").split()).lower()
    for lead in _LIST_NAME_LEADS:
        if name.startswith(lead):
            name = name[len(lead) :]
            break
    if name.endswith(_LIST_NAME_TAIL) and len(name) > len(_LIST_NAME_TAIL):
        name = name[: -len(_LIST_NAME_TAIL)]
    if chinese := _ZH_LIST_NAME_RE.fullmatch(name):
        return str(chinese.lastgroup)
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
        due_on: Optional[date] = None,
    ) -> Entry:
        """Add an entry with exactly this title and due date."""
        kind, list_name = self._destination(list_name, kind)
        return self._repo.add(kind, title, list_name, due_on)

    def capture(
        self,
        title: str,
        list_name: Optional[str] = None,
        kind: Optional[Kind] = None,
        due: str = "",
    ) -> Change:
        """Add an entry as the user worded it.

        The due date is *due* or, without it, one at the end of *title*.
        Nothing the user said is dropped: words that give no due date, and a
        time of day, stay in the title.

        What is open on the same list already is not added again; a due date
        given with it is set there. The same request comes twice when a reply
        is stopped and sent again.
        """
        title, due_on, note = self._read_title(title, due)
        kind, list_name = self._destination(list_name, kind)
        same = self._find_open(title, kind, list_name)
        if same is None:
            return Change(self._repo.add(kind, title, list_name, due_on), note)
        if due_on is None or due_on == same.due_on:
            return Change(same, note, already=True)
        change = "set"
        if same.due_on is not None:
            change = f"changed from {self._describe_day(same.due_on)}"
        note = f"Its due date was {change}."
        return Change(self._repo.set_due(same.id, due_on), note, already=True)

    def _find_open(
        self, title: str, kind: Kind, list_name: Optional[str]
    ) -> Optional[Entry]:
        """The open entry of that list with this title, whatever its capitals."""
        wanted = normalise_title(title).casefold()
        name = normalise_list_name(list_name, kind)
        entries = self._repo.list_entries(State.ACTIVE, kind, name)
        return next((e for e in entries if e.title.casefold() == wanted), None)

    def add_text(self, text: str) -> Change:
        request = parse_add_text(text)
        return self.capture(request.title, request.list_name, request.kind)

    def edit(self, number: int, title: str = "", due: str = "") -> Change:
        """Change the title, the due date or both, as the user worded them.

        *due* can also be "none", which removes the date. An entry keeps its
        due date when neither *due* nor the new title gives one.
        """
        if not title.strip():
            if not due.strip():
                raise ValidationError("Give a new title, a due date or both.")
            if is_no_date(due):
                return Change(self._repo.set_due(number, None))
            try:
                read = read_due(due, self._now())
            except DueError as exc:
                raise ValidationError(f"{exc} The due date was not changed.") from None
            note = (
                f"A due date is a day, so the time ({read.time}) was left out."
                if read.time
                else ""
            )
            return Change(self._repo.set_due(number, read.day), note)
        before = self._repo.get(number)
        title, due_on, note = self._read_title(title, due)
        if due_on is None and not is_no_date(due):
            due_on = before.due_on
            if note and due_on is not None:
                note += f" It is still due {self._describe_day(due_on)}."
        return Change(self._repo.set_due(number, due_on, title), note)

    def set_due(self, number: int, due_on: Optional[date]) -> Entry:
        return self._repo.set_due(number, due_on)

    def _read_title(self, title: str, due: str) -> Tuple[str, Optional[date], str]:
        """(title to store, due date, what to say about it) for typed words."""
        if not title.strip() or is_no_date(due):
            return title, None, ""
        written = split_due(title, self._now())
        read, problem = written.due, written.problem
        # The model gives such a day as the deadline too.
        if due.strip() and (read or not is_part_of(title, due)):
            try:
                read, problem = read_due(due, self._now()), ""
            except DueError as exc:
                if read is None:
                    title = with_words(title, due)
                    problem = str(exc)
        if read is None:
            return title, None, f"No due date was set. {problem}" if problem else ""
        if written.due and written.due.day == read.day:
            # The model often leaves the date in the title as well.
            title = with_words(written.title, written.due.time)
        return with_words(title, read.time), read.day, ""

    def _destination(
        self, list_name: Optional[str], kind: Optional[Kind] = None
    ) -> Tuple[Kind, Optional[str]]:
        kind, name = resolve_destination(list_name, kind)
        if name == DUE_VIEW_NAME and not self._is_list(name):
            raise ValidationError(
                "'due' shows entries by due date and is not a list; "
                "leave the list empty for a task or use another list name."
            )
        return kind, name

    def _is_list(self, name: str) -> bool:
        return name in self._repo.list_names(state=None)

    def _now(self) -> datetime:
        """The user's wall clock, without a zone, as the date reading expects."""
        return self._repo.clock.now().astimezone(self._tz).replace(tzinfo=None)

    def move(self, number: int, list_name: Optional[str]) -> Entry:
        """Move an entry to *list_name*, or to the tasks when it is empty."""
        kind, name = self._destination(list_name)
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
        elif entry.due_on is not None:
            line += f" [{due_label(entry.due_on, self._now().date())}]"
        return line

    def describe(self, entry: Entry, *, due: bool = False) -> str:
        """'#3 essay (tasks)' and, with *due*, ', due Thu 14 Jan' if it has a date."""
        where = "tasks" if entry.kind is Kind.TASK else entry.list_name
        text = f"#{entry.id} {entry.title} ({where})"
        if due and entry.due_on is not None:
            text += f", due {self._describe_day(entry.due_on)}"
        return text

    def _describe_day(self, day: date) -> str:
        return describe_day(day, self._now().date())

    def describe_change(self, done: str, change: Change) -> str:
        """'Added #3 essay (tasks), due Thu 14 Jan', with any note after it."""
        text = f"{done} {self.describe(change.entry, due=True)}"
        if change.already:
            entry = self.describe(change.entry, due=True)
            text = f"Already on the list, so not added again: {entry}"
        return f"{text}. {change.note}" if change.note else text

    def describe_due(self, entry: Entry) -> str:
        """What a change to only the due date did."""
        if entry.due_on is None:
            return f"No due date: {self.describe(entry)}"
        return f"Due {self._describe_day(entry.due_on)}: {self.describe(entry)}"

    def render_due(self) -> str:
        """Open entries with a due date, from every list, soonest first."""
        today = self._now().date()
        groups: Dict[str, List[Entry]] = {}
        for entry in soonest_first(self._repo.list_entries(State.ACTIVE)):
            if entry.due_on is None:
                continue
            if entry.due_on < today:
                group = "Overdue"
            elif entry.due_on == today:
                group = "Today"
            elif entry.due_on <= today + timedelta(days=7):
                group = "Next 7 days"
            else:
                group = "Later"
            groups.setdefault(group, []).append(entry)
        if not groups:
            return "Nothing open has a due date. Set one with /due <number> friday"
        return "\n\n".join(
            "\n".join([name, *(self.format_entry(e, show_list=True) for e in entries)])
            for name, entries in groups.items()
        )

    def render_overview(self) -> str:
        tasks = soonest_first(self._repo.list_entries(State.ACTIVE, kind=Kind.TASK))
        lines: List[str] = []
        if tasks:
            lines.append("Tasks")
            lines.extend(self.format_entry(e) for e in tasks)
        for name in self._repo.list_names(State.ACTIVE):
            items = soonest_first(
                self._repo.list_entries(State.ACTIVE, Kind.ITEM, name)
            )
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
        if key == DUE_VIEW_NAME and not self._is_list(key):
            return self.render_due()
        state = None if include_completed else State.ACTIVE
        if key in TASK_VIEW_NAMES:
            entries = self._repo.list_entries(state, kind=Kind.TASK)
            title = "Tasks"
        else:
            entries = self._repo.list_entries(state, kind=Kind.ITEM, list_name=key)
            title = key.capitalize()
        # A list 購物清單 from before it meant "shopping" keeps its name in the store.
        for old in self._repo.list_names(state):
            if old != key and _ZH_LIST_NAME_RE.fullmatch(old):
                if canonical_list_name(old) == ("tasks" if title == "Tasks" else key):
                    entries += self._repo.list_entries(state, Kind.ITEM, old)
        if not entries:
            return f"{title}: nothing open."
        if state is State.ACTIVE:
            entries = soonest_first(entries)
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
            "due_on": entry.due_on.isoformat() if entry.due_on else None,
        }

    # -- command handling ---------------------------------------------------

    def handle_command(self, command: str, argument: str) -> str:
        """Run one of ``QUICK_LIST_COMMANDS`` and return a reply."""
        command = command.lower()
        argument = (argument or "").strip()
        try:
            if command == "/add":
                if not argument:
                    return (
                        "Usage: /add [list:] text, for example /add shopping: oat milk"
                    )
                return self.describe_change("Added", self.add_text(argument))
            if command == "/list":
                return self.render_list(argument or None)
            if command == "/due":
                return self._due_command(argument)
            if command in ("/done", "/reopen"):
                if not argument:
                    return f"Usage: {command} <number>, using the # from /list"
                numbers = [parse_number(p) for p in re.split(r"[\s,]+", argument) if p]
                replies = [self._toggle(command, n) for n in numbers]
                return "\n".join(replies)
        except (ValidationError, EntryNotFound) as exc:
            return str(exc)
        return f"Unknown command {command}"

    def _due_command(self, argument: str) -> str:
        if not argument:
            return self.render_due()
        number, *words = argument.split(None, 1)
        entry_id = parse_number(number)
        if not words:
            return (
                "Usage: /due <number> <day>, for example /due 12 friday, "
                "or /due 12 none to remove the date"
            )
        change = self.edit(entry_id, due=words[0])
        return f"{self.describe_due(change.entry)} {change.note}".strip()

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
            return f"Reopened {self.describe(entry, due=True)}"
        except EntryNotFound as exc:
            return str(exc)


QUICK_LIST_COMMANDS = frozenset({"/add", "/list", "/due", "/done", "/reopen"})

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
    "Change",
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
