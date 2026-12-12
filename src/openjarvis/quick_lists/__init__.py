"""Quick lists: capture tasks and list items in one short message.

A task has no list; a list item belongs to a named list (``inbox`` by
default, with ``shopping`` and ``accommodation`` offered out of the box).
The data lives in one SQLite file under the OpenJarvis data directory.

Reminders (one per task, delivered once, recovered after a restart) are not
implemented.  ``openjarvis.scheduler.TaskScheduler`` runs model prompts through
``JarvisSystem.ask`` and has no delivery target, so a deterministic reminder
needs its own store of due times plus the channel and chat id that created the
task, polled by a server-owned thread that sends through the bound channel.
"""

from openjarvis.quick_lists.entries import (
    DEFAULT_LIST,
    DEFAULT_LISTS,
    MAX_TITLE_LENGTH,
    Clock,
    Entry,
    Kind,
    State,
    SystemClock,
    ValidationError,
    normalise_list_name,
    normalise_title,
    parse_kind,
)
from openjarvis.quick_lists.service import (
    QUICK_LIST_COMMANDS,
    ConfigError,
    QuickLists,
    QuickListSettings,
    get_quick_lists,
    parse_add_text,
)
from openjarvis.quick_lists.store import EntryNotFound, Repository

__all__ = [
    "DEFAULT_LIST",
    "DEFAULT_LISTS",
    "MAX_TITLE_LENGTH",
    "QUICK_LIST_COMMANDS",
    "Clock",
    "ConfigError",
    "Entry",
    "EntryNotFound",
    "Kind",
    "QuickListSettings",
    "QuickLists",
    "Repository",
    "State",
    "SystemClock",
    "ValidationError",
    "get_quick_lists",
    "normalise_list_name",
    "normalise_title",
    "parse_add_text",
    "parse_kind",
]
