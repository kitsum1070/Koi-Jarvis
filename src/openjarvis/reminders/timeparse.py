"""Turn spoken reminder times into a local datetime.

The local model passes the user's own words ("1630", "in 20 minutes",
"tomorrow at 9", "half past 4"), and this module does the date arithmetic,
which small models get wrong. Every parser here matches the whole phrase or
nothing, so a reminder is never set for a time the user did not say.

Hours from 1 to 12 without am or pm are read as the next time that has not
passed yet today (so "at 4" said at 14:00 means 16:00). With a later day,
7 to 12 mean the morning and noon, 1 to 6 the afternoon.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional, Tuple

WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)

_NUMBER_WORDS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "forty five": 45,
    "a few": 3,
    "a couple of": 2,
    "a couple": 2,
}

_UNIT_SECONDS = {
    "s": 1,
    "sec": 1,
    "secs": 1,
    "second": 1,
    "seconds": 1,
    "m": 60,
    "min": 60,
    "mins": 60,
    "minute": 60,
    "minutes": 60,
    "h": 3600,
    "hr": 3600,
    "hrs": 3600,
    "hour": 3600,
    "hours": 3600,
    "d": 86400,
    "day": 86400,
    "days": 86400,
    "week": 604800,
    "weeks": 604800,
}

_NUM = (
    r"\d+(?:\.\d+)?|forty[- ]five|a couple of|a couple|a few|an?|one|two|three|"
    r"four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty"
)
_UNIT = r"hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s|days?|d|weeks?"

_RELATIVE_RE = re.compile(
    r"^(?:in\s+)?(?P<half>half an?\s+hour)?"
    rf"(?:(?P<n>{_NUM})\s*(?P<unit>{_UNIT}))?"
    r"(?:\s*(?:and\s+)?(?:(?P<andhalf>a half)"
    r"|(?P<n2>\d+)\s*(?P<unit2>minutes?|mins?|m)))?"
    r"(?:\s+from\s+now|\s+later|\s+time)?$"
)

_DAY = (
    r"today|tonight|tomorrow(?:\s+(?:morning|afternoon|evening|night))?|"
    r"this\s+(?:morning|afternoon|evening)|"
    r"(?:on\s+|next\s+|this\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"(?:\s+(?:morning|afternoon|evening|night))?"
)
_CLOCK = (
    r"noon|midday|midnight|"
    r"(?:half|quarter)\s+(?:past|to)\s+\d{1,2}|"
    r"\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)|"
    r"\d{1,2}[:.]\d{2}|"
    r"\d{4}|"
    r"\d{1,2}(?:\s*o'?clock)?"
)
_ABSOLUTE_RE = re.compile(
    rf"^(?:(?P<day1>{_DAY})\s*,?\s*)?"
    r"(?:(?P<at>at|by|for|around|about)\s+)?"
    rf"(?P<clock>{_CLOCK})?"
    rf"(?:\s*,?\s*(?P<day2>{_DAY}))?$"
)
_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[t ]\d{1,2}:\d{2}(?::\d{2})?)?$")

# Hours used when only a day is given.
_PART_HOURS = {"morning": 9, "afternoon": 15, "evening": 18, "night": 20}


class TimeParseError(ValueError):
    """The phrase is not a time this module understands."""


def _clean(text: str) -> str:
    text = (text or "").strip().lower().replace("’", "'")
    text = re.sub(r"[!?]+$", "", text).strip()
    if text.endswith(".") and not re.search(r"[ap]\.m\.$", text):
        text = text[:-1]
    return re.sub(r"\s+", " ", text).strip()


def _number(word: str) -> float:
    word = word.replace("-", " ")
    if word in _NUMBER_WORDS:
        return float(_NUMBER_WORDS[word])
    return float(word)


def parse_relative(text: str) -> Optional[timedelta]:
    """'in 20 minutes', 'in an hour and a half', '1h 30m' -> timedelta."""
    match = _RELATIVE_RE.match(text)
    if not match or not (match.group("half") or match.group("n")):
        return None
    seconds = 0.0
    if match.group("half"):
        seconds += 1800
    if match.group("n"):
        unit = _UNIT_SECONDS[match.group("unit")]
        seconds += _number(match.group("n")) * unit
        if match.group("andhalf"):
            seconds += 0.5 * unit
    if match.group("n2"):
        seconds += int(match.group("n2")) * 60
    if seconds <= 0:
        return None
    return timedelta(seconds=round(seconds))


def _parse_clock(clock: str) -> Tuple[int, int, bool]:
    """(hour, minute, exact). Not exact means 1 to 12 with no am or pm."""
    if clock in ("noon", "midday"):
        return 12, 0, True
    if clock == "midnight":
        return 0, 0, True
    rel = re.match(r"^(half|quarter)\s+(past|to)\s+(\d{1,2})$", clock)
    if rel:
        hour = int(rel.group(3))
        if not 1 <= hour <= 12:
            raise TimeParseError(clock)
        minutes = 30 if rel.group(1) == "half" else 15
        if rel.group(2) == "to":
            return (hour - 1) or 12, 60 - minutes, False
        return hour, minutes, False
    if re.fullmatch(r"\d{4}", clock):
        hour, minute = int(clock[:2]), int(clock[2:])
        if hour > 23 or minute > 59:
            raise TimeParseError(clock)
        return hour, minute, True
    m = re.match(
        r"^(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.?|p\.m\.?)?(?:\s*o'?clock)?$", clock
    )
    if not m:
        raise TimeParseError(clock)
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if minute > 59 or hour > 23:
        raise TimeParseError(clock)
    suffix = m.group(3)
    if suffix:
        if not 1 <= hour <= 12:
            raise TimeParseError(clock)
        hour %= 12
        if suffix.startswith("p"):
            hour += 12
        return hour, minute, True
    if hour == 0 or hour >= 13 or (len(m.group(1)) == 2 and m.group(1).startswith("0")):
        return hour, minute, True
    return hour, minute, False


def _day_offset(day: str, now: datetime) -> Tuple[int, Optional[str], str]:
    """(days from today, part of day, kind) where kind is today/later/weekday."""
    words = day.split()
    lead = words.pop(0) if words and words[0] in ("on", "next", "this") else ""
    part = words.pop() if words and words[-1] in _PART_HOURS else None
    name = " ".join(words)
    if name in ("", "today"):
        return 0, part, "today"
    if name == "tonight":
        return 0, "night", "today"
    if name == "tomorrow":
        return 1, part, "later"
    if name in WEEKDAYS:
        ahead = (WEEKDAYS.index(name) - now.weekday()) % 7
        if lead == "next" and ahead == 0:
            ahead = 7
        return ahead, part, "weekday"
    raise TimeParseError(day)


def _daytime_hour(hour: int) -> int:
    """1 to 6 mean the afternoon, 7 to 11 the morning, 12 noon."""
    return hour + 12 if 1 <= hour <= 6 else hour


def parse_when(text: str, now: Optional[datetime] = None) -> datetime:
    """The local datetime meant by *text*. Raises TimeParseError."""
    now = now or datetime.now()
    phrase = _clean(text)
    if not phrase:
        raise TimeParseError("no time given")

    if _ISO_RE.match(phrase):
        value = datetime.fromisoformat(re.sub(r"[t ]", "T", phrase))
        return value.replace(hour=9) if len(phrase) == 10 else value

    delta = parse_relative(phrase)
    if delta is not None:
        return (now + delta).replace(microsecond=0)

    match = _ABSOLUTE_RE.match(phrase)
    if not match:
        raise TimeParseError(text)
    clock = match.group("clock")
    day = match.group("day1") or match.group("day2")
    if not clock and not day:
        raise TimeParseError(text)

    offset, part, kind = _day_offset(day, now) if day else (0, None, "")
    base = (now + timedelta(days=offset)).replace(second=0, microsecond=0)

    def roll(result: datetime) -> datetime:
        """Move a time that has passed to its next occurrence."""
        if result > now:
            return result
        if kind == "weekday":
            return result + timedelta(days=7)
        if kind == "today":
            raise TimeParseError(f"{text} has already passed")
        return result + timedelta(days=1)

    if not clock:
        return roll(base.replace(hour=_PART_HOURS.get(part or "", 9), minute=0))

    hour, minute, exact = _parse_clock(clock)
    if not exact:
        h12 = hour % 12
        if part in ("afternoon", "evening", "night"):
            hour = h12 + 12
        elif part == "morning":
            hour = h12
        elif kind in ("later", "weekday"):
            hour = _daytime_hour(hour)
        else:
            options = [
                base.replace(hour=h12, minute=minute),
                base.replace(hour=h12 + 12, minute=minute),
            ]
            future = [c for c in options if c > now]
            if future:
                return min(future)
            if kind == "today":
                raise TimeParseError(f"{text} has already passed")
            # Both have passed: the same words tomorrow mean daytime.
            tomorrow = base + timedelta(days=1)
            return tomorrow.replace(hour=_daytime_hour(hour), minute=minute)
    return roll(base.replace(hour=hour, minute=minute))


# ---------------------------------------------------------------------------
# Whole requests: "remind me to cook dinner at 1630"
# ---------------------------------------------------------------------------

_REQUEST_RE = re.compile(
    r"^(?:(?:hey |ok |okay )?jarvis,?\s+)?(?:please\s+)?"
    r"(?:can you\s+|could you\s+)?"
    r"(?:remind me|set (?:a |me a )?reminder)\b\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_TIME_STARTERS = {
    "at",
    "in",
    "on",
    "by",
    "for",
    "around",
    "today",
    "tonight",
    "tomorrow",
    "this",
    "next",
    "half",
    "quarter",
    "noon",
    "midday",
    "midnight",
    *WEEKDAYS,
}
_TASK_LEAD = re.compile(r"^(?:for\s+|to\s+|that\s+|about\s+|:\s*|-\s*)", re.IGNORECASE)


def _strip_task(text: str) -> str:
    text = text.strip(" ,.;:-")
    text = _TASK_LEAD.sub("", text).strip(" ,.;:-")
    text = re.sub(r"\s+(?:please|pls|thanks|thank you)$", "", text, flags=re.IGNORECASE)
    return text.strip(" ,.;:-")


def _starts_time(word: str) -> bool:
    word = word.lower().strip(",")
    return word in _TIME_STARTERS or bool(re.match(r"^\d", word))


def split_reminder_request(
    text: str, now: Optional[datetime] = None
) -> Optional[Tuple[str, datetime, str]]:
    """(task, due time, time phrase) for 'remind me to X at T', else None.

    Handles the time at the end ("remind me to call mum at 6pm") or right
    after "remind me" ("remind me in 10 minutes to check the oven").
    """
    cleaned = re.sub(
        r"[\s,]+(?:please|pls|thanks|thank you|cheers)[.!?]*$",
        "",
        (text or "").strip(),
        flags=re.IGNORECASE,
    )
    match = _REQUEST_RE.match(cleaned.rstrip(".!?"))
    if not match:
        return None
    words = match.group("rest").split()
    if len(words) < 2:
        return None
    # Time at the end: the longest ending that parses.
    for i in range(1, len(words)):
        if not _starts_time(words[i]):
            continue
        phrase = " ".join(words[i:])
        if re.fullmatch(r"\d{1,2}", phrase):
            continue  # "buy 2" is not a time
        try:
            when = parse_when(phrase, now)
        except TimeParseError:
            continue
        task = _strip_task(" ".join(words[:i]))
        if task:
            return task, when, phrase
    # Time first: "remind me at 6 to call mum".
    if not _starts_time(words[0]):
        return None
    for j in range(1, len(words)):
        if words[j].lower() not in ("to", "that", "about"):
            continue
        phrase = " ".join(words[:j]).strip(",")
        try:
            when = parse_when(phrase, now)
        except TimeParseError:
            continue
        task = _strip_task(" ".join(words[j:]))
        if task:
            return task, when, phrase
    return None


def describe_due(due: datetime, now: Optional[datetime] = None) -> str:
    """'16:30 today', '09:00 tomorrow' or '09:00 on Monday 1 December'."""
    now = now or datetime.now()
    clock = due.strftime("%H:%M")
    days = (due.date() - now.date()).days
    if days == 0:
        return f"{clock} today"
    if days == 1:
        return f"{clock} tomorrow"
    if 1 < days < 7:
        return f"{clock} on {due.strftime('%A')}"
    return f"{clock} on {due.strftime('%A')} {due.day} {due.strftime('%B')}"


__all__ = [
    "TimeParseError",
    "describe_due",
    "parse_relative",
    "parse_when",
    "split_reminder_request",
]
