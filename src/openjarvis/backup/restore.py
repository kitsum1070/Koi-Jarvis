"""Put a backup back, all of it or none of it.

The server keeps its databases open, so data is put back only while no server
runs: at once from a terminal, or, when asked for in the dashboard, the next
time Jarvis starts and before it opens anything.

The order is what keeps old and new from being mixed:

1. Check every file of the backup.
2. Make a backup of the data as it is now.
3. Prepare every new file beside the one it will replace. All copying happens
   here, so a full disk stops a restore before anything has changed.
4. Write down the renames to come, then make them.
5. Write down that they are done, then delete the replaced files.

If step 4 is cut short, by an error or a power cut, ``_recover`` undoes the
renames that were made. Jarvis calls it before it opens its data and does not
start until it has worked.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

from openjarvis.backup import store
from openjarvis.backup.contents import (
    CHATS,
    CONFIG,
    DATABASE,
    FOLDER,
    NEW_SUFFIX,
    OLD_SUFFIX,
    PARTS,
    Source,
    folder_files,
    sources,
)
from openjarvis.backup.errors import (
    BackupBusy,
    BackupError,
    DamagedSource,
    UnfinishedRestore,
)
from openjarvis.backup.locks import FileLock, ServersStopped, Working, server_slot
from openjarvis.backup.progress import keep_progress
from openjarvis.backup.secrets import put_back
from openjarvis.chats.carry_over import carry_over as keep_chats
from openjarvis.core.config import load_config
from openjarvis.core.user_config import config_file
from openjarvis.security.file_utils import secure_write_json

logger = logging.getLogger(__name__)

# SQLite's files beside a database. They belong to the database they were
# written for, so they are moved together with it.
_BESIDE = ("-wal", "-shm", "-journal")

_PREPARING = "preparing"
_SWAPPING = "swapping"
_DONE = "done"


def _journal() -> Path:
    return store.backups_folder() / "restore-journal.json"


def _request() -> Path:
    return store.backups_folder() / "restore-request.json"


def _result() -> Path:
    return store.backups_folder() / "last-restore.json"


def read_json(path: Path) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# -- renames that can be undone ---------------------------------------------


@dataclass
class _Change:
    """One file to replace, or to remove when there is no new one."""

    target: Path
    #: What to put there: a file of the backup, or None to remove the target.
    stored: Optional[Path] = None
    key: str = ""
    #: Which of the target and the files beside it there were at the start.
    existed: list[str] = field(default_factory=list)
    #: Where the replaced file stays, if it could not be read and copied.
    keep_as: str = ""

    @property
    def new(self) -> Path:
        return self.target.with_name(self.target.name + NEW_SUFFIX)

    def old(self, beside: str) -> Path:
        return self.target.with_name(self.target.name + beside + OLD_SUFFIX)

    def now(self, beside: str) -> Path:
        return self.target.with_name(self.target.name + beside)

    def to_json(self) -> dict[str, Any]:
        return {
            "target": str(self.target),
            "replaces": self.stored is not None,
            "existed": self.existed,
            "keep_as": self.keep_as,
        }


def _write_journal(state: str, changes: list[_Change], outcome: Any = None) -> None:
    # What starts meanwhile looks at the journal, and Windows does not replace a
    # file that is open, so this waits a moment for it.
    new = _journal().with_name(_journal().name + ".new")
    secure_write_json(
        new,
        {
            "state": state,
            "changes": [change.to_json() for change in changes],
            "outcome": outcome,
        },
    )
    store.move(new, _journal())
    store.flush(_journal().parent)


def _look(changes: list[_Change]) -> None:
    """Note which files there are now, just before they are moved."""
    for change in changes:
        beside = ("", *_BESIDE) if change.key.endswith(".db") else ("",)
        change.existed = [b for b in beside if change.now(b).exists()]
        for b in beside:
            # Left by an earlier restore. Undoing this one must not find it.
            change.old(b).unlink(missing_ok=True)


def _swap(change: _Change) -> None:
    # The database goes last and comes back first, so at no moment is there a
    # database beside another one's log.
    for beside in [b for b in _BESIDE if b in change.existed] + [""]:
        if beside in change.existed:
            store.move(change.now(beside), change.old(beside))
    if change.stored is not None:
        store.move(change.new, change.target)


def _undo(entry: dict[str, Any]) -> None:
    """Bring one file back. Safe to repeat, and to run on one not yet moved."""
    change = _Change(Path(entry["target"]), keep_as=entry.get("keep_as", ""))
    if "" in entry["existed"]:
        if change.old("").exists():
            store.move(change.old(""), change.target)
    elif entry["replaces"] and not change.new.exists():
        # There was no such file before, so the one there now is the new one.
        change.target.unlink(missing_ok=True)
    for beside in entry["existed"]:
        if beside and change.old(beside).exists():
            store.move(change.old(beside), change.now(beside))
    _delete_new(entry)


def _delete_new(entry: dict[str, Any]) -> None:
    new = _Change(Path(entry["target"])).new
    for beside in ("", *_BESIDE):
        new.with_name(new.name + beside).unlink(missing_ok=True)


def _finish(entry: dict[str, Any]) -> None:
    """Delete what a finished restore replaced."""
    change = _Change(Path(entry["target"]))
    for beside in entry["existed"]:
        old = change.old(beside)
        if entry["keep_as"] and not beside and old.exists():
            store.move(old, change.target.with_name(entry["keep_as"]))
        else:
            old.unlink(missing_ok=True)


def unfinished() -> bool:
    """Whether a restore was cut short, or is running in another process."""
    if not _journal().exists():
        return False
    journal = read_json(_journal())
    return journal is None or journal.get("state") != _DONE


def _recover() -> None:
    """Undo a restore that was cut short, or tidy up after one that was not."""
    if not _journal().exists():
        return
    journal = read_json(_journal())
    try:
        if journal is None:
            raise ValueError("the journal cannot be read")
        entries = journal["changes"]
        if journal["state"] == _DONE:
            _write_result(journal["outcome"])
            for entry in entries:
                _finish(entry)
        elif journal["state"] == _PREPARING:
            for entry in entries:
                _delete_new(entry)
        else:
            for entry in reversed(entries):
                _undo(entry)
        for folder in {Path(entry["target"]).parent for entry in entries}:
            if folder.is_dir():
                store.flush(folder)
        _journal().unlink()
        store.flush(_journal().parent)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if not unfinished():
            # The restored data is whole; only the replaced files are left.
            logger.warning("Replaced files not deleted yet: %s", type(exc).__name__)
            return
        logger.error("A restore could not be undone: %s", type(exc).__name__)
        raise UnfinishedRestore(
            "A restore of a backup was cut short and could not be undone yet, so"
            " Jarvis has not opened its data. Close other programs that may be"
            " using it and start Jarvis again."
            + (f" {store.explain(exc)}" if isinstance(exc, OSError) else "")
        ) from exc


# -- preparing the new files --------------------------------------------------


@dataclass(frozen=True)
class Restored:
    """What a restore did."""

    parts: list[str]
    #: The backup of the data as it was just before.
    safety_id: str
    #: Settings whose keys have to be entered again.
    keys_missing: list[str]
    #: New names of files that could not be read, kept where they were.
    kept_files: list[str]


def _keys_of(backup: store.Backup, parts: Optional[Iterable[str]]) -> set[str]:
    wanted = list(backup.parts if parts is None else parts)
    if not wanted:
        raise BackupError("Choose at least one part to restore.")
    for part in wanted:
        if part not in PARTS:
            raise BackupError(f"There is no part called {part}.")
        if part not in backup.parts:
            raise BackupError(f"This backup does not hold {PARTS[part]}.")
    return {key for key, part in backup.covered.items() if part in wanted}


def check(backup: store.Backup, parts: Optional[Iterable[str]] = None) -> None:
    """Raise ``BackupError`` if *parts* of *backup* cannot be put back."""
    store.check(backup, _keys_of(backup, parts))


def _changes(backup: store.Backup, keys: set[str], config: Path) -> list[_Change]:
    """Every file to replace or remove, for a Jarvis that uses *config*."""
    changes: list[_Change] = []
    for source in sources(config):
        if source.key not in keys:
            continue
        stored = {
            entry["path"]: backup.folder / entry["stored"]
            for entry in backup.files
            if entry["key"] == source.key
        }
        if source.kind == FOLDER:
            names = {p.as_posix() for p in folder_files(source.path)} | set(stored)
            for name in sorted(names):
                target = source.path / name
                if not target.parent.resolve().is_relative_to(source.path):
                    raise BackupError("This backup is damaged and cannot be used.")
                changes.append(_Change(target, stored.get(name), source.key))
        elif source.key != CHATS or stored:  # no restore takes chats out
            changes.append(_Change(source.path, stored.get(""), source.key))
    return [c for c in changes if c.stored is not None or c.target.exists()]


def _prepare_config(stored: Path, missing: list[str], blank: Iterable[str]) -> str:
    """The backup's config.toml with the keys that Jarvis has now."""
    text = stored.read_bytes().decode("utf-8")
    try:
        current = config_file().read_bytes().decode("utf-8")
        text, kept = put_back(text, current)
    except (FileNotFoundError, UnicodeDecodeError, DamagedSource):
        kept = []  # there is no file to take keys from
    missing.extend(name for name in blank if name not in kept)
    return text


