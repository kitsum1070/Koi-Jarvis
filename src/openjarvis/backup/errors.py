"""Failures whose message is shown to the user as it is."""

from __future__ import annotations


class BackupError(Exception):
    """A backup or a restore did not happen. Nothing was changed."""


class BackupBusy(BackupError):
    """Another backup or restore is using the files."""


class BackupNotFound(BackupError):
    """There is no such backup."""


class DamagedSource(BackupError):
    """One of Jarvis's own files cannot be read, so it cannot be copied."""


class UnfinishedRestore(BackupError):
    """A restore stopped half way and could not be undone yet.

    Jarvis must not open its data until ``restore.recover`` succeeds.
    """


__all__ = [
    "BackupBusy",
    "BackupError",
    "BackupNotFound",
    "DamagedSource",
    "UnfinishedRestore",
]
