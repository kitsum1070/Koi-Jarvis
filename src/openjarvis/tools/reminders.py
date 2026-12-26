"""Reminder tools: set, list and cancel timed reminders.

The model passes the user's own words for the time; the date arithmetic is
done in :mod:`openjarvis.reminders.timeparse`. Reminders are delivered as a
Windows notification (and a buddy speech bubble) by the server's
ReminderService, so they only appear while the Jarvis server is running;
any that came due while it was closed appear when it next starts.
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.reminders.repeats import (
    RepeatError,
    find_limit,
    parse_repeat,
    same_days,
)
from openjarvis.reminders.store import (
    DONE,
    MISSED,
    MISSED_AFTER_HOURS,
    Reminder,
    ReminderStore,
    get_store,
)
from openjarvis.reminders.timeparse import (
    WEEKDAYS,
    DateError,
    TimeParseError,
    TimePassedError,
    VagueTimeError,
    describe_due,
    find_last_day,
    find_loose_end,
    find_repeat,
    parse_snooze,
    parse_when,
    time_parts,
)
from openjarvis.tools._stubs import BaseTool, ToolSpec

_TIME_HELP = (
    "Give a time like 16:30, 4.30pm, 'in 20 minutes', 'tomorrow at 9', "
    "'friday at 3pm', '24 December at 6pm' or 'every weekday at 8am'."
)


class _ReminderTool(BaseTool):
    is_local = True

    def __init__(self, store: Optional[ReminderStore] = None, **_: Any) -> None:
        self._store = store

    @property
    def store(self) -> ReminderStore:
        return self._store or get_store()

    def _result(self, text: str, ok: bool = True, **meta: Any) -> ToolResult:
        return ToolResult(
            tool_name=self.tool_id, content=text, success=ok, metadata=meta
        )


def _delivery_note(repeats: bool = False) -> str:
    from openjarvis.reminders.service import service_running

    when = "each time" if repeats else "at that time"
    if service_running():
        return f"A Windows notification will pop up {when}."
    return (
        f"A Windows notification will pop up {when} while the Jarvis "
        "server is running (it is not running in this window)."
    )


def format_reminder(reminder: Reminder, now: Optional[datetime] = None) -> str:
    due = describe_due(datetime.fromtimestamp(reminder.due_at), now)
    if reminder.repeat and reminder.status not in (DONE, MISSED):
        due = f"{reminder.repeat.describe()} (next {due})"
    return f"#{reminder.number} {due}: {reminder.text}"


def _find(reminders: list[Reminder], target: str) -> list[Reminder]:
    """The ones with this number, or whose text holds these words."""
    if target.isdigit():
        number = int(target)
        return [r for r in reminders if number in (r.id, r.number)]
    words = [w for w in re.findall(r"[a-z0-9]+", target.lower()) if w not in _STOP]
    return [r for r in reminders if words and all(w in r.text.lower() for w in words)]


_DAY_RE = re.compile(
    rf"\b(today|tonight|tomorrow|{'|'.join(WEEKDAYS)})(?:['\u2019]?s)?\b"
)


def _split_day(target: str, today: date) -> tuple[str, str, Optional[date]]:
    """("pills", "tomorrow", its date) for "tomorrow's pills"."""
    match = _DAY_RE.search(target.lower())
    if not match:
        return target, "", None
    name = match.group(1)
    if name in WEEKDAYS:
        ahead = (WEEKDAYS.index(name) - today.weekday()) % 7
    else:
        ahead = 1 if name == "tomorrow" else 0
    rest = f"{target[: match.start()]} {target[match.end() :]}"
    return rest, name, today + timedelta(days=ahead)


def _due_date(reminder: Reminder) -> date:
    return datetime.fromtimestamp(reminder.due_at).date()


@ToolRegistry.register("reminder_set")
class ReminderSetTool(_ReminderTool):
    tool_id = "reminder_set"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Set a reminder that pops up as a notification on the PC at a "
                "given time. Use it whenever the user says 'remind me', 'set a "
                "reminder' or 'tell me at/in ...'. It can repeat every day, "
                "every weekday or on chosen days of the week. It also snoozes a "
                "reminder that has gone off ('not now', 'give me it again in 10 "
                "minutes'), without listing the reminders first. For a to-do "
                "item with no time, or with only a deadline, use quick_list_add "
                "instead."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": (
                            "What to remind the user about, copied from their "
                            "message in the language they wrote it in, without the "
                            "day, time or repeat. Do not translate it. To snooze: "
                            "words from that reminder, or 'last' for the latest one."
                        ),
                    },
                    "when": {
                        "type": "string",
                        "description": (
                            "The day and time in the user's own words, copied "
                            "exactly: '16:30', '1630', '4.30pm', 'in 20 minutes', "
                            "'tomorrow at 9', 'friday at 3pm', '24 December at "
                            "6pm', '5 minutes before 3pm', 'between 3 and 4pm', "
                            "'every day at 9am', "
                            "'every monday and thursday at 6pm'. Do not convert "
                            "it."
                        ),
                    },
                    "snooze": {
                        "type": "boolean",
                        "description": (
                            "True only to show a reminder that has already gone "
                            "off again later ('snooze it for 10 minutes')."
                        ),
                    },
                },
                "required": ["text", "when"],
                "additionalProperties": False,
            },
            category="productivity",
            required_capabilities=["memory:write"],
        )

    def execute(self, **params: Any) -> ToolResult:
        text = str(params.get("text") or "").strip()
        when_text = str(params.get("when") or "").strip()
        if str(params.get("snooze")).lower() == "true":  # some models send text
            return self._snooze(text, when_text)
        if not text:
            return self._result("Say what the reminder is for.", ok=False)
        if not when_text:
            return self._result(f"Say when to remind you. {_TIME_HELP}", ok=False)
        loose = find_loose_end(text)
        if loose:
            return self._result(
                f"The text ends with '{loose}', which belongs to the time, so nothing "
                "was set. If the user said how long before or after, put it all in the "
                "time, such as '5 minutes before 3pm'. If they gave no exact time, ask "
                "at what time to remind them.",
                ok=False,
            )
        if find_repeat(when_text, any_word=True):
            return self._set_repeat(text, when_text)
        in_text = find_repeat(text)
        if in_text:
            return self._result(_repeat_in_text(in_text, when_text), ok=False)
        now = datetime.now()
        try:
            due = parse_when(when_text, now)
        except TimePassedError:
            return self._result(
                f"{when_text} has already passed. {_TIME_HELP}", ok=False
            )
        except DateError as exc:
            return self._result(
                f"{exc} Nothing was set. Ask the user which date they mean.", ok=False
            )
        except VagueTimeError:
            return self._result(
                f"Nothing was set: '{when_text}' fits more than one time. Ask the "
                "user for one time on the clock, such as 3.30pm.",
                ok=False,
            )
        except TimeParseError:
            return self._result(
                f"Could not understand the time '{when_text}'. {_TIME_HELP}", ok=False
            )
        if due.timestamp() <= time.time():
            return self._result(f"{when_text} is in the past. {_TIME_HELP}", ok=False)
        day = find_last_day(text)
        if day and not time_parts(when_text)[0]:
            return self._result(
                f"The text ends with a day, '{day}', but the time '{when_text}' has "
                f"none, so nothing was set. If that is the day to remind the user, "
                f"put both in the time and leave the day out of the text. If not, "
                f"ask the user which day to remind them.",
                ok=False,
            )
        at_deadline = ""
        if when_text.lower().startswith("by ") and time_parts(when_text)[1]:
            at_deadline = (
                " That is the deadline itself. For time to do it, ask for an earlier "
                "reminder."
            )
        # The model sometimes sets the same reminder again when asked about it.
        for existing in self.store.pending():
            if (
                abs(existing.due_at - due.timestamp()) < 60
                and existing.text.lower() == " ".join(text.split()).lower()
            ):
                return self._result(
                    f"Reminder #{existing.number} is already set for "
                    f"{describe_due(due, now)}: {existing.text}. {_delivery_note()}",
                    id=existing.id,
                    due_at=existing.due_at,
                )
        try:
            reminder = self.store.add(text, due.timestamp(), source="jarvis")
        except ValueError as exc:
            return self._result(str(exc), ok=False)
        from openjarvis.reminders.service import wake_service

        wake_service()
        return self._result(
            f"Reminder #{reminder.id} set for {describe_due(due, now)} "
            f"({due.strftime('%a %d %b')}): {reminder.text}. {_delivery_note()}"
            f"{at_deadline}",
            id=reminder.id,
            due_at=reminder.due_at,
        )

    def _set_repeat(self, text: str, when_text: str) -> ToolResult:
        try:
            repeat = parse_repeat(when_text)
        except RepeatError as exc:
            return self._result(str(exc), ok=False)
        # The model may leave the repeat in the text as well: "stretch every day".
        in_text = find_repeat(text)
        if in_text and not same_days(repeat, in_text):
            return self._result(
                f"The text says '{in_text}', but the time says {repeat.describe()}, so "
                "nothing was set. Ask the user which they mean.",
                ok=False,
            )
        if in_text and text.lower().endswith(in_text):
            text = text[: -len(in_text)].strip(" ,") or text
        limit = find_limit(text)
        if limit:
            return self._result(
                "Nothing was set. A repeating reminder goes on until it is stopped, "
                f"so '{limit}' cannot be set. Tell the user, and ask if they want it "
                f"{repeat.describe()} without that.",
                ok=False,
            )
        now = datetime.now()
        reminder = next(
            (
                r
                for r in self.store.pending()
                if r.repeat == repeat
                and r.text.lower() == " ".join(text.split()).lower()
            ),
            None,
        )
        done = "is already set for" if reminder else "set for"
        if reminder is None:
            try:
                reminder = self.store.add(
                    text,
                    repeat.next_after(now.timestamp()),
                    source="jarvis",
                    repeat=repeat,
                )
            except ValueError as exc:
                return self._result(str(exc), ok=False)
            from openjarvis.reminders.service import wake_service

            wake_service()
        due = datetime.fromtimestamp(reminder.due_at)
        return self._result(
            f"Reminder #{reminder.number} {done} {repeat.describe()}: "
            f"{reminder.text}. Next: {describe_due(due, now)} "
            f"({due.strftime('%a %d %b')}). {_delivery_note(repeats=True)}",
            id=reminder.id,
            due_at=reminder.due_at,
        )

    def _snooze(self, target: str, when_text: str) -> ToolResult:
        now = datetime.now()
        try:
            due = parse_snooze(when_text or "10 minutes", now)
        except TimeParseError:
            return self._result(
                f"Could not snooze until '{when_text}'. Say how long, such as "
                "'10 minutes', or a time, such as '5pm' or 'tomorrow at 9'.",
                ok=False,
            )
        since = now.timestamp() - MISSED_AFTER_HOURS * 3600
        ended = [r for r in self.store.recent(since) if r.status in (DONE, MISSED)]
        ended.sort(key=lambda r: (r.fired_at or r.due_at, r.id), reverse=True)
        target = target.lower().lstrip("#").strip()
        named = set(re.findall(r"[a-z0-9]+", target)) - _STOP - _LATEST
        if not named:
            matches = ended
        else:
            matches = _find(ended, target)
        if not matches:
            gone_off = "; ".join(format_reminder(r, now) for r in ended[:5])
            return self._result(
                f"No reminder about '{target}' has gone off in the last "
                f"{MISSED_AFTER_HOURS} hours. These have: {gone_off}."
                if gone_off
                else f"No reminder has gone off in the last {MISSED_AFTER_HOURS} "
                "hours, so there is nothing to snooze.",
                ok=False,
            )
        try:
            later = self.store.create_later(matches[0].id, due.timestamp())
        except ValueError as exc:
            return self._result(str(exc), ok=False)
        from openjarvis.reminders.service import snoozed

        snoozed(self.store, matches[0])
        due = datetime.fromtimestamp(later.due_at)
        return self._result(
            f"Snoozed until {describe_due(due, now)}: {later.text}. {_delivery_note()}",
            id=later.id,
            due_at=later.due_at,
        )


def _repeat_in_text(repeat: str, when_text: str) -> str:
    """What to say when the task holds a repeat and the time has none."""
    try:
        parse_repeat(f"{repeat} {when_text}")
    except RepeatError as exc:
        return str(exc)
    return (
        f"The text says '{repeat}', but the time '{when_text}' does not, so nothing "
        f"was set. If the reminder should repeat, use '{repeat} {when_text}' as the "
        "time and leave it out of the text. If not, ask the user what they mean."
    )


@ToolRegistry.register("reminder_list")
class ReminderListTool(_ReminderTool):
    tool_id = "reminder_list"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "List the reminders that are still to come, with their "
                "numbers and times, when the user asks what they are."
            ),
            parameters={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            category="productivity",
            required_capabilities=["memory:read"],
        )

    def execute(self, **params: Any) -> ToolResult:
        now = datetime.now()
        pending = self.store.pending()
        start_of_day = now.replace(
            hour=0, minute=0, second=0, microsecond=0
        ).timestamp()
        earlier = [
            r for r in self.store.recent(start_of_day) if r.status in ("done", "missed")
        ]
        lines = []
        if pending:
            lines.append("Coming up:")
            lines += [f"- {format_reminder(r, now)}" for r in pending]
        else:
            lines.append("No reminders are set.")
        if earlier:
            lines.append("Already shown today:")
            lines += [
                f"- {format_reminder(r, now)}"
                + (" (missed)" if r.status == "missed" else "")
                for r in earlier
            ]
        return self._result("\n".join(lines), count=len(pending))


@ToolRegistry.register("reminder_cancel")
class ReminderCancelTool(_ReminderTool):
    tool_id = "reminder_cancel"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Cancel a reminder that has not popped up yet, by its number "
                "or by words from it ('the dinner reminder'), or stop one that "
                "repeats. To hear a reminder later instead, use reminder_set."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "reminder": {
                        "type": "string",
                        "description": (
                            "The reminder number (e.g. '3') or words from its "
                            "text, with the day if the user names one "
                            "('tomorrow's pills')."
                        ),
                    },
                    "repeats": {
                        "type": "string",
                        "enum": ["next", "all"],
                        "description": (
                            "'all' if the user no longer wants the reminder, as in "
                            "'stop reminding me to ...' or 'I don't need it any "
                            "more'. 'next' to skip only its next time. Leave it "
                            "out for a plain 'cancel the ... reminder'."
                        ),
                    },
                },
                "required": ["reminder"],
                "additionalProperties": False,
            },
            category="productivity",
            required_capabilities=["memory:write"],
        )

    def known_as(self, **params: Any) -> str:
        """The text of the one reminder that a call would cancel, or ""."""
        target = str(params.get("reminder") or "").strip().lstrip("#")
        matches = _find(self.store.pending(), target) if target else []
        return matches[0].text if len(matches) == 1 else ""

    def execute(self, **params: Any) -> ToolResult:
        target = str(params.get("reminder") or "").strip().lstrip("#")
        if not target:
            return self._result("Say which reminder to cancel.", ok=False)
        pending = self.store.pending()
        if not pending:
            return self._result("There are no reminders to cancel.", ok=False)
        which = params.get("repeats")
        day = None
        matches = _find(pending, target)
        if not matches:
            words, name, day = _split_day(target, datetime.now().date())
            matches = [
                r
                for r in _find(pending, words)
                if r.repeat_rule or day is None or _due_date(r) == day
            ]
            if name and name not in WEEKDAYS:
                which = "next"
        if which in ("next", "all") and any(r.repeat_rule for r in matches):
            # "Stop it" and "skip it" are about the repeat, not a snoozed one.
            matches = [r for r in matches if r.repeat_rule]
        if not matches:
            listing = "; ".join(format_reminder(r) for r in pending)
            return self._result(
                f"No reminder matches '{target}'. Set reminders: {listing}", ok=False
            )
        if len(matches) > 1:
            listing = "; ".join(format_reminder(r) for r in matches)
            return self._result(
                f"More than one reminder matches: {listing}. Say the number.", ok=False
            )
        reminder = matches[0]
        if reminder.repeat_rule:
            return self._cancel_repeat(reminder, which, day)
        if not self.store.cancel(reminder.id):
            return self._result(
                f"Reminder #{reminder.number} has already gone off.", ok=False
            )
        return self._result(
            f"Cancelled reminder {format_reminder(reminder)}.", id=reminder.id
        )

    def _cancel_repeat(
        self, reminder: Reminder, which: Any, day: Optional[date] = None
    ) -> ToolResult:
        now = datetime.now()
        name = f"#{reminder.number} ({reminder.text})"
        due = describe_due(datetime.fromtimestamp(reminder.due_at), now)
        rule = reminder.repeat.describe() if reminder.repeat else "more than once"
        if which == "all":
            if not self.store.stop_series(reminder.id):
                return self._result(f"Reminder {name} had already stopped.", ok=False)
            return self._result(
                f"Stopped reminder {name}. It no longer repeats {rule}.",
                id=reminder.id,
            )
        if which != "next":
            return self._result(
                f"Nothing was cancelled yet: reminder {name} is still set and repeats "
                f"{rule}. Ask the user: just the next one ({due}), or all of them?",
                ok=False,
            )
        if day is not None and _due_date(reminder) != day:
            return self._result(
                f"Nothing was skipped: reminder {name} is still set. Only its next "
                f"time can be skipped, and that is {due}. Tell the user so, and that "
                f"a later one can be skipped once it is the next.",
                ok=False,
            )
        if not self.store.cancel(reminder.id):
            return self._result(f"Reminder {name} has just gone off.", ok=False)
        following = next(
            (r for r in self.store.pending() if r.number == reminder.number), None
        )
        after = (
            f" It goes on {describe_due(datetime.fromtimestamp(following.due_at), now)}"
            f", {rule}."
            if following
            else ""
        )
        return self._result(
            f"Skipped reminder {name} for {due}.{after}", id=reminder.id
        )


_LATEST = {"last", "latest", "it", "that", "this"}
_STOP = {"the", "a", "an", "my", "reminder", "reminders", "to", "for", "about", "one"}


__all__ = [
    "ReminderCancelTool",
    "ReminderListTool",
    "ReminderSetTool",
    "format_reminder",
]
