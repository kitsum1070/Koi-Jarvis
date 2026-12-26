"""The morning summary: today's events, what is due and the weather.

It is the short form of the morning digest. Every line is taken from its source
as it is, without a model, so nothing in it can be made up, and a source that
is not connected or does not answer is never presented as an empty day.

It is off until switched on in the dashboard's settings, which write
``[digest] summary`` to config.toml. While it is off nothing is looked up. The
dashboard shows it, and once a day so does the desktop buddy, unless
``[digest] summary_in_koi`` is off.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from typing import Any

import httpx

from openjarvis.core.user_config import config_section

logger = logging.getLogger(__name__)

# How long the events read from Google are used again, and how long to wait
# before asking again after it did not answer.
KEEP_EVENTS = 600.0
KEEP_FAILURE = 60.0

# When Koi may show it: the first time she is there between these hours.
FIRST_HOUR = 6
LAST_HOUR = 15
CHECK_EVERY = 60.0
# Checks to wait for a source that does not answer. Just after Windows starts,
# the network may not be up yet.
TRIES = 5

# What fits in Koi's bubble. The dashboard shows everything.
_MAX_EVENTS = 5
_MAX_DUE = 3
_MAX_PLACE = 40


def is_on() -> bool:
    return config_section("digest").get("summary") is True


def in_koi() -> bool:
    return config_section("digest").get("summary_in_koi", True) is not False


def home_place() -> str:
    """The town the weather is for, shared with the weather tool."""
    place = config_section("tools", "weather").get("default_location")
    return place.strip() if isinstance(place, str) else ""


# -- the three parts ----------------------------------------------------------

_events_lock = threading.Lock()
_events_kept: tuple[tuple[str, date], float, dict[str, Any]] | None = None
# The forecast itself is kept by the weather tool, a failure is not.
_weather_lock = threading.Lock()
_weather_failed: tuple[str, float] | None = None


def ask_again() -> None:
    """Ask the calendar and the weather service again next time."""
    global _events_kept, _weather_failed
    with _events_lock:
        _events_kept = None
    with _weather_lock:
        _weather_failed = None


def _event_row(day: date) -> Callable[[dict[str, Any], str], dict[str, Any] | None]:
    from openjarvis.tools.google_calendar import event_span

    midnight = datetime.combine(day, clock_time.min)
    next_midnight = midnight + timedelta(days=1)

    def row(event: dict[str, Any], _calendar: str) -> dict[str, Any] | None:
        for person in event.get("attendees", []):
            if person.get("self") and person.get("responseStatus") == "declined":
                return None
        start, end, all_day = event_span(event)
        # An all-day event is asked for in the calendar's own time zone, which
        # can bring back one from the day before or after.
        if start >= next_midnight or (end <= midnight and start < midnight):
            return None
        return {
            "id": event.get("iCalUID") or event.get("id"),
            "title": event.get("summary") or "(no title)",
            "place": event.get("location") or "",
            "start": start,
            "end": end,
            # Several days long counts too, on the days it fills.
            "all_day": all_day or (start <= midnight and end >= next_midnight),
        }

    return row


def _read_events(path: str, day: date) -> dict[str, Any]:
    from openjarvis.connectors.google_auth import GoogleAuthError
    from openjarvis.tools.google_calendar import read_calendars

    try:
        read = read_calendars(path, day, day, _event_row(day))
    except (GoogleAuthError, httpx.HTTPError, ValueError) as exc:
        logger.warning("The morning summary could not read the calendar: %s", exc)
        return {"state": "failed", "items": [], "missing": []}
    if read.failed:
        return {"state": "failed", "items": [], "missing": []}
    # The same event can be in two calendars.
    items = {(e["id"], e["start"]): e for e in read.rows if e is not None}
    return {
        "state": "ok",
        "items": sorted(
            items.values(), key=lambda e: (not e["all_day"], e["start"], e["title"])
        ),
        "missing": read.missing,
    }


def events_today(now: datetime) -> dict[str, Any]:
    """Today's events that are not over yet, all-day ones first.

    ``state`` is "ok", "off" when Google Calendar is not connected, or
    "failed". ``missing`` names calendars that could not be read, and
    ``earlier`` counts the events that are over.
    """
    from openjarvis.tools.google_calendar import connected_path

    global _events_kept
    path = connected_path()
    if not path:
        return {"state": "off", "items": [], "missing": [], "earlier": 0}
    key = (path, now.date())
    # Held while reading, so that two pages opened together ask Google once.
    with _events_lock:
        if (
            _events_kept is None
            or _events_kept[0] != key
            or time.monotonic() >= _events_kept[1]
        ):
            read = _read_events(path, now.date())
            whole = read["state"] == "ok" and not read["missing"]
            keep = KEEP_EVENTS if whole else KEEP_FAILURE
            _events_kept = (key, time.monotonic() + keep, read)
        read = _events_kept[2]
    items = [e for e in read["items"] if e["end"] > now or e["start"] >= now]
    return {**read, "items": items, "earlier": len(read["items"]) - len(items)}


def due_today(now: datetime) -> dict[str, Any]:
    """Open list entries due today or overdue, the oldest date first."""
    from openjarvis.quick_lists.entries import State, soonest_first
    from openjarvis.quick_lists.service import QuickListSettings
    from openjarvis.quick_lists.store import Repository
    from openjarvis.server.daily_routes import read_connection

    try:
        path = QuickListSettings.from_config().db_path
        if not path.exists():
            return {"state": "ok", "items": []}
        with closing(read_connection(path)) as conn:
            entries = soonest_first(Repository(conn).list_entries(state=State.ACTIVE))
    except (sqlite3.Error, ValueError, OSError):
        logger.warning("The morning summary could not read the lists", exc_info=True)
        return {"state": "failed", "items": []}
    return {
        "state": "ok",
        "items": [
            {"id": e.id, "title": e.title, "list": e.list_name, "due_on": e.due_on}
            for e in entries
            if e.due_on is not None and e.due_on <= now.date()
        ],
    }


def weather_today() -> dict[str, Any]:
    """The rest of today's weather at home.

    ``state`` is "ok", "no_place", "unknown_place" or "failed".
    """
    home = home_place()
    if not home:
        return {"state": "no_place", "place": "", "text": ""}
    with _weather_lock:
        return _weather_at(home)


def _weather_at(home: str) -> dict[str, Any]:
    from openjarvis.tools import open_meteo_weather as weather

    global _weather_failed
    failed = {"state": "failed", "place": home, "text": ""}
    if _weather_failed and _weather_failed[0] == home:
        if time.monotonic() < _weather_failed[1]:
            return failed
    try:
        place = weather.find_place(home)
        if place is None:
            return {"state": "unknown_place", "place": home, "text": ""}
        text = weather.outlook_today(
            weather.fetch_forecast(float(place["latitude"]), float(place["longitude"]))
        )
    except weather.WeatherServiceError as exc:
        logger.warning("The morning summary could not read the weather: %s", exc)
        text = ""
    if not text:
        _weather_failed = (home, time.monotonic() + KEEP_FAILURE)
        return failed
    return {"state": "ok", "place": str(place.get("name") or home), "text": text}


def gather(now: datetime | None = None) -> dict[str, Any]:
    """Everything for the summary. The two that use the network run together."""
    now = now or datetime.now()
    with ThreadPoolExecutor(max_workers=2) as pool:
        events = pool.submit(events_today, now)
        weather = pool.submit(weather_today)
        due = due_today(now)
        return {
            "day": now.date(),
            "events": events.result(),
            "due": due,
            "weather": weather.result(),
        }


# -- in Koi's words -----------------------------------------------------------


def _day(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b}"


def _event_line(event: dict[str, Any], day: date) -> str:
    line = event["title"]
    if not event["all_day"]:
        until = event["start"].date() < day
        moment = event["end"] if until else event["start"]
        line = f"{'Until ' if until else ''}{moment:%H:%M} {line}"
    place = event["place"]
    if place and len(place) <= _MAX_PLACE and "://" not in place:
        line += f", {place}"
    return line


def _some(items: list[str], most: int) -> str:
    more = len(items) - most
    return ", ".join(items[:most]) + (f" and {more} more" if more > 0 else "")


def has_failed(facts: dict[str, Any]) -> bool:
    """Whether a source did not answer and may do so in a minute."""
    parts = (facts["events"], facts["due"], facts["weather"])
    return any(p["state"] == "failed" or p.get("missing") for p in parts)


def as_text(facts: dict[str, Any]) -> str:
    """The summary in a few short lines, or "" when there is nothing to say."""
    day, events, due = facts["day"], facts["events"], facts["due"]
    lines = [_event_line(e, day) for e in events["items"][:_MAX_EVENTS]]
    more = len(events["items"]) - _MAX_EVENTS
    if more > 0:
        lines.append(f"and {more} more in your calendar")
    if events["state"] == "failed":
        lines.append("Google Calendar could not be read.")
    elif events["missing"]:
        lines.append(f"Could not be read: {', '.join(events['missing'])} calendar.")

    today = [i["title"] for i in due["items"] if i["due_on"] == day]
    overdue = [i["title"] for i in due["items"] if i["due_on"] < day]
    if today:
        lines.append(f"Due today: {_some(today, _MAX_DUE)}")
    if overdue:
        lines.append(f"Overdue: {_some(overdue, _MAX_DUE)}")
    if due["state"] == "failed":
        lines.append("Your lists could not be read.")

    if facts["weather"]["state"] == "ok":
        if not lines and events["state"] == "ok" and not events["earlier"]:
            lines.append("Nothing in your calendar and nothing due.")
        lines.append(facts["weather"]["text"])
    elif facts["weather"]["state"] == "failed" and lines:
        lines.append("The weather could not be fetched.")
    return "\n".join([f"Today, {_day(day)}", *lines]) if lines else ""


# -- once a day in Koi --------------------------------------------------------


def _shown_file() -> Path:
    from openjarvis.core.paths import get_data_dir

    return get_data_dir() / "morning-summary.json"


def last_shown() -> str:
    """The day it was last shown in Koi, such as "2026-12-22"."""
    from openjarvis.backup.restore import read_json

    return str((read_json(_shown_file()) or {}).get("shown_on") or "")


class MorningSummary:
    """Sends the summary to the desktop buddy once a day."""

    def __init__(
        self,
        bus: Any,
        *,
        can_be_shown: Callable[[], bool],
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._bus = bus
        self._can_be_shown = can_be_shown
        self._clock = clock
        self._tries = 0
        # Kept here too, in case the file cannot be written.
        self._shown = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._loop, name="jarvis-morning-summary", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(CHECK_EVERY):
            try:
                self.check()
            except Exception:  # noqa: BLE001 - try again tomorrow, or next minute
                logger.exception("The morning summary failed")

    def check(self) -> bool:
        """Show it if it is time. Returns whether it was shown."""
        now = self._clock()
        today = now.date().isoformat()
        if (
            not FIRST_HOUR <= now.hour < LAST_HOUR
            or not is_on()
            or not in_koi()
            or not self._can_be_shown()
            or today in (self._shown, last_shown())
        ):
            self._tries = 0
            return False
        facts = gather(now)
        self._tries += 1
        if has_failed(facts) and self._tries < TRIES:
            return False
        self._tries = 0
        text = as_text(facts)
        # It took a moment: she may have gone, or it may have been switched off.
        if text and not (self._can_be_shown() and is_on() and in_koi()):
            return False
        self._remember(today)
        if text:
            from openjarvis.core.events import EventType

            self._bus.publish(
                EventType.MORNING_SUMMARY, {"text": text, "note": "Morning summary"}
            )
        return bool(text)

    def _remember(self, today: str) -> None:
        from openjarvis.security.file_utils import secure_write_json

        self._shown = today
        try:
            secure_write_json(_shown_file(), {"shown_on": today})
        except OSError:
            logger.warning("Could not note that the morning summary was shown")


__all__ = [
    "MorningSummary",
    "as_text",
    "ask_again",
    "gather",
    "has_failed",
    "home_place",
    "in_koi",
    "is_on",
]
