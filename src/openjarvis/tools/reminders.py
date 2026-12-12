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
from datetime import datetime
from typing import Any, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.reminders.store import Reminder, ReminderStore, get_store
from openjarvis.reminders.timeparse import TimeParseError, describe_due, parse_when
from openjarvis.tools._stubs import BaseTool, ToolSpec

_TIME_HELP = (
    "Give a time like 16:30, 4.30pm, 'in 20 minutes', 'tomorrow at 9' or "
    "'friday at 3pm'."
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


def _delivery_note() -> str:
    from openjarvis.reminders.service import service_running

    if service_running():
        return "A Windows notification will pop up at that time."
    return (
        "A Windows notification will pop up at that time while the Jarvis "
        "server is running (it is not running in this window)."
    )


def format_reminder(reminder: Reminder, now: Optional[datetime] = None) -> str:
    due = datetime.fromtimestamp(reminder.due_at)
    return f"#{reminder.id} {describe_due(due, now)}: {reminder.text}"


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
                "reminder' or 'tell me at/in ...'. For a to-do item with no "
                "time, use quick_list_add instead."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": (
                            "What to remind the user about, e.g. 'cook dinner'."
                        ),
                    },
                    "when": {
                        "type": "string",
                        "description": (
                            "The time in the user's own words, copied exactly: "
                            "'16:30', '1630', '4.30pm', 'in 20 minutes', "
                            "'tomorrow at 9', 'friday at 3pm'. Do not convert it."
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
        if not text:
            return self._result("Say what the reminder is for.", ok=False)
        if not when_text:
            return self._result(f"Say when to remind you. {_TIME_HELP}", ok=False)
        now = datetime.now()
        try:
            due = parse_when(when_text, now)
        except TimeParseError as exc:
            message = str(exc)
            if "already passed" in message:
                return self._result(
                    f"{when_text} has already passed today. {_TIME_HELP}", ok=False
                )
            return self._result(
                f"Could not understand the time '{when_text}'. {_TIME_HELP}", ok=False
            )
        if due.timestamp() <= time.time():
            return self._result(f"{when_text} is in the past. {_TIME_HELP}", ok=False)
        # The model sometimes sets the same reminder again when asked about it.
        for existing in self.store.pending():
            if (
                abs(existing.due_at - due.timestamp()) < 60
                and existing.text.lower() == " ".join(text.split()).lower()
            ):
                return self._result(
                    f"Reminder #{existing.id} is already set for "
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
            f"({due.strftime('%a %d %b')}): {reminder.text}. {_delivery_note()}",
            id=reminder.id,
            due_at=reminder.due_at,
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
                "numbers and times."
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
                "or by words from it ('the dinner reminder')."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "reminder": {
                        "type": "string",
                        "description": (
                            "The reminder number (e.g. '3') or words from its text."
                        ),
                    }
                },
                "required": ["reminder"],
                "additionalProperties": False,
            },
            category="productivity",
            required_capabilities=["memory:write"],
        )

    def execute(self, **params: Any) -> ToolResult:
        target = str(params.get("reminder") or "").strip().lstrip("#")
        if not target:
            return self._result("Say which reminder to cancel.", ok=False)
        pending = self.store.pending()
        if not pending:
            return self._result("There are no reminders to cancel.", ok=False)
        matches: list[Reminder]
        if target.isdigit():
            matches = [r for r in pending if r.id == int(target)]
        else:
            words = [
                w for w in re.findall(r"[a-z0-9]+", target.lower()) if w not in _STOP
            ]
            matches = [
                r for r in pending if words and all(w in r.text.lower() for w in words)
            ]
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
        if not self.store.cancel(reminder.id):
            return self._result(
                f"Reminder #{reminder.id} has already gone off.", ok=False
            )
        return self._result(
            f"Cancelled reminder {format_reminder(reminder)}.", id=reminder.id
        )


_STOP = {"the", "a", "an", "my", "reminder", "reminders", "to", "for", "about", "one"}


__all__ = [
    "ReminderCancelTool",
    "ReminderListTool",
    "ReminderSetTool",
    "format_reminder",
]