def _prepare(
    changes: list[_Change],
    now: dict[str, Source],
    config_text: Optional[str],
    damaged: Iterable[str],
    undo: bool,
) -> None:
    """Put each new file beside the one it replaces, and check it there."""
    kinds = {source.key: source.kind for source in now.values()}
    for change in changes:
        if change.stored is None:
            continue
        change.target.parent.mkdir(parents=True, exist_ok=True)
        if change.key == CONFIG and config_text is not None:
            # Bytes, so that the file keeps its line endings.
            change.new.touch(mode=0o600)
            change.new.write_bytes(config_text.encode("utf-8"))
            store.flush(change.new)
            continue
        shutil.copyfile(change.stored, change.new)
        os.chmod(change.new, 0o600)
        if change.key == CHATS:
            there = change.target.is_file() and change.key not in damaged
            keep_chats(change.new, change.target if there else None, undo=undo)
        elif change.key not in damaged:
            if kinds[change.key] == DATABASE:
                keep_progress(change.key, change.new, now[change.key].path)
        if kinds[change.key] == DATABASE:
            store.check_database(change.new)
        elif store.digest(change.new) != store.digest(change.stored):
            raise BackupError(f"{change.target.name} was not copied correctly.")
        store.flush(change.new)


# -- restoring ----------------------------------------------------------------


