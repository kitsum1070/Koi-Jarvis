"""Live Google Calendar lookups for the agent.

The ``gcalendar`` connector only feeds the background search index, so the
agent could not answer "what's on tomorrow?" from the real calendar. This
tool asks the Calendar API directly for a date range, across every calendar
the account can see, and returns a short list the model can read back.

The model passes the user's words for the day ("tomorrow", "friday",
"next week"); the date arithmetic happens here, in local time.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import quote

import httpx

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)

_API = "https://www.googleapis.com/calendar/v3"
_MAX_EVENTS = 40
_MAX_CALENDAR_NAME = 30
# Events per API page, and the most pages read per calendar (5000 events),
# so a year-long range on a busy timetable still ends.
_PAGE_SIZE = 250
_MAX_PAGES = 20
_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
_WHEN_HELP = (
    "Use 'today', 'tomorrow', a weekday such as 'friday', 'this week', "
    "'next week', 'this weekend', 'next 7 days', '1 december' or 2026-12-01."
)


class WhenParseError(ValueError):
    """Raised when a day phrase cannot be turned into a date range."""


def _month(word: str) -> int:
    for i, name in enumerate(_MONTHS, start=1):
        if len(word) >= 3 and name.startswith(word):
            return i
    raise WhenParseError(word)


def _day_month(text: str, today: date) -> Optional[date]:
    """'1 december', 'dec 1', '1st of dec' -> the next such date."""
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text).replace(" of ", " ")
    m = re.fullmatch(r"(\d{1,2}) ([a-z]+)(?: (\d{4}))?", text)
    if m:
        day, month, year = int(m.group(1)), _month(m.group(2)), m.group(3)
    else:
        m = re.fullmatch(r"([a-z]+) (\d{1,2})(?: (\d{4}))?", text)
        if not m:
            return None
        day, month, year = int(m.group(2)), _month(m.group(1)), m.group(3)
    try:
        if year:
            return date(int(year), month, day)
        found = date(today.year, month, day)
        if found < today:
            found = date(today.year + 1, month, day)
        return found
    except ValueError as exc:
        raise WhenParseError(text) from exc


def parse_when(when: str, today: Optional[date] = None) -> Tuple[date, date]:
    """Return (first day, last day) inclusive for a spoken day phrase."""
    today = today or date.today()
    text = re.sub(r"[^\w\s-]", " ", (when or "today").lower())
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^(on|for|this coming) ", "", text)
    # "friday afternoon", "this morning": the whole day is listed anyway.
    text = re.sub(r"(^| )(morning|afternoon|evening|night)$", "", text).strip()
    if text in ("", "today", "tonight", "this", "now"):
        return today, today
    if text in ("tomorrow", "tmr", "tmrw"):
        day = today + timedelta(days=1)
        return day, day
    if text == "yesterday":
        day = today - timedelta(days=1)
        return day, day
    if text in ("this week", "week", "rest of the week", "the week"):
        return today, today + timedelta(days=6 - today.weekday())
    if text == "next week":
        start = today + timedelta(days=7 - today.weekday())
        return start, start + timedelta(days=6)
    if text in ("weekend", "this weekend", "the weekend"):
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        if today.weekday() == 6:
            sat = today - timedelta(days=1)
        return max(sat, today), sat + timedelta(days=1)
    if text == "next weekend":
        sat = today + timedelta(days=(5 - today.weekday()) % 7 + 7)
        return sat, sat + timedelta(days=1)
    m = re.fullmatch(r"(?:next|the next|coming) (\d{1,3}) days?", text)
    if m:
        return today, today + timedelta(days=max(1, int(m.group(1))) - 1)
    if text in ("this month", "month"):
        nxt = date(today.year + today.month // 12, today.month % 12 + 1, 1)
        return today, nxt - timedelta(days=1)
    m = re.fullmatch(r"(this |next )?([a-z]+)", text)
    if m and m.group(2) in _WEEKDAYS:
        ahead = (_WEEKDAYS.index(m.group(2)) - today.weekday()) % 7
        if m.group(1) == "next " and ahead == 0:
            ahead = 7
        day = today + timedelta(days=ahead)
        return day, day
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        try:
            day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError as exc:
            raise WhenParseError(when) from exc
        return day, day
    day = _day_month(text, today)
    if day is not None:
        return day, day
    raise WhenParseError(when)


def _rfc3339(day: date, end: bool = False) -> str:
    moment = datetime.combine(day, time.max if end else time.min)
    return moment.astimezone().isoformat()


def _api_calendars(token: str, page_token: str = "") -> Dict[str, Any]:
    params: Dict[str, Any] = {}
    if page_token:
        params["pageToken"] = page_token
    resp = httpx.get(
        f"{_API}/users/me/calendarList",
        headers={"Authorization": f"Bearer {token}"},
        params=params,
        timeout=20.0,
    )
    resp.raise_for_status()
    return resp.json()


def _api_events(
    token: str,
    calendar_id: str,
    time_min: str,
    time_max: str,
    query: str,
    page_token: str = "",
) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": _PAGE_SIZE,
        "timeMin": time_min,
        "timeMax": time_max,
    }
    if query:
        params["q"] = query
    if page_token:
        params["pageToken"] = page_token
    # Ids such as "en.uk#holiday@group.v.calendar.google.com" must be escaped:
    # a raw "#" would end the path and query the wrong calendar.
    resp = httpx.get(
        f"{_API}/calendars/{quote(calendar_id, safe='')}/events",
        headers={"Authorization": f"Bearer {token}"},
        params=params,
        timeout=20.0,
    )
    resp.raise_for_status()
    return resp.json()


def _all_pages(
    api_fn: Callable[..., Dict[str, Any]], path: str, *args: Any
) -> Tuple[List[Dict[str, Any]], bool]:
    """Items from every result page; True if ``_MAX_PAGES`` cut them short."""
    from openjarvis.connectors.google_auth import call_with_refresh

    items: List[Dict[str, Any]] = []
    page_token = ""
    for _ in range(_MAX_PAGES):
        resp = call_with_refresh(api_fn, path, *args, page_token=page_token)
        items.extend(resp.get("items", []))
        page_token = resp.get("nextPageToken") or ""
        if not page_token:
            return items, False
    return items, True


class CalendarRead(NamedTuple):
    """What was read from every shown calendar for some days."""

    rows: List[Any]
    # Calendars that could not be read, and why.
    missing: List[str]
    reasons: List[str]
    # Whether a calendar had more events than were read.
    capped: bool
    # Whether there are calendars and not one of them could be read.
    failed: bool


def connected_path(credentials_path: str = "") -> str:
    """The Google sign-in to read calendars with, or "" when there is none."""
    from openjarvis.connectors.gcalendar import GCalendarConnector
    from openjarvis.connectors.oauth import load_tokens

    path = credentials_path or GCalendarConnector()._credentials_path
    tokens = load_tokens(path) or {}
    return path if tokens.get("access_token") or tokens.get("token") else ""


def read_calendars(
    path: str,
    first: date,
    last: date,
    row: Callable[[Dict[str, Any], str], Any],
    query: str = "",
) -> CalendarRead:
    """``row(event, calendar name)`` for each event from *first* to *last*.

    One unreadable calendar (a removed feed, a server error) does not hide the
    events of the others. An expired sign-in raises ``GoogleAuthError``, and a
    list of calendars that cannot be fetched raises ``httpx.HTTPError``.
    """
    time_min, time_max = _rfc3339(first), _rfc3339(last, end=True)
    rows: List[Any] = []
    missing: List[str] = []
    reasons: List[str] = []
    capped = False
    calendars = [
        cal
        for cal in _all_pages(_api_calendars, path)[0]
        if cal.get("id") and cal.get("selected") is not False
    ]
    for cal in calendars:
        # Long names (a university timetable feed) only cost the small model
        # context; short ones ("Holidays") help.
        name = "" if cal.get("primary") else cal.get("summary", "")
        if len(name) > _MAX_CALENDAR_NAME:
            name = ""
        try:
            events, cut = _all_pages(
                _api_events, path, cal["id"], time_min, time_max, query
            )
            found = [row(e, name) for e in events if e.get("status") != "cancelled"]
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Google Calendar %r could not be read: %s", cal["id"], exc)
            label = "Main" if cal.get("primary") else cal.get("summary")
            missing.append((label or "Unnamed")[:_MAX_CALENDAR_NAME])
            reasons.append(_error_reason(exc))
            continue
        rows.extend(found)
        capped = capped or cut
    failed = bool(calendars) and len(missing) == len(calendars)
    return CalendarRead(rows, missing, reasons, capped, failed)


def _error_reason(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


def _missing_note(names: List[str], reasons: List[str]) -> str:
    one = len(names) == 1
    listed = ", ".join(names)
    why = ", ".join(dict.fromkeys(reasons))
    return (
        f"The {listed} {'calendar' if one else 'calendars'} could not be read "
        f"({why}), so {'its' if one else 'their'} events are unknown; "
        "tell the user."
    )


def _event_start(event: Dict[str, Any]) -> Tuple[datetime, bool]:
    start = event.get("start", {})
    if start.get("dateTime"):
        moment = datetime.fromisoformat(start["dateTime"].replace("Z", "+00:00"))
        return moment.astimezone().replace(tzinfo=None), False
    return datetime.fromisoformat(start.get("date", "1970-01-01")), True


def event_span(event: Dict[str, Any]) -> Tuple[datetime, datetime, bool]:
    """(start, end, all day) in local time. An all-day end is the next midnight."""
    start, all_day = _event_start(event)
    raw = event.get("end", {}).get("date" if all_day else "dateTime")
    if not raw:
        return start, start + timedelta(days=1) if all_day else start, all_day
    end = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return start, end if all_day else end.astimezone().replace(tzinfo=None), all_day


def _day_label(day: date, today: date) -> str:
    label = f"{day:%a} {day.day} {day:%b}"
    if day.year != today.year:
        label += f" {day.year}"
    if day == today:
        label += " (today)"
    elif day == today + timedelta(days=1):
        label += " (tomorrow)"
    return label


def format_event(event: Dict[str, Any], calendar: str, today: date) -> str:
    """One line per event: day, time, title, place and calendar."""
    start, all_day = _event_start(event)
    line = _day_label(start.date(), today)
    if all_day:
        end_raw = event.get("end", {}).get("date", "")
        # Google's all-day end date is exclusive.
        last = date.fromisoformat(end_raw) - timedelta(days=1) if end_raw else None
        if last and last > start.date():
            line += f" to {_day_label(last, today)}"
        line += ", all day"
    else:
        end_raw = event.get("end", {}).get("dateTime", "")
        line += f", {start:%H:%M}"
        if end_raw:
            end = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
            line += f" to {end.astimezone():%H:%M}"
    line += f": {event.get('summary') or '(no title)'}"
    if event.get("location"):
        line += f" at {event['location']}"
    for person in event.get("attendees", []):
        if person.get("self") and person.get("responseStatus") == "declined":
            line += " (you declined)"
    if calendar:
        line += f" [{calendar}]"
    return line


@ToolRegistry.register("google_calendar_events")
class GoogleCalendarEventsTool(BaseTool):
    """List events from the user's Google Calendar for a day or range."""

    tool_id = "google_calendar_events"
    is_local = False

    def __init__(self, credentials_path: str = "", **_: Any) -> None:
        self._credentials_path = credentials_path

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Read the user's Google Calendar: lectures, exams, meetings, "
                "birthdays and other events. Use it for any question about "
                "their schedule, such as 'what's on tomorrow', 'am I free on "
                "friday', 'what do I have this week' or 'when is my exam'. "
                "Never guess the schedule; call this tool. Reminders the user "
                "asked Jarvis for are separate (reminder_list)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "when": {
                        "type": "string",
                        "description": (
                            "The day or range in the user's words: 'today', "
                            "'tomorrow', 'friday', 'this week', 'next week', "
                            "'this weekend', 'next 30 days', '1 december' or "
                            "2026-12-01. Leave empty with a query to search "
                            "the coming year."
                        ),
                    },
                    "query": {
                        "type": "string",
                        "description": (
                            "Optional words to find in event titles, such as "
                            "'exam' or 'dentist'."
                        ),
                    },
                },
                "required": [],
            },
            category="productivity",
            required_capabilities=["network:fetch"],
        )

    def _result(self, text: str, ok: bool = True, **meta: Any) -> ToolResult:
        return ToolResult(
            tool_name=self.tool_id, content=text, success=ok, metadata=meta
        )

    def execute(self, **params: Any) -> ToolResult:
        from openjarvis.connectors.google_auth import GoogleAuthError

        when = str(params.get("when") or "").strip()
        query = str(params.get("query") or "").strip()
        today = date.today()
        try:
            if when:
                first, last = parse_when(when, today)
            elif query:
                first, last = today, today + timedelta(days=365)
            else:
                first, last = today, today
        except WhenParseError:
            return self._result(
                f"Could not read the day '{when}'. {_WHEN_HELP}", ok=False
            )

        path = connected_path(self._credentials_path)
        if not path:
            return self._result(
                "Google Calendar is not connected. The user can connect it in "
                "the Jarvis web app under Data Sources, Google Calendar.",
                ok=False,
            )

        def row(event: Dict[str, Any], name: str) -> Tuple[datetime, str]:
            return _event_start(event)[0], format_event(event, name, today)

        try:
            read = read_calendars(path, first, last, row, query)
        except (GoogleAuthError, httpx.HTTPError) as exc:
            return self._result(
                f"Google Calendar could not be read ({exc}). The user may need "
                "to reconnect Google Calendar in the Jarvis web app.",
                ok=False,
            )
        found, missing, reasons, capped, failed = read
        if failed:
            return self._result(
                "Google Calendar could not be read "
                f"({', '.join(dict.fromkeys(reasons))}). The user may need "
                "to reconnect Google Calendar in the Jarvis web app.",
                ok=False,
                missing=missing,
            )

        span = _day_label(first, today)
        if last != first:
            span += f" to {_day_label(last, today)}"
        if query:
            span += f", matching '{query}'"
        # The small model passes on an unreadable calendar only when it is
        # the opening sentence of an empty answer or a line of the event
        # list; a closing remark was dropped and an incomplete day was given
        # as the full one.
        if not found:
            if missing:
                return self._result(
                    f"{_missing_note(missing, reasons)}\n"
                    f"No events for {span} in the other calendars.",
                    count=0,
                    missing=missing,
                )
            return self._result(f"No Google Calendar events for {span}.", count=0)
        found.sort(key=lambda item: item[0])
        lines = [line for _, line in found[:_MAX_EVENTS]]
        more = len(found) - len(lines)
        lines += [
            f"{label} calendar: could not be read ({why}), so its events are unknown"
            for label, why in zip(missing, reasons)
        ]
        text = f"Google Calendar, {span}:\n" + "\n".join(f"- {x}" for x in lines)
        if more > 0:
            least = "at least " if capped else ""
            text += f"\n({least}{more} more not shown; ask for a shorter range.)"
        return self._result(text, count=len(found), missing=missing)


__all__ = [
    "CalendarRead",
    "GoogleCalendarEventsTool",
    "WhenParseError",
    "connected_path",
    "event_span",
    "format_event",
    "parse_when",
    "read_calendars",
]
