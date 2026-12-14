"""Delivers reminders when they are due, from inside the Jarvis server.

One daemon thread sleeps until the next reminder (at most 30 seconds, so
reminders added by other processes are picked up), takes each due reminder
and shows it as a Windows notification. On the first attempt it also
publishes a ``reminder_due`` event, which the desktop buddy turns into a
speech bubble.

A reminder is marked done only once its notification was shown. If showing
it fails, it stays pending and is tried again after ``retry_delay`` seconds.
Other systems have no notification to show, so there the ``reminder_due``
event is the whole delivery.

Reminders that came due while Jarvis was closed are shown when it starts,
marked with the time they were due, unless they are more than
``MISSED_AFTER_HOURS`` old; those are only marked as missed. The same limit
ends the retries of a notification that keeps failing.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable, Optional

from openjarvis.platform.windows import IS_WINDOWS
from openjarvis.reminders.store import DONE, MISSED, Reminder, ReminderStore, get_store

logger = logging.getLogger(__name__)

MAX_SLEEP = 30.0
LATE_NOTE_SECONDS = 120
MISSED_AFTER_HOURS = 12
RETRY_FIRST = 30.0
RETRY_MAX = 300.0

Notifier = Callable[[Reminder, str], None]


def retry_delay(attempts: int) -> float:
    """Seconds to wait after the *attempts*-th failed try: 30 s, doubling to 5 min."""
    return min(RETRY_MAX, RETRY_FIRST * 2 ** max(0, attempts - 1))


def reminder_sound_on() -> bool:
    """``[reminders] sound`` in config.toml (default on), read at each reminder."""
    try:
        from openjarvis.core.user_config import config_section

        section = config_section("reminders")
    except Exception:  # noqa: BLE001 - a broken config must not stop reminders
        return True
    return section.get("sound", True) is not False


def _default_notifier(reminder: Reminder, footer: str) -> None:
    from openjarvis.reminders.notify import show_toast

    show_toast(
        "Reminder",
        reminder.text,
        footer,
        tag=f"r{reminder.id}",
        silent=not reminder_sound_on(),
    )


def _event_only(reminder: Reminder, footer: str) -> None:
    """No notification off Windows; the buddy event carries the reminder."""


def due_footer(reminder: Reminder, now: float) -> str:
    due = datetime.fromtimestamp(reminder.due_at)
    if now - reminder.due_at > LATE_NOTE_SECONDS:
        when = due.strftime("%H:%M")
        if due.date() != datetime.fromtimestamp(now).date():
            when = due.strftime("%H:%M on %a %d %b")
        if reminder.attempts > 1:
            # A retry: earlier attempts failed, so it was not only downtime.
            return f"Was due at {when}"
        return f"Was due at {when} (Jarvis was not running)"
    return f"Due {due.strftime('%H:%M')}"


class ReminderService:
    def __init__(
        self,
        store: Optional[ReminderStore] = None,
        *,
        notifier: Optional[Notifier] = None,
        bus: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._notifier = notifier or (_default_notifier if IS_WINDOWS else _event_only)
        self._bus = bus
        self._clock = clock
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def store(self) -> ReminderStore:
        if self._store is None:
            self._store = get_store()
        return self._store

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="jarvis-reminders", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        """Re-check now (a reminder was just added in this process)."""
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.deliver_due()
                nxt = self.store.next_due_at()
            except Exception:  # noqa: BLE001 - keep the thread alive
                logger.exception("Reminder check failed")
                nxt = None
            now = self._clock()
            wait = MAX_SLEEP if nxt is None else max(0.2, min(MAX_SLEEP, nxt - now))
            self._wake.wait(wait)
            self._wake.clear()

    def deliver_due(self) -> int:
        """Show every due reminder once. Returns how many were shown.

        A reminder whose notification fails stays pending and comes back
        from ``store.due`` after ``retry_delay``. The buddy bubble is
        published on the first attempt only, so a retry does not repeat it.
        """
        now = self._clock()
        shown = 0
        for candidate in self.store.due(now):
            reminder = self.store.start_delivery(candidate.id, now)
            if reminder is None:
                continue  # another process is delivering it
            if now - reminder.due_at > MISSED_AFTER_HOURS * 3600:
                self.store.finish_delivery(reminder.id, MISSED)
                continue
            footer = due_footer(reminder, now)
            try:
                self._notifier(reminder, footer)
            except Exception:  # noqa: BLE001 - log, retry later, keep going
                delay = retry_delay(reminder.attempts)
                logger.warning(
                    "Could not show reminder %s (attempt %d); trying again in %ds",
                    reminder.id,
                    reminder.attempts,
                    delay,
                    exc_info=True,
                )
                self.store.retry_later(reminder.id, now + delay)
            else:
                self.store.finish_delivery(reminder.id, DONE)
                shown += 1
            if reminder.attempts == 1:
                self._publish(reminder, footer)
        return shown

    def _publish(self, reminder: Reminder, footer: str) -> None:
        if self._bus is None:
            return
        try:
            from openjarvis.core.events import EventType

            self._bus.publish(
                EventType.REMINDER_DUE,
                {"id": reminder.id, "text": reminder.text, "note": footer},
            )
        except Exception:  # noqa: BLE001 - the buddy bubble is optional
            logger.debug("Could not publish reminder event", exc_info=True)


_SERVICE: Optional[ReminderService] = None


def start_service(bus: Any = None) -> ReminderService:
    """Start the process-wide reminder service (the server calls this)."""
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = ReminderService(bus=bus)
    _SERVICE.start()
    return _SERVICE


def wake_service() -> None:
    if _SERVICE is not None:
        _SERVICE.wake()


def service_running() -> bool:
    return (
        _SERVICE is not None
        and _SERVICE._thread is not None
        and _SERVICE._thread.is_alive()
    )


__all__ = [
    "ReminderService",
    "due_footer",
    "retry_delay",
    "service_running",
    "start_service",
    "wake_service",
]
