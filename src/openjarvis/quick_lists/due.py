"""Read the due date of an entry, with the date reading that reminders use.

A due date is either given on its own ("friday") or written at the end of the
entry after "by" or "due" ("hand in the coursework by 14 January"). Any other
date belongs to the entry, as in "book a table for 24 December", and the text
stays as it is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from openjarvis.reminders.timeparse import (
    DateError,
    TimeParseError,
    TimePassedError,
    find_repeat,
    parse_day,
)

# "none", and what the model sends when there is no deadline.
_NO_DATE_RE = re.compile(
    r"\W*|(?:no|none|null|nil|n/?a|never|nothing|empty|remove|clear|delete|"
    r"any ?time|whenever|unknown|(?:no|without an?|remove the|clear the) "
    r"(?:due )?(?:date|deadline)|not (?:given|set|specified))\W*",
    re.IGNORECASE,
)

_LEAD_RE = re.compile(
    r"(?P<is>\s+(?:(?:that|which)(?:\s+is|\s+are|['’]s)|is|are))?"
    r"(?P<gap>[\s,;:(\[-]+)(?P<word>due|by)\b:?\s+",
    re.IGNORECASE,
)
# "when the rent is due friday" asks about a due date and does not set one.
_ASKS_RE = re.compile(
    r"\b(?:if|whether|when|what|what's|why|who|which|how)\b", re.IGNORECASE
)
_NOT_BEFORE_DUE = frozenset(
    "was were be been being not isn't aren't wasn't weren't it's its that's "
    "what's when's still already now or and".split()
)
# "drop by tomorrow" and "stand by friday" are visits and verbs, not deadlines.
_NOT_BEFORE_BY = frozenset(
    "drop stop swing pop come go pass stand not or and than".split()
)


class DueError(ValueError):
    """The words do not give a due date. The message says why."""


@dataclass(frozen=True, slots=True)
class Due:
    """A due date, and any time of day given with it ("by 5pm")."""

    day: date
    time: str = ""


@dataclass(frozen=True, slots=True)
class DueText:
    """An entry's text, the due date taken from it, and why one was not."""

    title: str
    due: Optional[Due] = None
    problem: str = ""


def _time_words(clock: Optional[str], part: Optional[str]) -> str:
    if clock:
        return f"by {clock}"
    if part:
        return "at night" if part == "night" else f"in the {part}"
    return ""


def read_due(words: str, now: datetime) -> Due:
    """The due date meant by *words*, such as "friday" or "by 14 January"."""
    words = " ".join(words.split())
    try:
        day, clock, part = parse_day(re.sub(r"(?i)^due:?\s+", "", words), now)
    except DateError as exc:
        raise DueError(str(exc)) from None
    except TimePassedError:
        raise DueError(f"'{words}' has already passed.") from None
    except TimeParseError:
        raise DueError(f"'{words}' is not a day I can read.") from None
    return Due(day, _time_words(clock, part))


def _belongs_to_text(head: str, lead: re.Match[str], tail: str) -> bool:
    """Whether "by" or "due" is part of the entry instead of its deadline."""
    before = head.lower().split()
    if not before or find_repeat(head):
        return True
    if lead.group("word").lower() == "due":
        return before[-1] in _NOT_BEFORE_DUE or bool(
            lead.group("is") and _ASKS_RE.search(head)
        )
    if before[-1] in _NOT_BEFORE_BY:
        return True
    # "Scale the recipe by 3/4" is a fraction, "by 24/12" is a date.
    fraction = re.fullmatch(r"(\d{1,2})/(\d{1,2})", tail)
    return bool(fraction and int(fraction.group(1)) < int(fraction.group(2)))


def split_due(text: str, now: datetime) -> DueText:
    """Take a due date from the end of *text*, or leave the text as it is."""
    for lead in _LEAD_RE.finditer(text):
        head = text[: lead.start()].rstrip(" ,;:-")
        tail = text[lead.end() :].strip().rstrip(".!)] ")
        if not tail or _belongs_to_text(head, lead, tail):
            continue
        try:
            day, clock, part = parse_day(tail, now)
        except DateError as exc:
            return DueText(text, problem=str(exc))
        except TimePassedError:
            return DueText(text, problem=f"'{tail}' has already passed.")
        except TimeParseError:
            continue
        return DueText(head, Due(day, _time_words(clock, part)))
    return DueText(text)


def is_no_date(words: str) -> bool:
    """Whether *words* say that there is no due date. Blank text does not."""
    words = " ".join(words.split())
    return bool(words and _NO_DATE_RE.fullmatch(words))


def is_part_of(title: str, words: str) -> bool:
    """Whether *title* uses the day in *words* itself: "a cake for friday"."""
    day = re.sub(r"(?i)^(?:for|on)\s+", "", " ".join(words.split()))
    return bool(day) and bool(
        re.search(rf"(?i)\b(?:for|on)\s+{re.escape(day)}(?!\w)", title)
    )


def with_words(title: str, words: str) -> str:
    """*title* followed by *words*, unless it holds them already."""
    words = " ".join(words.split())
    if not words or re.search(rf"(?i)(?<!\w){re.escape(words)}(?!\w)", title):
        return title
    if not re.match(r"(?i)(?:by|due|on|in|at|before|until|every|each)\b", words):
        words = f"by {words}"
    return f"{title.rstrip()} {words}"


def _date_words(day: date, today: date) -> str:
    year = "" if day.year == today.year else f" {day.year}"
    return f"{day:%a} {day.day} {day:%b}{year}"


def describe_day(day: date, today: date) -> str:
    """'today (Tue 22 Dec)', 'tomorrow (Wed 23 Dec)' or 'Thu 14 Jan 2027'."""
    words = _date_words(day, today)
    name = {0: "today", 1: "tomorrow"}.get((day - today).days)
    return f"{name} ({words})" if name else words


def due_label(day: date, today: date) -> str:
    """How a due date reads in a list: 'due today' or 'overdue, was due ...'."""
    if day < today:
        return f"overdue, was due {_date_words(day, today)}"
    name = {0: "today", 1: "tomorrow"}.get((day - today).days)
    return f"due {name or _date_words(day, today)}"


__all__ = [
    "Due",
    "DueError",
    "DueText",
    "describe_day",
    "due_label",
    "is_no_date",
    "is_part_of",
    "read_due",
    "split_due",
    "with_words",
]
