"""One backup a day while the Jarvis server runs.

``[backup]`` in config.toml has two settings: ``automatic = false`` turns the
daily backup off, and ``keep`` is how many daily ones to keep (14 at first).
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date
from typing import Any, Callable, Optional

from openjarvis.backup import restore, store
from openjarvis.backup.errors import BackupBusy
from openjarvis.core.user_config import config_section
from openjarvis.security.file_utils import secure_write_json

logger = logging.getLogger(__name__)

FIRST_WAIT = 60.0
CHECK_EVERY = 900.0
RETRY_AFTER = 3600.0


def automatic() -> bool:
    return config_section("backup").get("automatic", True) is not False


def keep_daily() -> int:
    keep = config_section("backup").get("keep", store.KEEP_DAILY)
    if isinstance(keep, bool) or not isinstance(keep, int) or keep < 1:
        return store.KEEP_DAILY
    return keep


def _problem_file():
    return store.backups_folder() / "daily-problem.json"


def last_problem() -> Optional[dict[str, Any]]:
    """Why the latest daily backup failed, or None if it did not."""
    data = restore.read_json(_problem_file())
    return data if data and isinstance(data.get("message"), str) else None


def is_due(now: float) -> bool:
    """Whether there is no daily backup yet from the day of *now*."""
    today = date.fromtimestamp(now)
    return not any(
        backup.kind == store.DAILY and date.fromtimestamp(backup.created_at) == today
        for backup in store.list_backups()
    )


def make_daily() -> store.Backup:
    """Make the daily backup, then remove the oldest ones over the limit."""
    try:
        made = store.create(store.DAILY)
    except Exception as exc:
        message = store.explain(exc)
        try:
            secure_write_json(_problem_file(), {"message": message, "at": time.time()})
        except OSError:  # the full disk that stopped the backup, for one
            logger.warning("The failed backup could not be noted: %s", message)
        raise
    _problem_file().unlink(missing_ok=True)
    tidy()
    return made


def delete(backup_id: str) -> None:
    """Delete a backup, unless it is about to be restored."""
    waiting = restore.requested()
    if waiting and waiting["backup_id"] == backup_id:
        raise BackupBusy(
            "This backup is restored at the next start. Cancel that before deleting it."
        )
    store.remove(backup_id)


def tidy() -> None:
    """Remove old automatic backups, but not one that is about to be restored."""
    waiting = restore.requested()
    store.remove_old(keep_daily(), [waiting["backup_id"]] if waiting else [])


class DailyBackup:
    """A thread that makes the daily backup when it is due."""

    def __init__(
        self, *, first_wait: float = FIRST_WAIT, clock: Callable[[], float] = time.time
    ) -> None:
        self._first_wait = first_wait
        self._clock = clock
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._loop, name="jarvis-backup", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        # Not at once, so that starting Jarvis stays quick.
        wait = self._first_wait
        while not self._stop.wait(wait):
            wait = CHECK_EVERY if self.run_once() else RETRY_AFTER

    def run_once(self) -> bool:
        """Make a backup if one is due. Returns False if that failed."""
        try:
            if automatic() and is_due(self._clock()):
                make_daily()
        except Exception as exc:  # noqa: BLE001 - told in Settings, tried again
            logger.warning("The daily backup failed: %s", store.explain(exc))
            logger.debug("Daily backup failure", exc_info=True)
            return False
        return True


__all__ = [
    "DailyBackup",
    "automatic",
    "delete",
    "is_due",
    "keep_daily",
    "last_problem",
    "make_daily",
    "tidy",
]
