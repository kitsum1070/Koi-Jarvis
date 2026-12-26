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
marked with the time they were due. Those more than ``MISSED_AFTER_HOURS``
old are marked as missed and told about together, in one notification that
opens the dashboard's Reminders page. The same limit ends the retries of a
notification that keeps failing. A repeating reminder
moves on from a missed time to its latest one, so it is shown once however
long Jarvis was closed (see ``ReminderStore``).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace
from datetime import datetime
from typing import Any, Callable, Optional, Sequence

from openjarvis.platform.windows import IS_WINDOWS
from openjarvis.reminders.store import (
    DONE,
    MISSED,
    MISSED_AFTER_HOURS,
    Reminder,
    ReminderStore,
    get_store,
)

logger = logging.getLogger(__name__)

MAX_SLEEP = 30.0
LATE_NOTE_SECONDS = 120
RETRY_FIRST = 30.0
RETRY_MAX = 300.0
#: How often to try a notification about missed reminders: about 90 minutes.
MISSED_NOTICE_TRIES = 20
_NAMED_MISSED = 3

Notifier = Callable[[Reminder, str], None]
MissedNotifier = Callable[[str, str], None]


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


def _toast_tag(reminder: Reminder) -> str:
    return f"r{reminder.number}"  # a repeat replaces its last notification


def _default_notifier(reminder: Reminder, footer: str) -> None:
    from openjarvis.reminders.notify import show_toast

    show_toast(
        "Reminder",
        reminder.text,
        footer,
        tag=_toast_tag(reminder),
        silent=not reminder_sound_on(),
    )


def _missed_toast(url: str) -> MissedNotifier:
    def show(title: str, names: str) -> None:
        from openjarvis.reminders.notify import show_toast

        show_toast(
            title,
            names,
            tag="missed",
            silent=not reminder_sound_on(),
            open_url=url,
        )

    return show


def snoozed(store: ReminderStore, original: Reminder) -> None:
    """Let go of a reminder that has just been set again with ``create_later``.

    Its Windows notification is taken back, as the Snooze button there would set it
    a second time, and the desktop buddy drops it from her bubble. If the series has
    gone off again since, what is on show is that later time, so it stays.
    """
    wake_service()
    later_shown = store.later_time_shown(original)
    if IS_WINDOWS and not (later_shown and original.repeat_rule):
        # In the background, as PowerShell takes a second or two.
        threading.Thread(
            target=_withdraw_toast,
            args=(original,),
            name="jarvis-withdraw",
            daemon=True,
        ).start()
    if _SERVICE is not None and not later_shown:
        _SERVICE.publish_snoozed(original)


def _withdraw_toast(reminder: Reminder) -> None:
    from openjarvis.reminders.notify import withdraw_toast

    try:
        withdraw_toast(_toast_tag(reminder))
    except Exception:  # noqa: BLE001 - the reminder itself is snoozed already
        logger.warning(
            "Could not remove the notification of reminder %s",
            reminder.id,
            exc_info=True,
        )


def _event_only(reminder: Any, footer: str) -> None:
    """No notification off Windows; the buddy event carries the reminder."""


def missed_title(count: int) -> str:
    return f"{count} reminders were missed while Jarvis or the PC was off"


def missed_names(missed: Sequence[Reminder]) -> str:
    """'pay rent, call mum, water plants and 2 more'."""
    names = ", ".join(r.text for r in missed[:_NAMED_MISSED])
    more = len(missed) - _NAMED_MISSED
    return f"{names} and {more} more" if more > 0 else names


