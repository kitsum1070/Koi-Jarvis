"""What a backup covers, and where each file is on this computer.

Left out on purpose: saved sign-ins and keys (``credentials.toml``,
``cloud-keys.env``, ``connectors/``, ``mcp/``, the vault, Voice Clip's token
and certificates), Koi's own settings, text indexed from uploads and connected apps
(``knowledge.db``), waiting approvals, IG Digest pictures, models, logs, traces and
usage records. ``secrets`` takes the keys out of ``config.toml``.
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping

from openjarvis.core.paths import get_config_dir
from openjarvis.core.user_config import config_file, read_config
from openjarvis.security.file_policy import (
    DEFAULT_SENSITIVE_PATTERNS,
    EXTRA_SENSITIVE_PATTERNS,
)

DATABASE = "database"
FILE = "file"
FOLDER = "folder"

CONFIG = "config.toml"
AGENTS = "agents.db"
SCHEDULER = "scheduler.db"
REMINDERS = "reminders.db"
CHATS = "chats.db"

#: The parts a restore can be limited to, with the names shown for them.
PARTS: dict[str, str] = {
    "reminders": "Reminders",
    "lists": "Lists and tasks",
    "chats": "Chats",
    "memories": "Memories",
    "agents": "Agents and schedules",
    "ig_digest": "IG Digest",
    "settings": "Settings and skills",
}

# Endings of the files a restore keeps beside the real ones while it works.
NEW_SUFFIX = ".restore-new"
OLD_SUFFIX = ".restore-old"


@dataclass(frozen=True)
class Source:
    """One database, file or folder of Jarvis's."""

    key: str
    part: str
    kind: str
    path: Path


def _setting(data: Mapping[str, Any], *keys: str) -> str:
    node: Any = data
    for key in keys:
        node = node.get(key) if isinstance(node, Mapping) else None
    return node.strip() if isinstance(node, str) else ""


def sources(config: Path | None = None) -> list[Source]:
    """Everything a backup covers, at the places *config* names.

    *config* is read as it is on disk, without ``load_config``, because a
    restore has to know where the settings it puts back will look.
    """
    home = get_config_dir()
    data = read_config(config or config_file())

    def at(default: str, *settings: tuple[str, ...]) -> Path:
        named = next((v for s in settings if (v := _setting(data, *s))), "")
        if named and settings[0][0] == "igdigest":  # the only one that does this
            named = os.path.expandvars(named)
        path = Path(named).expanduser() if named else home / default
        # A replaced link would leave the file it points to unchanged.
        return path.resolve()

    storage = ("tools", "storage")
    notes = "memory_files"
    facts = at("memory_facts.jsonl", ("memory", "facts_path"), (*storage, "facts_path"))
    voice = at("voiceclip", ("voiceclip", "data_dir"))
    digest = at("igdigest", ("igdigest", "data_dir"))
    profile = digest / "profile.md"
    if _setting(data, "igdigest", "profile_path"):
        profile = at("", ("igdigest", "profile_path"))

    found = [
        Source(key, part, kind, path)
        for part, kind, key, path in (
            ("reminders", DATABASE, REMINDERS, at(REMINDERS)),
            (
                "lists",
                DATABASE,
                "quick_lists.db",
                at("quick_lists.db", ("tools", "quick_lists", "db_path")),
            ),
            ("chats", DATABASE, CHATS, at(CHATS)),
            (
                "memories",
                DATABASE,
                "memory.db",
                at("memory.db", ("memory", "db_path"), (*storage, "db_path")),
            ),
            ("memories", DATABASE, "knowledge_graph.db", at("knowledge_graph.db")),
            ("memories", FILE, "memory_facts.jsonl", facts),
            # Hashes of deleted memories, which are not to be learned again.
            (
                "memories",
                FILE,
                "memory_facts.jsonl.forgotten",
                facts.with_name(facts.name + ".forgotten"),
            ),
            ("memories", FILE, "MEMORY.md", at("MEMORY.md", (notes, "memory_path"))),
            ("memories", FILE, "USER.md", at("USER.md", (notes, "user_path"))),
            ("agents", DATABASE, AGENTS, at(AGENTS, ("agent_manager", "db_path"))),
            ("agents", DATABASE, SCHEDULER, at(SCHEDULER, ("scheduler", "db_path"))),
            (
                "agents",
                FOLDER,
                "operators",
                at("operators", ("operators", "manifests_dir")),
            ),
            ("agents", FOLDER, "agent_configs", at("agent_configs")),
            ("agents", FOLDER, "agents", at("agents")),
            ("agents", FOLDER, "templates", at("templates")),
            ("ig_digest", DATABASE, "collection.db", digest / "collection.db"),
            ("ig_digest", FILE, "profile.md", profile),
            ("settings", FILE, CONFIG, config_file().resolve()),
            ("settings", FILE, "SOUL.md", at("SOUL.md", (notes, "soul_path"))),
            ("settings", FOLDER, "personas", at("personas")),
            ("settings", FOLDER, "prompts", at("prompts")),
            ("settings", FOLDER, "recipes", at("recipes")),
            ("settings", FOLDER, "skills", at("skills", ("skills", "skills_dir"))),
            (
                "settings",
                FILE,
                "tool-descriptions.toml",
                at("tools/descriptions.toml"),
            ),
            ("settings", FILE, "replacements.txt", voice / "replacements.txt"),
            ("settings", FILE, "vocab.txt", voice / "vocab.txt"),
        )
    ]
    # Restoring a folder removes what was added to it since. That must never
    # reach a folder of the user's own that a setting points to.
    return [s for s in found if s.kind != FOLDER or home in s.path.parents]


def folder_files(folder: Path) -> Iterator[Path]:
    """The files in *folder* that a backup copies, relative to it.

    Links are not followed. Files named like keys or sign-ins, and those this
    package works with, are left where they are.
    """
    if not folder.is_dir():
        return
    for parent, folders, names in os.walk(folder):
        here = Path(parent)
        folders[:] = sorted(
            name
            for name in folders
            if name not in (".git", "node_modules", "__pycache__")
            and not (here / name).is_symlink()
            and not is_junction(here / name)
        )
        for name in sorted(names):
            path = here / name
            if not (path.is_symlink() or _is_private(name)) and path.is_file():
                yield path.relative_to(folder)


def is_junction(path: Path) -> bool:
    """Whether *path* is a Windows junction (``Path.is_junction`` needs 3.12)."""
    try:
        tag = getattr(os.lstat(path), "st_reparse_tag", 0)
        return tag == 0xA0000003  # IO_REPARSE_TAG_MOUNT_POINT
    except OSError:
        return False


def _is_private(name: str) -> bool:
    lowered = name.lower()
    return lowered.endswith((NEW_SUFFIX, OLD_SUFFIX)) or any(
        fnmatch.fnmatch(lowered, pattern)
        for pattern in DEFAULT_SENSITIVE_PATTERNS | EXTRA_SENSITIVE_PATTERNS
    )


__all__ = [
    "AGENTS",
    "CHATS",
    "CONFIG",
    "DATABASE",
    "FILE",
    "FOLDER",
    "NEW_SUFFIX",
    "OLD_SUFFIX",
    "PARTS",
    "SCHEDULER",
    "Source",
    "folder_files",
    "is_junction",
    "sources",
]