def check_servers_stopped() -> None:
    """Raise ``BackupBusy`` while a server is running."""
    with ServersStopped(store.locks_folder()):
        pass


def restore_now(backup_id: str, parts: Optional[Iterable[str]] = None) -> Restored:
    """Put a backup back. Refuses while a server is running."""
    with ServersStopped(store.locks_folder()):
        _recover()
        cancel_request()
        return _recorded(backup_id, None if parts is None else list(parts))


def _recorded(backup_id: str, parts: Optional[list[str]]) -> Restored:
    """``_restore``, with its outcome kept for the dashboard to show."""
    outcome: dict[str, Any] = {
        "backup_id": backup_id,
        "at": time.time(),
        "ok": False,
        # Stays when the process ends before there is a better answer.
        "message": "Jarvis was stopped during the restore, so nothing was changed.",
    }
    try:
        outcome["backup_created_at"] = store.get(backup_id).created_at
    except BackupError:
        pass
    _write_result(outcome)
    try:
        done = _restore(backup_id, parts, outcome)
    except Exception as exc:
        logger.warning("Restoring %s failed: %s", backup_id, type(exc).__name__)
        _write_result({**outcome, "message": store.explain(exc)})
        raise
    logger.info(
        "Backup %s restored; %s holds what was there", backup_id, done.safety_id
    )
    return done


def _write_result(outcome: dict[str, Any]) -> None:
    try:
        secure_write_json(_result(), outcome)
    except OSError as exc:  # telling about it must not decide the restore
        logger.warning("The restore was not recorded: %s", type(exc).__name__)


def _restore(
    backup_id: str, parts: Optional[list[str]], outcome: dict[str, Any]
) -> Restored:
    with Working(store.locks_folder()):
        backup = store.get(backup_id)
        keys = _keys_of(backup, parts)
        store.check(backup, keys)
        safety = store.make(store.BEFORE_RESTORE)

        missing: list[str] = []
        config_text = None
        layout = config_file()
        stored_config = next(
            (backup.folder / e["stored"] for e in backup.files if e["key"] == CONFIG),
            None,
        )
        if CONFIG in keys and stored_config is not None:
            config_text = _prepare_config(stored_config, missing, backup.blank_settings)
            layout = stored_config  # its paths are the ones Jarvis will use
        changes = _changes(backup, keys, layout)
        store.need_space(
            store.backups_folder(),
            sum(c.stored.stat().st_size for c in changes if c.stored is not None),
        )
        stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
        for change in changes:
            if change.key in safety.damaged:
                change.keep_as = f"{change.target.name}.damaged-{stamp}"
        done = Restored(
            parts=[p for p in backup.parts if p in {backup.covered[k] for k in keys}],
            safety_id=safety.id,
            keys_missing=missing,
            kept_files=[c.keep_as for c in changes if c.keep_as],
        )
        now = {source.key: source for source in sources()}
        try:
            _write_journal(_PREPARING, changes)
            undo = backup.kind == store.BEFORE_RESTORE
            _prepare(changes, now, config_text, safety.damaged, undo)
            _look(changes)
            _write_journal(_SWAPPING, changes)
            for change in changes:
                _swap(change)
            for folder in {change.target.parent for change in changes}:
                if folder.is_dir():
                    store.flush(folder)
            _write_journal(
                _DONE, changes, {**outcome, "ok": True, "message": "", **asdict(done)}
            )
        except BaseException:
            _recover()
            raise
        _recover()  # records the outcome and deletes the replaced files
        return done


