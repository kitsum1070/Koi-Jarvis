"""Reminders that repeat: the rule, its dates, and the words that ask for one.

A rule says which days of the week and what time of day, and is stored as an
iCalendar rule (RFC 5545) such as ``FREQ=WEEKLY;BYDAY=MO,TH;BYHOUR=9;BYMINUTE=0``.
Dates are worked out from the rule and the PC's own clock each time, so a
reminder for 09:00 stays at 09:00 when the clocks change. A time that the
change skips goes off an hour later that day, and one that happens twice goes
off the first time only.

As in :mod:`openjarvis.reminders.timeparse`, a phrase is understood completely
or refused.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import NamedTuple, Optional, Tuple

from openjarvis.reminders.chinese_times import mentions_day, mentions_time
from openjarvis.reminders.timeparse import (
    _ABOUT_A_DAY,
    _ANY_DAY_RE,
    _CLOCK,
    _DATE,
    _MONTH,
    _NUM,
    _PART,
    _PART_HOURS,
    _REPEAT,
    _REPEAT_ADVERB,
    _SHORT_WEEKDAY,
    _WEEKDAY,
    WEEKDAYS,
    TimeParseError,
    _clean,
    _daytime_hour,
    _full_weekday,
    _parse_clock,
    _polite_from,
    _request_words,
    _strip_task,
    find_repeat,
    parse_when,
    time_parts,
)

_CODES = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
# What each part of the day can hold; anything else contradicts itself.
_HOURS_OF = {
    "morning": range(1, 12),
    "afternoon": range(12, 19),
    "evening": range(16, 24),
    "night": (*range(18, 24), *range(5)),
}
_EVERY_DAY = tuple(range(7))
_MON_TO_FRI = tuple(range(5))


class RepeatError(TimeParseError):
    """The repeat cannot be set. The message says why, for the user."""


class RepeatTimeError(RepeatError):
    """The days are clear but the time of day is missing."""


@dataclass(frozen=True, slots=True)
class Repeat:
    """Days of the week (0 is Monday) and the time of day."""

    days: Tuple[int, ...]
    hour: int
    minute: int

    @classmethod
    def from_rule(cls, rule: str) -> "Repeat":
        """Read a stored rule. ValueError if this version does not know it."""
        parts = dict(part.partition("=")[::2] for part in rule.split(";"))
        frequency = parts.pop("FREQ", "")
        try:
            hour, minute = int(parts.pop("BYHOUR")), int(parts.pop("BYMINUTE"))
            time(hour, minute)
            if frequency == "DAILY":
                days = _EVERY_DAY
            else:
                days = tuple(_CODES.index(d) for d in parts.pop("BYDAY").split(","))
        except KeyError as exc:
            raise ValueError(f"Unknown repeat rule: {rule}") from exc
        if parts or frequency not in ("DAILY", "WEEKLY"):
            raise ValueError(f"Unknown repeat rule: {rule}")
        return cls(tuple(sorted(set(days))), hour, minute)

    @property
    def rule(self) -> str:
        if self.days == _EVERY_DAY:
            days = "FREQ=DAILY"
        else:
            days = "FREQ=WEEKLY;BYDAY=" + ",".join(_CODES[d] for d in self.days)
        return f"{days};BYHOUR={self.hour};BYMINUTE={self.minute}"

    def _on(self, day: datetime) -> float:
        return datetime.combine(day.date(), time(self.hour, self.minute)).timestamp()

    def next_after(self, moment: float) -> float:
        """The first time after *moment* (both Unix timestamps)."""
        today = datetime.fromtimestamp(moment)
        days = (today + timedelta(days=ahead) for ahead in range(9))
        return next(
            due
            for due in (self._on(day) for day in days if day.weekday() in self.days)
            if due > moment
        )

    def latest_by(self, moment: float) -> float:
        """The last time at or before *moment*."""
        today = datetime.fromtimestamp(moment)
        days = (today - timedelta(days=ago) for ago in range(9))
        return next(
            due
            for due in (self._on(day) for day in days if day.weekday() in self.days)
            if due <= moment
        )

    def describe_days(self) -> str:
        """'every day', 'every weekday' or 'every Monday and Thursday'."""
        if self.days == _EVERY_DAY:
            return "every day"
        if self.days == _MON_TO_FRI:
            return "every weekday"
        *first, last = (WEEKDAYS[day].title() for day in self.days)
        return "every " + (f"{', '.join(first)} and {last}" if first else last)

    def describe(self) -> str:
        """'every weekday at 08:00'."""
        return f"{self.describe_days()} at {self.hour:02}:{self.minute:02}"


# ---------------------------------------------------------------------------
# "every weekday at 8", "9am daily", "on mondays and thursdays at 6pm"
# ---------------------------------------------------------------------------

_EVERY = r"(?:every|each)\s+(?:single\s+)?"
_NAME = rf"(?:{_WEEKDAY}|{_SHORT_WEEKDAY})s?\b"
_JOIN = r"\s*(?:-|/|&|\band\b|\bto\b|\bthrough\b|\s)\s*(?:(?:on|every|each)\s+)?"
_NAMES = rf"{_NAME}(?:{_JOIN}{_NAME})*"
_WORKDAY = r"(?:weekday|week\s+day|workday|work\s+day|working\s+day)"
_WEEKLY = r"(?:(?:every|each)\s+week|weekly|once\s+(?:a|per|every|each)\s+week)"


def _time(name: str) -> str:
    return (
        rf"(?:(?:at|by|around|about)\s+)?(?P<{name}>{_CLOCK})"
        rf"(?:\s+(?:in\s+the|at)\s+(?P<{name}_part>{_PART}))?"
    )


_KIND = (
    rf"(?P<daily>{_EVERY}day|daily|everyday|once\s+(?:a|per|every|each)\s+day)|"
    rf"{_EVERY}(?P<part>{_PART})|(?P<nightly>nightly)|"
    rf"(?:(?P<workdays>{_EVERY}{_WORKDAY}s?|(?:on\s+)?{_WORKDAY}s)|"
    rf"(?P<weekends>{_EVERY}weekend|(?:on\s+|at\s+)?weekends)|"
    rf"(?:{_EVERY}|{_WEEKLY}\s+(?:on\s+)?)(?P<names>{_NAMES})|"
    rf"(?:on\s+)?(?P<names2>{_NAMES})\s+(?:{_time('middle')}\s+)?{_WEEKLY}|"
    rf"(?:on\s+)?(?P<plural>{_NAMES}))"
    rf"(?:\s+(?:in\s+the\s+|at\s+)?(?P<part2>{_PART})s?\b)?"
)


_PHRASE_RE = re.compile(
    rf"^(?:{_time('before')}\s+)?(?:{_KIND})(?:\s+{_time('after')})?$"
)
_WEEK_ONLY_RE = re.compile(
    rf"^(?:{_time('before')}\s+)?{_WEEKLY}(?:\s+{_time('after')})?$"
)


class _Reading(NamedTuple):
    days: Tuple[int, ...]
    part: Optional[str]
    clock: Optional[str]


def _read_names(text: str) -> Tuple[int, ...]:
    """'mon, wed and fri' or 'monday to friday' as day numbers."""
    days: set[int] = set()
    last: Optional[int] = None
    until = False
    for word in re.findall(r"[a-z]+|-", text):
        if not re.fullmatch(_NAME, word):
            until = until or word in ("-", "to", "through")
            continue
        day = WEEKDAYS.index(_full_weekday(word))
        if until and last is not None:
            days.update((last + n) % 7 for n in range((day - last) % 7))
        days.add(day)
        last, until = day, False
    return tuple(sorted(days))


def _read(phrase: str) -> Optional[_Reading]:
    """The days, part of day and clock time in a cleaned phrase, or None."""
    match = _PHRASE_RE.match(phrase)
    if not match:
        return None
    clocks = [c for c in (match["before"], match["middle"], match["after"]) if c]
    if len(clocks) > 1:
        return None
    names = match["names"] or match["names2"] or match["plural"]
    if match["plural"] and not re.search(r"days\b", names):
        return None  # "on monday" is one day
    if names:
        days = _read_names(names)
    elif match["workdays"]:
        days = _MON_TO_FRI
    elif match["weekends"]:
        days = (5, 6)
    else:
        days = _EVERY_DAY
    parts = {
        match["part"],
        match["part2"],
        match["before_part"],
        match["middle_part"],
        match["after_part"],
        "night" if match["nightly"] else None,
    } - {None}
    if len(parts) > 1:
        return None
    return _Reading(days, next(iter(parts), None), clocks[0] if clocks else None)


def _not_supported(phrase: str) -> RepeatError:
    return RepeatError(
        "Nothing was set. A reminder can repeat every day, on weekdays or on chosen "
        "days of the week, at one time of day, such as 'every day at 9am' or 'every "
        f"monday and thursday at 6pm'. It cannot repeat '{phrase}'."
    )


def parse_repeat(text: str) -> Repeat:
    """The repeat meant by *text*. Raises RepeatError with the reason if none."""
    phrase = _clean(text)
    reading = _read(phrase)
    if reading is None:
        if _WEEK_ONLY_RE.match(phrase):
            raise RepeatError(
                "Nothing was set yet: on which day of the week? For example, "
                "'every friday at 9am'."
            )
        raise _not_supported(phrase)
    days, part, clock = reading
    if clock is None:
        if part is None:
            shown = Repeat(days, 0, 0).describe_days()
            raise RepeatTimeError(
                f"Nothing was set yet: at what time {shown}? For example, "
                f"'{shown} at 9am'."
            )
        return Repeat(days, _PART_HOURS[part], 0)
    try:
        hour, minute, exact = _parse_clock(clock)
    except TimeParseError:
        raise RepeatError(f"Nothing was set: '{clock}' is not a time.") from None
    if not exact:
        half = hour % 12
        if part == "morning":
            hour = half
        elif part == "night":
            hour = half if half < 5 else half + 12
        elif part:
            hour = half + 12
        else:
            hour = _daytime_hour(hour)
    if part == "night" and hour < 5 and days != _EVERY_DAY:
        raise RepeatError(
            f"Nothing was set: {hour:02}:{minute:02} is already the next day. Say the "
            "day it falls on, such as 'every saturday at 1am'."
        )
    if part and hour not in _HOURS_OF[part]:
        raise RepeatError(f"Nothing was set: '{clock}' does not fit '{part}'.")
    return Repeat(days, hour, minute)


# ---------------------------------------------------------------------------
# Whole requests: "remind me to take my pills every day at 9am"
# ---------------------------------------------------------------------------

# When a repeat starts, ends or pauses. There is no way to set that.
_LIMIT = (
    r"\b(?:until|till|except|unless|starting|from)\s+(?:the\s+)?"
    r"(?:next\s+|end\s+|first\s+|last\s+)?(?:of\s+)?"
    rf"(?:{_DATE}|{_MONTH}|{_NAME}|tomorrow|today|now|week\w*|month\w*|year\w*|"
    r"holidays?|christmas|easter|summer|term)\b|"
    rf"\bfor\s+(?:the\s+)?(?:next\s+)?(?:(?:{_NUM})\s+)?"
    r"(?:days?|nights?|weeks?|fortnight|months?|years?)\b"
)
_LIMIT_RE = re.compile(_LIMIT)
# Words that can hold another time or a condition. A quick answer would lose them,
# so the model gets such a request instead.
_UNCLEAR_RE = re.compile(
    rf"{_LIMIT}|\b(?:until|till|except|unless|starting|if|whether|that|which|who|"
    r"because|when|while|twice|once|noon|midday|midnight|(?:half|quarter)\s+"
    r"(?:past|to))\b|"
    rf"\b(?:{_NUM})\s+times\b|"
    r"\b(?:at|by|around|about|before|after)\s+\d|\d[:.]\d\d\b|"
    r"\d\s*(?:am|pm|a\.m|p\.m|o'?clock)\b"
)
# "my daily at 9" is a thing, not a repeat.
_BEFORE_A_NOUN = {"a", "an", "the", "this", "that", "my", "our", "your", "his", "her"}
_LINKS = ("to", "that", "about")


def first_time(text: str, now: datetime) -> Tuple[Tuple[int, ...], datetime]:
    """The days on which *text* comes back, none for one time, and its first time.

    Raises TimeParseError if *text* is neither a repeat nor a time.
    """
    if not find_repeat(text, any_word=True):
        return (), parse_when(text, now)
    repeat = parse_repeat(text)
    return repeat.days, datetime.fromtimestamp(repeat.next_after(now.timestamp()))


def find_limit(text: str) -> Optional[str]:
    """'until friday' or 'for 10 days' in *text*, or None."""
    match = _LIMIT_RE.search(_clean(text))
    return match.group() if match else None


def same_days(repeat: Repeat, words: str) -> bool:
    """Whether *words*, such as 'every day', name the days of *repeat*."""
    reading = _read(_clean(words))
    return reading is not None and reading.days == repeat.days


def _split(words: list[str]) -> Optional[Tuple[int, int, str]]:
    """(start, end, repeat phrase) when the repeat comes first or last, else None.

    The task is ``words[start:end]``.
    """
    for j in range(1, len(words) - 1):
        # "every morning about 8 to leave": "about" belongs to the time.
        if words[j] not in _LINKS or words[j + 1][0].isdigit():
            continue
        head, rest = " ".join(words[:j]), words[j + 1 :]
        reading = _read(head)
        if reading and not reading.clock:  # "every day to take my pills at 9am"
            for i in range(1, len(rest)):
                ending = " ".join(rest[i:])
                if rest[i] == "at" and time_parts(ending) == (False, True):
                    return j + 1, j + 1 + i, f"{head} {ending}"
        if reading and (reading.clock or reading.part):
            return j + 1, len(words), head
    for i in range(1, len(words)):
        # "take vitamin 3 daily" and "read Romans 8:28 daily" have no time.
        if words[i][0].isdigit() and not re.search(r"\d(?:am|pm)$", words[i]):
            continue
        phrase = " ".join(words[i:])
        reading = _read(phrase)
        if reading and (reading.clock or reading.part):
            return 0, i, phrase
    # A repeat without a time, or one that cannot be set: the tool says so.
    text = " ".join(words)
    match = re.search(rf"{_REPEAT}|{_REPEAT_ADVERB}", text)
    if not match:
        return None
    before, after = text[: match.start()], text[match.end() :]
    if before[-1:].strip() or after[:1].strip():
        return None  # It starts or ends inside a word, as in "day-to-day".
    before, after = before.strip(), after.strip()
    repeat_end = len(text[: match.end()].split())
    if not before:
        link = re.match(r"(?:to|that|about)\s+", after)
        return (repeat_end + 1, len(words), match.group()) if link else None
    if not after:
        return 0, len(before.split()), match.group()
    if time_parts(after) == (False, True):
        return 0, len(before.split()), f"{match.group()} {after}"
    return None


def split_repeat_request(text: str) -> Optional[Tuple[str, str]]:
    """(task, repeat phrase) for 'remind me to X every day at T', else None.

    The task is in the user's own words, capitals and marks included. The
    phrase is one that ``parse_repeat`` accepts, or one it explains why it
    cannot set. None if anything else in the request could change the meaning.
    """
    if mentions_time(text) or mentions_day(text):
        return None  # For the model, as in ``split_reminder_request``.
    typed = _request_words(text)
    # Read word by word, so that each word found is one that was typed. A comma
    # inside a word ("A,B") would make two of it.
    words = [_clean(word) for word in typed]
    if not all(word and " " not in word for word in words):
        return None
    # A repeat can only end the request before "please", never after it.
    end = _polite_from(typed)
    lead = 1 if words[:1] == ["for"] else 0  # "set a reminder for every day ..."
    if words[lead : lead + 1] == ["to"]:
        lead += 1
    found = _split(words[lead:end])
    if found is None:
        return None
    start, stop, phrase = found[0] + lead, found[1] + lead, found[2]
    ends_message = stop == end
    if ends_message:
        stop = len(typed)  # A task that ends the message keeps all of its end.
    rest = " ".join(words[start:stop])
    plain = _strip_task(rest, ends_message)
    if (
        not plain
        or plain in (*_LINKS, "again")
        or rest.split()[-1] in _BEFORE_A_NOUN | _ABOUT_A_DAY
        or _UNCLEAR_RE.search(rest)
        or _ANY_DAY_RE.search(rest)
        or find_repeat(rest, any_word=True)
    ):
        return None
    return _strip_task(" ".join(typed[start:stop]), ends_message), phrase


__all__ = [
    "Repeat",
    "RepeatError",
    "RepeatTimeError",
    "find_limit",
    "first_time",
    "parse_repeat",
    "same_days",
    "split_repeat_request",
]
