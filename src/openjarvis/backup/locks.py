"""Locks between Jarvis processes that share one data folder.

The operating system drops them when a process ends, however it ends, so a
crash cannot leave one behind.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import IO, Optional

from openjarvis.backup.errors import BackupBusy
from openjarvis.security.file_utils import secure_mkdir

# Each running server holds one of these; a restore needs all of them.
_SERVER_SLOTS = 8


class FileLock:
    """An exclusive lock on *path*, never waited for."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._file: Optional[IO[bytes]] = None

    def acquire(self) -> bool:
        secure_mkdir(self._path.parent)
        handle = open(self._path, "a+b")
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._file = handle
        return True

    def release(self) -> None:
        handle, self._file = self._file, None
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            handle.close()  # on other systems this drops the lock


class Working:
    """Held while a backup is made, removed or restored: one at a time."""

    def __init__(self, folder: Path) -> None:
        self._lock = FileLock(folder / "work.lock")

    def __enter__(self) -> "Working":
        if not self._lock.acquire():
            raise BackupBusy("Another backup or restore is running. Try again soon.")
        return self

    def __exit__(self, *exc: object) -> None:
        self._lock.release()


class ServersStopped:
    """Held while data is put back: no server can be running, or start."""

    def __init__(self, folder: Path) -> None:
        self._slots = _slots(folder)
        self._held: list[FileLock] = []

    def __enter__(self) -> "ServersStopped":
        for slot in self._slots:
            if not slot.acquire():
                self.__exit__()
                raise BackupBusy("Jarvis is running. Stop it first.")
            self._held.append(slot)
        return self

    def __exit__(self, *exc: object) -> None:
        for slot in self._held:
            slot.release()
        self._held = []


def _slots(folder: Path) -> list[FileLock]:
    return [FileLock(folder / f"server-{n}.lock") for n in range(_SERVER_SLOTS)]


def server_slot(folder: Path) -> Optional[FileLock]:
    """Mark this process as a running server until it ends.

    Returns None when every slot is taken, which means a restore is running.
    """
    return next((slot for slot in _slots(folder) if slot.acquire()), None)


__all__ = ["FileLock", "ServersStopped", "Working", "server_slot"]
