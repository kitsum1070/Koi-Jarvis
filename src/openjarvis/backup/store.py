"""Make, check, list and remove backups.

Backups are folders in ``<Jarvis home>/backups/saved``. A backup is put
together in a hidden folder and gets its name only when every file in it has
been read back, so a folder with a name is a whole backup. Nothing outside
``saved`` is ever removed, and nothing inside it that this module did not make.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

import openjarvis
from openjarvis.backup.contents import (
    CONFIG,
    DATABASE,
    FOLDER,
    PARTS,
    Source,
    folder_files,
    is_junction,
    sources,
)
from openjarvis.backup.errors import BackupError, BackupNotFound, DamagedSource
from openjarvis.backup.locks import Working
from openjarvis.backup.secrets import leave_out
from openjarvis.core.paths import get_config_dir
from openjarvis.security.file_utils import secure_mkdir, secure_write_json

logger = logging.getLogger(__name__)

DAILY = "daily"
MANUAL = "manual"
BEFORE_RESTORE = "before-restore"

KEEP_DAILY = 14
KEEP_BEFORE_RESTORE = 5

_MADE_BY = "koi-jarvis-backup"
_FORMAT = 1
_MANIFEST = "manifest.json"
_PARTIAL = ".partial-"
_ID = re.compile(r"\d{4}-\d{2}-\d{2}-\d{6}(?:-\d+)?-(?:daily|manual|before-restore)")

#: Left free on the disk, so that a backup is never what fills it.
_SPARE_SPACE = 200 * 1024 * 1024
#: Longest wait for a database that another program is writing to.
_DATABASE_WAIT = 30.0


@dataclass(frozen=True)
class Backup:
    """One finished backup, as its manifest describes it."""

    id: str
    folder: Path
    kind: str
    created_at: float
    #: The part of every ``contents`` key it covers, also those without a file.
    covered: dict[str, str]
    files: tuple[dict[str, Any], ...]
    #: Files that could not be read when it was made, so they are not in it.
    damaged: tuple[str, ...]
    #: Names of the settings in config.toml whose keys were left out.
    blank_settings: tuple[str, ...]

    @property
    def size(self) -> int:
        return sum(int(entry["size"]) for entry in self.files)

    @property
    def parts(self) -> list[str]:
        """The parts it can put back, in the order they are shown."""
        return [part for part in PARTS if part in self.covered.values()]


def backups_folder() -> Path:
    return get_config_dir() / "backups"


def saved_folder() -> Path:
    return backups_folder() / "saved"


def locks_folder() -> Path:
    return backups_folder() / ".locks"


# -- reading ----------------------------------------------------------------


def _is_real_folder(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink() and not is_junction(path)


def _read(folder: Path) -> Backup:
    if not _ID.fullmatch(folder.name) or not _is_real_folder(folder):
        raise BackupNotFound("This backup is not there any more.")
    try:
        data = json.loads((folder / _MANIFEST).read_text(encoding="utf-8"))
        if data["made_by"] != _MADE_BY:
            raise BackupNotFound("This backup was not made by Jarvis.")
        if data["format"] > _FORMAT:
            raise BackupError("This backup was made by a newer version of Jarvis.")
        files = tuple(dict(entry) for entry in data["files"])
        for entry in files:
            stored = Path(entry["stored"])
            inside = (folder / stored).resolve().is_relative_to(folder.resolve())
            if stored.is_absolute() or ".." in stored.parts or not inside:
                raise ValueError("a file outside the backup")
            int(entry["size"]), str(entry["key"]), str(entry["sha256"])
        return Backup(
            id=folder.name,
            folder=folder,
            kind=str(data["kind"]),
            created_at=float(data["created_at"]),
            covered={str(k): str(part) for k, part in data["covered"].items()},
            files=files,
            damaged=tuple(str(key) for key in data.get("damaged", ())),
            blank_settings=tuple(str(n) for n in data.get("blank_settings", ())),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise BackupError("This backup is damaged and cannot be used.") from exc


def get(backup_id: str) -> Backup:
    if not _ID.fullmatch(backup_id):
        raise BackupNotFound("There is no backup with this name.")
    return _read(saved_folder() / backup_id)


def list_backups() -> list[Backup]:
    """Every backup that can be read, newest first."""
    found = []
    try:
        folders = list(saved_folder().iterdir())
    except FileNotFoundError:
        return []
    for folder in folders:
        if not _ID.fullmatch(folder.name):
            continue
        try:
            found.append(_read(folder))
        except BackupError as exc:
            logger.warning("Backup %s is not listed: %s", folder.name, exc)
    return sorted(found, key=lambda b: (b.created_at, b.id), reverse=True)


# -- copying ----------------------------------------------------------------


def _connect(path: Path, mode: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=5)
    # The memory store brings its own copy of SQLite, which this copy cannot
    # see where file locks belong to the process (Linux, macOS). Closing as if
    # nobody else had the database open would delete the log under the store,
    # and everything it saved afterwards would be lost. So leave the log alone.
    keep_log = getattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE", None)
    if keep_log is not None:  # Python 3.12 and later
        conn.setconfig(keep_log, True)
    return conn


def check_database(path: Path) -> None:
    """Raise ``DamagedSource`` unless SQLite can read all of *path*."""
    try:
        with closing(_connect(path, "ro")) as conn:
            answer = conn.execute("PRAGMA quick_check").fetchone()
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        answer = None
    if not answer or answer[0] != "ok":
        raise DamagedSource(f"{path.name} is damaged.")


def _copy_database(source: Path, target: Path) -> None:
    """Copy a database that may be in use, with SQLite's own backup method.

    The copy is the database as it was at one moment, including what is still
    in its write-ahead log. Copying the file alone could miss that or tear it.
    """
    give_up = time.monotonic() + _DATABASE_WAIT

    def waiting(_status: int, _remaining: int, _total: int) -> None:
        if time.monotonic() > give_up:
            raise BackupError(f"{source.name} is in use. Try again later.")

    try:
        # Read and write, because reading may first have to finish or undo what
        # a program that crashed left in the log.
        with (
            closing(_connect(source, "rw")) as live,
            closing(sqlite3.connect(target)) as copy,
        ):
            live.backup(copy, progress=waiting, sleep=0.1)
            # One file, with no log beside it that could go missing.
            copy.execute("PRAGMA journal_mode = DELETE")
            _leave_out_connections(copy)
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        raise DamagedSource(f"{source.name} is damaged.") from None
    target.touch()  # an empty database is no file at all until now
    check_database(target)


def _leave_out_connections(copy: sqlite3.Connection) -> None:
    """Remove the messaging connections, which hold bot tokens."""
    if copy.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        ("channel_bindings",),
    ).fetchone():
        copy.execute("DELETE FROM channel_bindings")
        copy.commit()
        copy.execute("VACUUM")  # deleted rows stay in the file until this


def _read_steadily(path: Path) -> bytes:
    """The whole file, read again if it changed meanwhile."""
    for _ in range(5):
        before = path.stat()
        data = path.read_bytes()
        after = path.stat()
        if (before.st_mtime_ns, before.st_size) == (after.st_mtime_ns, after.st_size):
            return data
        time.sleep(0.1)
    raise BackupError(f"{path.name} keeps changing. Try again later.")


def digest(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def flush(path: Path) -> None:
    """Make sure *path* is on the disk and not only in memory."""
    if os.name == "nt" and path.is_dir():
        return  # Windows has no such thing for folders
    handle = os.open(path, os.O_RDWR if path.is_file() else os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def move(source: Path, target: Path) -> None:
    """Rename, waiting up to three seconds for Windows to let go of the file.

    Virus scanners and the search index open new files for a moment, and
    Windows refuses to rename an open file or the folder it is in.
    """
    for _ in range(30 if os.name == "nt" else 0):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(0.1)
    os.replace(source, target)


def need_space(folder: Path, wanted: int) -> None:
    free = shutil.disk_usage(folder).free
    if free < wanted + _SPARE_SPACE:
        raise BackupError(
            f"There is not enough free space on the disk: {free // 2**20:,} MB is"
            f" free and {(wanted + _SPARE_SPACE) // 2**20:,} MB is needed."
        )


def _present(source: Source) -> list[tuple[str, Path]]:
    """The files *source* has now, with their paths inside a folder."""
    if source.kind == FOLDER:
        return [
            (relative.as_posix(), source.path / relative)
            for relative in folder_files(source.path)
        ]
    return [("", source.path)] if source.path.is_file() else []


def _size(path: Path, kind: str) -> int:
    names = [path, path.with_name(path.name + "-wal")] if kind == DATABASE else [path]
    return sum(p.stat().st_size for p in names if p.exists())


def explain(exc: Exception) -> str:
    """What went wrong, for the user. Never holds the contents of a file."""
    if isinstance(exc, BackupError):
        return str(exc)
    text = str(exc).lower()
    if getattr(exc, "errno", None) == 28 or "disk is full" in text:
        return "The disk is full."
    if isinstance(exc, PermissionError):
        name = Path(str(exc.filename)).name if exc.filename else "A file"
        return f"{name} is in use by another program, or Jarvis may not use it."
    if "locked" in text or "busy" in text:
        return "One of Jarvis's databases is in use. Try again later."
    return f"Something went wrong ({type(exc).__name__}). The log has the details."


def create(kind: str = MANUAL) -> Backup:
    """Make a backup of everything, then remove old automatic ones.

    Either every file is copied and checked or no backup is made. Only a
    backup taken before a restore goes on past a damaged file, since a
    damaged file is a likely reason for the restore.
    """
    secure_mkdir(backups_folder())
    secure_mkdir(saved_folder())
    with Working(locks_folder()):
        return make(kind)


def make(kind: str) -> Backup:
    """``create`` for a caller that holds the ``Working`` lock."""
    saved = secure_mkdir(saved_folder())
    for leftover in saved.glob(_PARTIAL + "*"):
        try:
            _remove_folder(leftover)  # from a backup that was cut short
        except OSError as exc:  # tried again next time
            logger.warning("%s was not removed: %s", leftover.name, type(exc).__name__)
    everything = [(source, _present(source)) for source in sources()]
    need_space(
        saved,
        sum(_size(p, source.kind) for source, files in everything for _, p in files),
    )
    now = time.time()
    stamp = datetime.fromtimestamp(now).strftime("%Y-%m-%d-%H%M%S")
    partial = secure_mkdir(saved / f"{_PARTIAL}{stamp}-{os.getpid()}")
    try:
        entries: list[dict[str, Any]] = []
        damaged: list[str] = []
        blank: list[str] = []
        for source, files in everything:
            try:
                for inner, path in files:
                    entry = _add(partial, source, inner, path, blank)
                    if entry is not None:
                        entries.append(entry)
            except DamagedSource:
                if kind != BEFORE_RESTORE:
                    raise
                damaged.append(source.key)
        covered = {s.key: s.part for s, _ in everything if s.key not in damaged}
        manifest = {
            "made_by": _MADE_BY,
            "format": _FORMAT,
            "version": openjarvis.__version__,
            "kind": kind,
            "created_at": now,
            "covered": covered,
            "files": [e for e in entries if e["key"] in covered],
            "damaged": damaged,
            "blank_settings": blank,
        }
        secure_write_json(partial / _MANIFEST, manifest)
        for folder in {partial, *(p for p in partial.rglob("*") if p.is_dir())}:
            os.chmod(folder, 0o700)
            flush(folder)
        final = _free_name(saved, stamp, kind)
        move(partial, final)
        flush(saved)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    made = _read(final)
    logger.info("Backup %s made (%d files)", made.id, len(made.files))
    return made


def _free_name(saved: Path, stamp: str, kind: str) -> Path:
    number = 1
    while True:
        middle = f"-{number}" if number > 1 else ""
        name = saved / f"{stamp}{middle}-{kind}"
        if not name.exists():
            return name
        number += 1


def _add(
    partial: Path, source: Source, inner: str, path: Path, blank: list[str]
) -> Optional[dict[str, Any]]:
    """Copy one file into the backup and describe it."""
    stored = (
        Path(source.part, source.key, *inner.split("/"))
        if inner
        else Path(source.part, source.key)
    )
    target = partial / stored
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.kind == DATABASE:
        _copy_database(path, target)
    else:
        try:
            data = _read_steadily(path)
        except FileNotFoundError:
            return None  # removed since the folder was listed
        if source.key == CONFIG:
            try:
                text, names = leave_out(data.decode("utf-8"))
            except UnicodeDecodeError:
                raise DamagedSource("config.toml has a mistake in it.") from None
            data = text.encode("utf-8")
            blank.extend(names)
        target.write_bytes(data)
    os.chmod(target, 0o600)
    flush(target)
    return {
        "key": source.key,
        "path": inner,
        "stored": stored.as_posix(),
        "size": target.stat().st_size,
        "sha256": digest(target),
    }


# -- checking and removing --------------------------------------------------


def check(backup: Backup, keys: Optional[Iterable[str]] = None) -> None:
    """Raise ``BackupError`` unless every file is there and unchanged."""
    wanted = None if keys is None else set(keys)
    databases = {s.key for s in sources() if s.kind == DATABASE}
    for entry in backup.files:
        if wanted is not None and entry["key"] not in wanted:
            continue
        path = backup.folder / entry["stored"]
        try:
            whole = path.is_file() and digest(path) == entry["sha256"]
            if whole and entry["key"] in databases:
                check_database(path)
        except (OSError, DamagedSource, sqlite3.Error):
            whole = False
        if not whole:
            raise BackupError(
                f"This backup is damaged: {Path(entry['stored']).name} is missing"
                " or has changed."
            )


def _remove_folder(folder: Path) -> None:
    if _is_real_folder(folder) and folder.parent == saved_folder():
        shutil.rmtree(folder)


def remove(backup_id: str) -> None:
    """Delete one backup for good."""
    with Working(locks_folder()):
        _remove(get(backup_id))


def _remove(backup: Backup) -> None:
    # Renamed first, so that one half deleted is not taken for a whole one.
    going = backup.folder.with_name(f"{_PARTIAL}removed-{backup.id}")
    move(backup.folder, going)
    _remove_folder(going)
    logger.info("Backup %s removed", backup.id)


def remove_old(keep_daily: int = KEEP_DAILY, keep: Iterable[str] = ()) -> None:
    """Remove the oldest automatic backups, but none that the user made.

    Counted, not by age, so that a month without Jarvis removes nothing.
    """
    limits = {DAILY: max(1, keep_daily), BEFORE_RESTORE: KEEP_BEFORE_RESTORE}
    kept = set(keep)
    with Working(locks_folder()):
        found = list_backups()
        for kind, limit in limits.items():
            for backup in [b for b in found if b.kind == kind][limit:]:
                if backup.id in kept:
                    continue
                try:
                    _remove(backup)
                except OSError as exc:
                    logger.warning("Backup %s was not removed: %s", backup.id, exc)


__all__ = [
    "BEFORE_RESTORE",
    "Backup",
    "DAILY",
    "KEEP_DAILY",
    "MANUAL",
    "backups_folder",
    "check",
    "check_database",
    "create",
    "digest",
    "explain",
    "flush",
    "get",
    "list_backups",
    "locks_folder",
    "make",
    "move",
    "need_space",
    "remove",
    "remove_old",
    "saved_folder",
]
