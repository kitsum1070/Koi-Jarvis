"""Deletes what was asked in Koi from the traces after 30 days.

The traces of a dashboard chat go when the chat is deleted. Koi keeps no chats,
so without this hers would stay for good.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from typing import Callable

from openjarvis.traces.store import TraceStore

logger = logging.getLogger(__name__)

KEEP_DAYS = 30
FIRST_WAIT = 60.0
CHECK_EVERY = 3600.0


class KoiTraceCleanUp:
    """A thread that looks every hour while the server runs."""

    def __init__(
        self, traces: TraceStore, *, clock: Callable[[], float] = time.time
    ) -> None:
        self._traces = traces
        self._clock = clock
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, name="jarvis-koi-traces", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        # Not at once, so that starting Jarvis stays quick.
        wait = FIRST_WAIT
        while not self._stop.wait(wait):
            self.run_once()
            wait = CHECK_EVERY

    def run_once(self) -> int:
        """Remove the traces that are old enough. Returns how many went."""
        try:
            removed = self._traces.forget_koi(self._clock() - KEEP_DAYS * 86400)
        except sqlite3.Error as exc:
            logger.warning("Could not remove Koi's old traces: %s", exc)
            return 0
        if removed:
            logger.info("Removed %d traces of Koi's requests", removed)
        return removed


__all__ = ["CHECK_EVERY", "FIRST_WAIT", "KEEP_DAYS", "KoiTraceCleanUp"]