def due_footer(reminder: Reminder, now: float) -> str:
    due = datetime.fromtimestamp(reminder.due_at)
    if reminder.status == MISSED:
        when = due.strftime("%H:%M on %a %d %b")
        return f"Missed: was due at {when} (Jarvis was not running)"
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
        missed_notifier: Optional[MissedNotifier] = None,
        dashboard_url: str = "",
        bus: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        if missed_notifier is None and notifier is None and IS_WINDOWS:
            missed_notifier = _missed_toast(
                f"{dashboard_url}/reminders" if dashboard_url else ""
            )
        self._notifier = notifier or (_default_notifier if IS_WINDOWS else _event_only)
        self._missed_notifier = missed_notifier or _event_only
        # Missed reminders whose notification has not been shown yet.
        self._untold: list[Reminder] = []
        self._tell_tries = 0
        self._tell_at = 0.0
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
        missed: list[Reminder] = []
        missed_repeat = False
        for candidate in self.store.due(now):
            reminder = self.store.start_delivery(candidate.id, now)
            if reminder is None:
                continue  # another process is delivering it
            too_old = now - reminder.due_at > MISSED_AFTER_HOURS * 3600
            if too_old or self.store.is_superseded(reminder, now):
                self.store.finish_delivery(reminder.id, MISSED, now)
                missed_repeat = missed_repeat or reminder.repeat_rule is not None
                # One tried before has been in the buddy's bubble. One that
                # repeats may have a later time that is shown below.
                if reminder.attempts == 1 and not self.store.is_superseded(
                    reminder, now
                ):
                    missed.append(_last_missed(reminder, now))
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
                self.store.finish_delivery(reminder.id, DONE, self._clock())
                shown += 1
            if reminder.attempts == 1:
                self._publish_due(reminder, footer)
        self._tell_missed(missed, now)
        if missed_repeat:  # its latest time may be due now
            shown += self.deliver_due()
        return shown

    def _tell_missed(self, missed: list[Reminder], now: float) -> None:
        """Say once which reminders were too old to show.

        A single one looks like any other, so that it can be snoozed.
        """
        if len(missed) == 1:
            self._publish_due(missed[0], due_footer(missed[0], now))
        elif missed:
            self._publish(
                "reminder_due",
                {
                    "text": f"{missed_title(len(missed))}.",
                    "note": missed_names(missed),
                    "missed": len(missed),
                },
            )
        self._untold += missed
        if not self._untold or now < self._tell_at:
            return
        try:
            if len(self._untold) == 1:
                self._notifier(self._untold[0], due_footer(self._untold[0], now))
            else:
                self._missed_notifier(
                    missed_title(len(self._untold)), missed_names(self._untold)
                )
        except Exception:  # noqa: BLE001 - log, retry later, keep going
            self._tell_tries += 1
            if self._tell_tries < MISSED_NOTICE_TRIES:
                self._tell_at = now + retry_delay(self._tell_tries)
                logger.warning("Could not tell of missed reminders", exc_info=True)
                return
            logger.warning("Gave up telling of missed reminders", exc_info=True)
        self._untold, self._tell_tries, self._tell_at = [], 0, 0.0

    def _publish_due(self, reminder: Reminder, footer: str) -> None:
        self._publish(
            "reminder_due",
            {
                "id": reminder.id,
                "origin": self.store.origin(reminder),
                "text": reminder.text,
                "note": footer,
            },
        )

    def publish_snoozed(self, original: Reminder) -> None:
        self._publish(
            "reminder_snoozed",
            {"id": original.id, "origin": self.store.origin(original)},
        )

    def _publish(self, event: str, data: dict[str, Any]) -> None:
        if self._bus is None:
            return
        try:
            from openjarvis.core.events import EventType

            self._bus.publish(EventType(event), data)
        except Exception:  # noqa: BLE001 - the buddy bubble is optional
            logger.debug("Could not publish reminder event", exc_info=True)


def _last_missed(reminder: Reminder, now: float) -> Reminder:
    """As missed, at its latest time if it repeats: those between are not stored."""
    due_at = reminder.due_at
    if reminder.repeat is not None:
        due_at = max(due_at, reminder.repeat.latest_by(now))
    return replace(reminder, status=MISSED, due_at=due_at)


_SERVICE: Optional[ReminderService] = None


def start_service(bus: Any = None, dashboard_url: str = "") -> ReminderService:
    """Start the process-wide reminder service (the server calls this)."""
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = ReminderService(bus=bus, dashboard_url=dashboard_url)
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
    "snoozed",
    "start_service",
    "wake_service",
]