# -- asking for a restore at the next start -----------------------------------


def request(backup_id: str, parts: Optional[Iterable[str]] = None) -> None:
    """Restore *backup_id* the next time Jarvis starts."""
    backup = store.get(backup_id)
    chosen = list(backup.parts if parts is None else parts)
    check(backup, chosen)
    secure_write_json(
        _request(),
        {"backup_id": backup.id, "parts": chosen, "requested_at": time.time()},
    )


def cancel_request() -> None:
    _request().unlink(missing_ok=True)


def requested() -> Optional[dict[str, Any]]:
    """The restore that is waiting for the next start, if any."""
    data = read_json(_request())
    if data is None or not isinstance(data.get("backup_id"), str):
        return None
    parts = data.get("parts")
    known = [p for p in parts if p in PARTS] if isinstance(parts, list) else []
    return {"backup_id": data["backup_id"], "parts": known}


def last_result() -> Optional[dict[str, Any]]:
    """How the last restore went, for the dashboard."""
    return read_json(_result())


# -- starting -------------------------------------------------------------------

#: How long to wait for a restore that another process is finishing or undoing.
#: The server, the dashboard and Koi are started at the same moment.
_PATIENCE = 60.0
_IN_PROGRESS = "A backup is being restored. Try again when it has finished."

# Held until this process ends, so that no restore starts under a server.
_slot: Optional[FileLock] = None


@contextmanager
def _alone() -> Iterator[None]:
    """``ServersStopped``, after a restore in another process has ended."""
    give_up = time.monotonic() + _PATIENCE
    stopped = ServersStopped(store.locks_folder())
    while True:
        try:
            stopped.__enter__()
            break
        except BackupBusy:
            if not unfinished():
                raise
            if time.monotonic() > give_up:
                raise BackupBusy(_IN_PROGRESS) from None
        time.sleep(0.2)
    try:
        yield
    finally:
        stopped.__exit__()


def _mark_running() -> Optional[FileLock]:
    """A server's lock, waiting for a restore that holds all of them."""
    give_up = time.monotonic() + _PATIENCE
    while (slot := server_slot(store.locks_folder())) is None:
        if time.monotonic() > give_up:
            break
        time.sleep(0.2)
    return slot


def prepare_start() -> Optional[Restored]:
    """Call before a server opens any data.

    Undoes a restore that was cut short, carries out one that was asked for,
    and marks this process as a running server. A restore that fails has
    changed nothing, so the server starts with the data it had.
    """
    global _slot
    done = None
    if _journal().exists() or _request().exists():
        try:
            with _alone():
                _recover()
                waiting = requested()
                # Taken away first: a restore that fails must not run again at
                # every start.
                cancel_request()
                if waiting is not None:
                    try:
                        done = _recorded(waiting["backup_id"], waiting["parts"])
                    except UnfinishedRestore:
                        raise
                    except Exception as exc:  # noqa: BLE001 - recorded for the user
                        logger.warning("No restore: %s", store.explain(exc))
        except BackupError as exc:
            if unfinished():
                raise UnfinishedRestore(str(exc)) from exc
            # Another server is running; the restore waits until both stopped.
            logger.warning("The restore that was asked for has to wait: %s", exc)
        load_config.cache_clear()  # config.toml may be another one now
    try:
        _slot = _slot or _mark_running()
    except OSError as exc:
        logger.warning("Could not mark this server as running: %s", exc)
        return done
    if _slot is None:
        raise UnfinishedRestore(_IN_PROGRESS)
    return done


def ensure_whole() -> None:
    """For short commands: undo a restore that was cut short, if there is one."""
    if unfinished():
        try:
            with _alone():
                _recover()
        except BackupBusy:
            if unfinished():
                raise
            # The process that was restoring runs on as a server.
        load_config.cache_clear()


__all__ = [
    "Restored",
    "cancel_request",
    "check",
    "check_servers_stopped",
    "ensure_whole",
    "last_result",
    "prepare_start",
    "read_json",
    "request",
    "requested",
    "restore_now",
    "unfinished",
]
