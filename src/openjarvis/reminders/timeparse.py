"""Turn spoken reminder times into a local datetime.

The local model passes the user's own words ("1630", "in 20 minutes",
"tomorrow at 9", "half past 4"), and this module does the date arithmetic,
which small models get wrong. Every parser here matches the whole phrase or
nothing, so a reminder is never set for a time the user did not say.

Hours from 1 to 12 without am or pm are read as the next time that has not
passed yet today (so "at 4" said at 14:00 means 16:00). With a later day,
7 to 12 mean the morning and noon, 1 to 6 the afternoon. At night, 12 and 1 to 4
are after midnight, so "friday night at 1" is early on Saturday, even with "pm".

Dates are read with the day first ("24/12"). Without a year they mean the next
such date. A date that does not exist, or that falls on another weekday than
the one given, is refused.

Chinese times are turned into English first (:mod:`.chinese_times`), so that all
of this holds for them too.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional, Tuple

from openjarvis.reminders import chinese_times

WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
_MONTH_STARTS = (
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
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

_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
# "sun" and "sat" are also ordinary words, so short names need "on" or a date.
_SHORT_WEEKDAY = r"(?:mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)"
_PART = r"(?:morning|afternoon|evening|night)"
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
)
_ORDINAL = r"\d{1,2}(?:st|nd|rd|th)\b"
_DAY_NUMBER = r"\d{1,2}(?:st|nd|rd|th)?\b"
_YEAR = r"(?:\s+20\d{2}\b)?"
_DATE = (
    rf"(?:(?:{_WEEKDAY}|{_SHORT_WEEKDAY})\s+)?"
    rf"(?:(?:the\s+)?{_DAY_NUMBER}\s+(?:of\s+)?{_MONTH}{_YEAR}|"
    rf"{_MONTH}\s+(?:the\s+)?{_DAY_NUMBER}{_YEAR}|"
    r"\d{4}-\d{2}-\d{2}\b|"
    r"\d{1,2}/\d{1,2}(?:/(?:20)?\d{2})?\b|"
    rf"(?:the\s+)?{_ORDINAL})"
)
_DAY = (
    rf"(?:on\s+|by\s+)?{_DATE}(?:\s+(?:in\s+the\s+)?{_PART})?|"
    r"on\s+the\s+\d{1,2}\b|"
    rf"in\s+(?:{_NUM})\s*(?:days?|weeks?)|"
    r"(?:the\s+)?day\s+after\s+tomorrow|"
    r"(?:by\s+)?(?:today|tonight|tomorrow(?:\s+(?:morning|afternoon|evening|night))?)|"
    r"this\s+(?:morning|afternoon|evening)|"
    rf"(?:on\s+|by\s+)?{_WEEKDAY}\s+(?:this|next)\s+week|"
    rf"(?:on\s+|by\s+|next\s+|this\s+)?{_WEEKDAY}(?:\s+{_PART})?|"
    rf"(?:on|by|next)\s+{_SHORT_WEEKDAY}(?:\s+{_PART})?"
)
_SUFFIX = r"(?:\s*(?:am|pm|a\.m\.?|p\.m\.?))?"
# "at 10 to 6" is ten minutes to six. Without "at" it may be from ten until six.
_AT = r"(?:(?<=\bat\s)|(?<=\bby\s)|(?<=\baround\s)|(?<=\babout\s))"
_CLOCK = (
    r"noon|midday|midnight|"
    rf"(?:half|quarter|\d{{1,2}}\s+min(?:ute)?s?)\s+(?:past|to)\s+\d{{1,2}}{_SUFFIX}|"
    rf"\d{{1,2}}\s+past\s+\d{{1,2}}{_SUFFIX}|"
    rf"{_AT}\d{{1,2}}\s+to\s+\d{{1,2}}{_SUFFIX}|"
    r"\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)|"
    r"\d{1,2}[:.]\d{2}|"
    r"\d{4}|"
    r"\d{1,2}(?:\s*o'?clock)?"
)
_ABSOLUTE_RE = re.compile(
    rf"^(?:(?P<day1>{_DAY})\s*,?\s*)?"
    r"(?:(?:at|by|for)\s+)?(?:(?:around|about)\s+)?"
    rf"(?P<clock>{_CLOCK})?"
    rf"(?:\s*,?\s*(?P<day2>{_DAY}))?$"
)
_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[t ]\d{1,2}:\d{2}(?::\d{2})?)?$")

# "5 minutes before 3pm", "an hour after noon", "2 days before 24 december"
_OFFSET_RE = re.compile(
    rf"^(?P<amount>(?:half an?|(?:{_NUM})\s*(?:{_UNIT}))\b.*?)"
    r"\s+(?P<way>before|after)\s+(?P<base>.+)$"
)
_OFFSET_IN_TEXT_RE = re.compile(
    rf"\b(?:half an? hour|(?:{_NUM})\s*(?:{_UNIT}))\s+(?:before|after)\b"
)
# "before 5pm", "between 3 and 4pm", "5 or 6pm": more than one time fits.
_VAGUE_RE = re.compile(
    r"^(?:any\s*time\s+|some\s*time\s+)?(?:before|after|between|from|until|till|since)\b"
    r"|\d\s*(?:am|pm)?\s*(?:\b(?:or|to|and)\b|-)\s*\d"
)

# Hours used when only a day is given.
_PART_HOURS = {"morning": 9, "afternoon": 15, "evening": 18, "night": 20}

_ZERO = timedelta(0)


class TimeParseError(ValueError):
    """The phrase is not a time this module understands."""


class TimePassedError(TimeParseError):
    """The phrase names a time that is over."""


class DateError(TimeParseError):
    """The date does not exist or contradicts itself. The message says how."""


class VagueTimeError(TimeParseError):
    """The phrase fits more than one time, as "before 5pm" does."""


_HOUR_WORDS = "one two three four five six seven eight nine ten eleven twelve".split()
# "Ten to 7", "10 to 7", "half past eight": minutes counted from an hour.
_FROM_THE_HOUR_RE = re.compile(
    r"(?P<lead>\b(?:at|by|around|about|(?:remind|wake) me(?: up)?)\s+)?"
    r"\b(?P<minutes>half|quarter|\d{1,2}|five|ten|twenty(?:[- ]five)?)"
    r"(?P<unit>\s+min(?:ute)?s?)?\s+(?P<way>past|to)\s+"
    rf"(?P<hour>\d{{1,2}}|{'|'.join(_HOUR_WORDS)})(?!\d|[:.]\d)"
    r"(?P<half>\s*[ap](?:m\b|\.m\.?))?(?![a-z])",
    re.IGNORECASE,
)


def with_clock_times(text: str) -> str:
    """*text* with "at ten to 7" written as "at 6:50".

    "10 to 7" alone may be from ten until seven, and stays. After "remind me" it
    is a time, since a reminder has only one.
    """

    def on_the_clock(match: re.Match[str]) -> str:
        lead, hour = match["lead"] or "", match["hour"].lower()
        spoken = re.split(r"[- ]", match["minutes"].lower())
        # Nobody writes "ten to 7" for a span. "Ten to seven" may be one.
        clear = (
            lead
            or match["unit"]
            or spoken[0] in ("half", "quarter")
            or (spoken[0].isalpha() and hour.isdigit())
        )
        if match["way"].lower() == "to" and not clear:
            return match[0]
        if spoken[0] in _NUMBER_WORDS:
            spoken = [str(sum(_NUMBER_WORDS[word] for word in spoken))]
        if hour in _HOUR_WORDS:
            hour = str(_HOUR_WORDS.index(hour) + 1)
        said = f"{spoken[0]}{match['unit'] or ''} {match['way']} {hour}"
        try:
            at, minute, _ = _parse_clock(f"{said}{match['half'] or ''}".lower())
        except TimeParseError:
            return match[0]
        if not match["half"]:
            return f"{lead}{at}:{minute:02d}"
        return f"{lead}{at % 12 or 12}:{minute:02d}{'pm' if at >= 12 else 'am'}"

    return _FROM_THE_HOUR_RE.sub(on_the_clock, text)


def _clean(text: str) -> str:
    text = (text or "").strip().lower().replace("’", "'")
    text = re.sub(r"[!?]+$", "", text.replace(",", " ")).strip()
    text = re.sub(r"\b(?:tmrw?|tmw)\b", "tomorrow", text)
    text = chinese_times.in_english(text) or text
    if text.endswith(".") and not re.search(r"[ap]\.m\.$", text):
        text = text[:-1]
    return re.sub(r"\s+", " ", with_clock_times(text)).strip()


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
    rel = re.match(
        r"^(half|quarter|\d{1,2})(\s+min(?:ute)?s?)?\s+(past|to)\s+(\d.*)$", clock
    )
    if rel:
        hour, _, exact = _parse_clock(rel.group(4))
        if not (exact or 1 <= hour <= 12):
            raise TimeParseError(clock)
        minutes = {"half": 30, "quarter": 15}.get(rel.group(1)) or int(rel.group(1))
        # Nobody says "at 7 to 6" for a time, unless with "minutes".
        if not 1 <= minutes <= 30 or (minutes % 5 and not rel.group(2)):
            raise TimeParseError(clock)
        if rel.group(3) == "to":
            minutes = -minutes
        hour, minute = divmod((hour * 60 + minutes) % 1440, 60)
        return hour if exact else hour or 12, minute, exact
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


def _find_date(
    day: int, month: Optional[int], year: Optional[int], today: date
) -> date:
    """The given date, or the next one if the month or year is missing."""
    if year is not None and month is not None:
        try:
            return date(year, month, day)
        except ValueError:
            raise DateError("That date does not exist.") from None
    # Eight years always hold a 29 February.
    for ahead in range(8 * 12 + 1):
        years, index = divmod(today.month - 1 + ahead, 12)
        if month is not None and index + 1 != month:
            continue
        try:
            found = date(today.year + years, index + 1, day)
        except ValueError:
            continue
        if found >= today:
            return found
    raise DateError("That date does not exist.")


def _parse_date(text: str, today: date) -> Optional[date]:
    """'fri 1 january', 'the 24th', '24/12' -> the date, or None if not one."""
    text = re.sub(r"^(?:on|by)\s+", "", text)
    if not re.fullmatch(rf"{_DATE}|the\s+\d{{1,2}}", text):
        return None
    weekday = re.match(rf"(?:{_WEEKDAY}|{_SHORT_WEEKDAY})\b", text)
    rest = text[weekday.end() :] if weekday else text
    numbers = [int(n) for n in re.findall(r"\d+", rest)]
    month: Optional[int] = None
    year: Optional[int] = None
    name = re.search(rf"\b{_MONTH}", rest)
    if re.search(r"\d-\d", rest):
        year, month, day = numbers
    elif "/" in rest:
        day, month = numbers[:2]
        year = numbers[2] % 100 + 2000 if len(numbers) > 2 else None
    else:
        day = numbers[0]
        month = _MONTH_STARTS.index(name.group()[:3]) + 1 if name else None
        year = numbers[1] if len(numbers) > 1 else None
    found = _find_date(day, month, year, today)
    if weekday and not WEEKDAYS[found.weekday()].startswith(weekday.group()[:3]):
        raise DateError(
            f"{found.day} {found.strftime('%B %Y')} is a {found.strftime('%A')}, "
            f"not a {_full_weekday(weekday.group()).title()}."
        )
    return found


def _full_weekday(name: str) -> str:
    return next(day for day in WEEKDAYS if day.startswith(name[:3]))


def _day_offset(day: str, now: datetime) -> Tuple[int, Optional[str], str]:
    """(days from today, part of day, kind) where kind is today/later/weekday."""
    dated = re.fullmatch(rf"(.+?)(?:\s+(?:in\s+the\s+)?({_PART}))?", day)
    found = _parse_date(dated.group(1), now.date()) if dated else None
    if found is not None:
        offset = (found - now.date()).days
        if offset < 0:
            raise TimePassedError(f"{day} has already passed")
        return offset, dated.group(2), "later" if offset else "today"
    ahead_match = re.fullmatch(rf"in\s+({_NUM})\s*(days?|weeks?)", day)
    if ahead_match:
        days = _number(ahead_match.group(1))
        if ahead_match.group(2).startswith("week"):
            days *= 7
        if days != int(days) or days < 1:
            raise TimeParseError(day)
        return int(days), None, "later"
    if day.endswith("day after tomorrow"):
        return 2, None, "later"
    words = day.split()
    if words[-1] == "week":  # "friday next week", in weeks that start on Monday
        ahead = WEEKDAYS.index(words[-3]) - now.weekday() + 7 * (words[-2] == "next")
        if ahead < 0:
            raise TimePassedError(f"{day} has already passed")
        return ahead, None, "later" if ahead else "today"
    leads = ("on", "by", "next", "this")
    lead = words.pop(0) if words and words[0] in leads else ""
    part = words.pop() if words and words[-1] in _PART_HOURS else None
    name = " ".join(words)
    if name in ("", "today"):
        return 0, part, "today"
    if name == "tonight":
        return 0, "night", "today"
    if name == "tomorrow":
        return 1, part, "later"
    if re.fullmatch(rf"{_WEEKDAY}|{_SHORT_WEEKDAY}", name):
        ahead = (WEEKDAYS.index(_full_weekday(name)) - now.weekday()) % 7
        if lead == "next" and ahead == 0:
            ahead = 7
        return ahead, part, "weekday"
    raise TimeParseError(day)


def _daytime_hour(hour: int) -> int:
    """1 to 6 mean the afternoon, 7 to 11 the morning, 12 noon."""
    return hour + 12 if 1 <= hour <= 6 else hour


def _split_year_from_clock(day: str, now: datetime) -> Tuple[str, Optional[str]]:
    """Read "24 december 2030" as 20:30, but "24 december 2027" as the year.

    Only times on the five minutes count, and never this year or the next.
    """
    match = re.fullmatch(rf"(.*(?:{_MONTH}|\d(?:st|nd|rd|th)?))\s+(20\d{{2}})", day)
    if not match:
        return day, None
    year = int(match.group(2))
    if year % 5 or year % 100 > 59 or year in (now.year, now.year + 1):
        return day, None
    return match.group(1), match.group(2)


def _is_early_hours(hour: int, exact: bool, part: Optional[str], clock: str) -> bool:
    """Whether a time falls after the midnight that ends the evening named.

    Raises TimeParseError for one that is in neither, such as 2 in the evening.
    """
    if part == "night":
        # "1pm tonight" is a slip for 1am: no night has a 1pm.
        return hour % 12 < 5 and clock not in ("noon", "midday")
    if part == "evening":
        if not exact and hour in (1, 2, 3):
            raise TimeParseError(clock)
        return hour == 0 or (hour == 12 and not exact)
    return False


def _parse_offset(phrase: str, now: datetime) -> Optional[datetime]:
    """'5 minutes before 3pm' or '2 days before 24 december', or None if not one."""
    match = _OFFSET_RE.match(phrase)
    delta = parse_relative(match.group("amount")) if match else None
    if not match or delta is None:
        return None
    base = match.group("base")
    named = _ABSOLUTE_RE.match(base)
    if not named or not (named.group("clock") or delta % timedelta(days=1) == _ZERO):
        raise TimeParseError(phrase)
    if match.group("way") == "before":
        due = parse_when(base, now) - delta
    else:
        # At 15:05, "10 minutes after 3" is still to come.
        earlier = now - delta
        due = parse_when(base, earlier if earlier.date() == now.date() else now) + delta
    if due <= now:
        raise TimePassedError(f"{phrase} has already passed")
    return due


def _add_elapsed(now: datetime, delta: timedelta) -> datetime:
    """*delta* from *now*: real hours, but whole days keep the time of day."""
    if delta % timedelta(days=1) == _ZERO:
        return now + delta
    return datetime.fromtimestamp(now.timestamp() + delta.total_seconds())


def parse_when(text: str, now: Optional[datetime] = None) -> datetime:
    """The local datetime meant by *text*. Raises TimeParseError."""
    now = now or datetime.now()
    phrase = _clean(text)
    if not phrase:
        raise TimeParseError("no time given")

    if _ISO_RE.match(phrase):
        try:
            value = datetime.fromisoformat(re.sub(r"[t ]", "T", phrase))
        except ValueError as exc:
            raise TimeParseError(text) from exc
        return value.replace(hour=9) if len(phrase) == 10 else value

    delta = parse_relative(phrase)
    if delta is not None:
        return _add_elapsed(now, delta).replace(microsecond=0)

    offset_from = _parse_offset(phrase, now)
    if offset_from is not None:
        return offset_from

    match = _ABSOLUTE_RE.match(phrase)
    if not match:
        raise (VagueTimeError if _VAGUE_RE.search(phrase) else TimeParseError)(text)
    clock = match.group("clock")
    day = match.group("day1") or match.group("day2")
    if not clock and not day:
        raise TimeParseError(text)
    if match.group("day1") and match.group("day2"):
        raise TimeParseError(text)
    if day and not clock:
        day, clock = _split_year_from_clock(day, now)

    offset, part, kind = _day_offset(day, now) if day else (0, None, "")
    base = (now + timedelta(days=offset)).replace(second=0, microsecond=0)

    def roll(result: datetime) -> datetime:
        """Move a time that has passed to its next occurrence."""
        if result > now:
            return result
        if kind == "weekday":
            return result + timedelta(days=7)
        if kind == "today":
            raise TimePassedError(f"{text} has already passed")
        return result + timedelta(days=1)

    if not clock:
        return roll(base.replace(hour=_PART_HOURS.get(part or "", 9), minute=0))

    hour, minute, exact = _parse_clock(clock)
    if _is_early_hours(hour, exact, part, clock) or (
        clock == "midnight" and kind == "today"
    ):
        result = base.replace(hour=hour % 12, minute=minute)
        # Said at 00:30, "tonight at 2" is the night that has already begun.
        begun = kind == "today" and result > now
        return result if begun else result + timedelta(days=1)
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
                raise TimePassedError(f"{text} has already passed")
            # Both have passed: the same words tomorrow mean daytime.
            tomorrow = base + timedelta(days=1)
            return tomorrow.replace(hour=_daytime_hour(hour), minute=minute)
    return roll(base.replace(hour=hour, minute=minute))


def parse_day(
    text: str, now: Optional[datetime] = None
) -> Tuple[date, Optional[str], Optional[str]]:
    """(day, clock time, part of the day) for something due on a day.

    The last two are the words used, or None: "friday at 5pm" gives "5pm" and
    "friday morning" gives "morning". Unlike in ``parse_when``, today is still
    today when its 9:00 has passed, and "24 december 2030" is a year. Raises
    TimeParseError if *text* does not name a day.
    """
    now = now or datetime.now()
    phrase = _clean(text)
    if _ISO_RE.match(phrase):
        try:
            value = datetime.fromisoformat(re.sub(r"[t ]", "T", phrase))
        except ValueError:
            raise DateError("That date does not exist.") from None
        if value.date() < now.date():
            raise TimePassedError(f"{text} has already passed")
        return value.date(), phrase[11:] or None, None

    delta = parse_relative(phrase)
    if delta is not None:
        if delta % timedelta(days=1):
            raise TimeParseError(text)
        return (now + delta).date(), None, None

    # "fri" alone needs "by" to be read as a day.
    match = _ABSOLUTE_RE.match(phrase) or _ABSOLUTE_RE.match(f"by {phrase}")
    if not match or bool(match.group("day1")) == bool(match.group("day2")):
        raise TimeParseError(text)
    clock = match.group("clock")
    if clock:
        _parse_clock(clock)  # raises for "14 january 27"
    offset, part, _ = _day_offset(match.group("day1") or match.group("day2"), now)
    return (now + timedelta(days=offset)).date(), clock, part


def parse_snooze(text: str, now: Optional[datetime] = None) -> datetime:
    """When to show a reminder again: "10", "for an hour", "until 5pm"."""
    phrase = _clean(text)
    minutes = re.fullmatch(r"(?:for\s+)?(\d{1,3})", phrase)
    if minutes:
        phrase = f"{minutes.group(1)} minutes"
    return parse_when(re.sub(r"^(?:for|until|till?)\s+", "", phrase), now)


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
    "the",
    "day",
    "today",
    "tonight",
    "tomorrow",
    "tmr",
    "tmrw",
    "tmw",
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


def _strip_task(text: str, ends_message: bool = False) -> str:
    """The task as it was written, without the "to" or "that" that leads to it.

    A comma or dash between the task and a time after it goes too. A task that
    ends the message keeps its last mark: "call the bank now!" stays as it is.
    """
    text = _TASK_LEAD.sub("", text.lstrip(" ,;:-")).lstrip()
    if ends_message:
        return text.rstrip()
    return re.sub(r"(?:,|\s+-(?=\s|$)|\s)+$", "", text)


def _starts_time(word: str) -> bool:
    word = word.lower().strip(",")
    return word in _TIME_STARTERS or bool(
        re.match(rf"\d|(?:{_MONTH}|{_SHORT_WEEKDAY})$", word)
        or chinese_times.in_english(word)
    )


# "every 30 minutes", "each friday", "on weekdays", "daily": when something
# repeats. "every member" and "the weekly report" are not times.
_REPEAT_UNIT = (
    r"(?:hour|minute|min|second|day|night|morning|afternoon|evening|weekday|"
    rf"weekend|week|fortnight|month|year|{_WEEKDAY}|{_SHORT_WEEKDAY})s?\b(?!')"
)
_REPEAT = (
    r"\b(?:every|each)\s+(?:single\s+|other\s+|second\s+|"
    rf"(?:{_NUM})\s+)?{_REPEAT_UNIT}|"
    rf"\b(?:on\s+|at\s+)?(?:{_WEEKDAY}s|weekdays|weekends)\b(?!')|"
    r"\b(?:once|twice|\d+\s+times)\s+(?:an?|per|every|each)\s+"
    r"(?:hour|day|night|week|month|year)\b"
)
_REPEAT_ADVERB = (
    r"\b(?:hourly|daily|everyday|nightly|weekly|fortnightly|monthly|yearly|annually)\b"
)
_REPEAT_RE = re.compile(rf"{_REPEAT}|{_REPEAT_ADVERB}$|\bevery$")
_REPEAT_WORD_RE = re.compile(rf"{_REPEAT}|{_REPEAT_ADVERB}|\b(?:every|each)\b")


def find_repeat(text: str, *, any_word: bool = False) -> Optional[str]:
    """The words in *text* that ask for something to repeat, or None.

    *any_word* also counts "every", "each" and "daily" used in other ways, as
    in "email every member".
    """
    match = (_REPEAT_WORD_RE if any_word else _REPEAT_RE).search(_clean(text))
    return match.group() if match else None


# Words before a day that make it part of the task: "a table for the 24th".
_ABOUT_A_DAY = {
    "about",
    "after",
    "and",
    "before",
    "between",
    "due",
    "for",
    "from",
    "of",
    "or",
    "since",
    "till",
    "to",
    "until",
}
_LOOSE_END_RE = re.compile(
    rf"(?:\b(?:half an? hour|(?:{_NUM})\s*(?:{_UNIT}))\s+)?"
    r"\b(?:before|(?<!look\s)(?<!looking\s)after|until|till|between|since)$|"
    r"(?:\b(?:between|from)\s+)?\b\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm)?\s+(?:and|or|to)$"
)
_LATER_DAY = (
    rf"{_DATE}|{_WEEKDAY}|(?<=on\s){_SHORT_WEEKDAY}|(?:the\s+day\s+after\s+)?tomorrow|"
    r"next\s+(?:week|weekend|month|year)"
)
_LAST_DAY_RE = re.compile(rf"\b(?:(?:on|this|next)\s+)?(?:{_LATER_DAY})$")
# Any sign of a day, whether or not this module can work out which one it is.
_ANY_DAY_RE = re.compile(
    rf"\b(?:{_LATER_DAY}|today|tonight|{_ORDINAL}|"
    r"(?:this|next)\s+(?:week|weekend|month|year|morning|afternoon|evening)|"
    r"(?:at|on|over)\s+the\s+weekend|of\s+the\s+(?:week|month|year)|"
    r"in\s+the\s+(?:morning|afternoon|evening)|"
    r"(?:in|after|within)\s+(?:an?\s+)?\w+\s+(?:days|weeks|months|years)|"
    r"(?:in|after|within)\s+an?\s+(?:day|week|month|year)|"
    r"(?:days?|weeks?|months?|years?)\s+(?:from|before|after|later)|"
    r"(?:night|evening|morning)\s+(?:before|after)|"
    r"on\s+\d{1,2}[.-]\d{1,2}|"
    r"january|february|april|june|july|august|september|october|november|december|"
    rf"(?:in|of)\s+{_MONTH}|"
    r"the\s+(?:first|second|third|fourth|fifth|last)(?=\s+of\b|$)|"
    r"(?:christmas|new\s+year'?s?)\s+(?:day|eve)|boxing\s+day|"
    r"valentine'?s\s+day|easter\s+(?:sunday|monday)|"
    r"(?:on|at)\s+(?:christmas|easter|halloween|new\s+year)|"
    r"on\s+(?:my|his|her|their|\w+'s)\s+birthday)\b(?!')"
    rf"|\b(?:weeks?|fortnight|day\s+after|(?<!the\s){_SHORT_WEEKDAY})$"
)


def find_last_day(text: str) -> Optional[str]:
    """The day *text* ends with ("pay rent on 1 january"), or None.

    None too if the day belongs to the task, as in "book a table for friday".
    """
    cleaned = _clean(text)
    match = _LAST_DAY_RE.search(cleaned)
    if not match:
        return None
    before = cleaned[: match.start()].split()
    return None if before and before[-1] in _ABOUT_A_DAY else match.group()


_ANY_TIME_RE = re.compile(
    r"\b\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm)\b|\b\d{1,2}:\d{2}\b|\bo'clock\b"
    r"|\b(?:at|by|until|till|around)\s+\d"
    r"|\b(?:noon|midday|midnight|morning|afternoon|evening|tonight|later|soon)\b"
    rf"|\b(?:in|within|after)\s+(?:half an? hour|(?:{_NUM})\s*(?:{_UNIT}))\b"
)


def mentions_time(text: str) -> bool:
    """Whether *text* holds any sign of a day, a time or a repeat."""
    cleaned = _clean(text)
    return bool(
        _ANY_DAY_RE.search(cleaned)
        or _ANY_TIME_RE.search(cleaned)
        or find_repeat(cleaned, any_word=True)
        or find_loose_end(cleaned)
        or chinese_times.mentions_time(cleaned)
    )


def time_parts(phrase: str) -> Tuple[bool, bool]:
    """(names a day, names a clock time) for a phrase ``parse_when`` accepts.

    Both are true for "in 20 minutes", which needs nothing more.
    """
    cleaned = _clean(phrase)
    offset = _OFFSET_RE.match(cleaned)
    if offset:
        cleaned = offset.group("base")
    match = _ABSOLUTE_RE.match(cleaned)
    if not match:
        return True, True
    day = match.group("day1") or match.group("day2")
    return bool(day), bool(match.group("clock"))


# At the start of what follows "remind me", where a span has no place.
_HOUR_FIRST_RE = re.compile(
    r"(?=\d|five|ten|twenty)" + _FROM_THE_HOUR_RE.pattern, re.IGNORECASE
)


def _request_words(text: str) -> list[str]:
    """What follows "remind me" in *text*, or nothing if it is no request."""
    match = _REQUEST_RE.match((text or "").strip())
    if not match:
        return []
    rest = match.group("rest")
    if _HOUR_FIRST_RE.match(rest):
        rest = f"at {rest}"  # "remind me 10 to 6 to call mum"
    return rest.split()


# Said to Jarvis at the very end of a request. After a time these words cannot
# belong to the task; after the task they may ("write thank you"), so they stay.
_POLITE_END_RE = re.compile(
    r"(?:,?\s+(?:please|pls|thanks|thank\s+you|cheers|jarvis|koi)[.!?]*)+$",
    re.IGNORECASE,
)


def _polite_from(words: list[str]) -> int:
    """The index in *words* where a closing "please" or "thanks" starts."""
    text = " ".join(words)
    tail = _POLITE_END_RE.search(text)
    return len(text[: tail.start()].split()) if tail else len(words)


def _before_polite_end(words: list[str]) -> list[str]:
    """*words* without a closing "please" and the mark that ends the message."""
    kept = words[: _polite_from(words)]
    while kept:
        last = kept[-1].rstrip(".,!?")
        if last:
            return [*kept[:-1], last]
        kept = kept[:-1]
    return kept


_HOUR_NEXT_RE = re.compile(
    r"\d{1,2}(?:[:.]\d{2})?(?:\s*min(?:ute)?s?)? to \d{1,2}(?:[:.]\d{2})?"
    r"(?:am|pm|a\.m\.?|p\.m\.?)?[.,:!?]?"
    r"|\S*\d(?:am|pm) to \d{1,2}(?:[:.]\d{2}|am|pm)[.,:!?]?",
    re.IGNORECASE,
)


def _runs_on_to_an_hour(words: list[str]) -> bool:
    """Whether *words* read like "10 to 6": ten minutes to six, or a span."""
    return bool(_HOUR_NEXT_RE.fullmatch(" ".join(words)))


def _time_first(words: list[str], now: datetime) -> Optional[int]:
    """How many words of "at 6 to call mum" are the time, or None."""
    if not words or not _starts_time(words[0]):
        return None
    for j in range(1, len(words)):
        if words[j].lower() not in ("to", "that", "about"):
            continue
        if _runs_on_to_an_hour(words[j - 1 : j + 2]):
            continue  # "at 10 to 6 to call mum" is not "6 to call mum" at ten.
        try:
            parse_when(" ".join(words[:j]), now)
        except (DateError, TimePassedError):
            raise
        except TimeParseError:
            continue
        return j
    return None


def _time_last(words: list[str], now: datetime) -> Optional[int]:
    """Where the time starts in "call mum at 6": the longest ending that parses."""
    for i in range(1, len(words)):
        phrase = " ".join(words[i:])
        if not _starts_time(words[i]) and not _OFFSET_RE.match(_clean(phrase)):
            continue
        # "buy 2", "finish 3rd" and "read chapter 3/4 at 5" are not dates.
        if re.fullmatch(
            r"(?:the\s+)?\d{1,2}(?:st|nd|rd|th)?", phrase, re.IGNORECASE
        ) or re.match(r"\d{1,2}/\d", phrase):
            continue
        try:
            parse_when(phrase, now)
        except (DateError, TimePassedError):
            raise
        except TimeParseError:
            continue
        return i
    return None


def find_loose_end(text: str) -> Optional[str]:
    """The end of a task that belongs to its time, or None.

    For "join the call 5 minutes before" that is "5 minutes before".
    """
    match = _LOOSE_END_RE.search(_clean(text))
    return match.group() if match else None


def split_reminder_request(
    text: str, now: Optional[datetime] = None
) -> Optional[Tuple[str, datetime, str]]:
    """(task, due time, time phrase) for 'remind me to X at T', else None.

    The task is in the user's own words, capitals and marks included.

    Handles the time at the end ("remind me to call mum at 6pm"), right after
    "remind me" ("remind me in 10 minutes to check the oven"), or split between
    the two ("remind me tomorrow to call mum at 6pm").

    None also when the rest of the request still holds a repeat or a day, since
    the time found is then not the whole of what the user said. A request that
    speaks of a time in Chinese is left to the model: the words beside it that
    change it ("call mum at 3pm 聽日", 開會前 十分鐘) are not all known here.
    """
    if chinese_times.mentions_time(text) or chinese_times.mentions_day(text):
        return None
    now = now or datetime.now()
    words = _request_words(text)
    if len(words) < 2 or find_repeat(" ".join(words), any_word=True):
        return None
    if words[0].lower() == "for":
        words = words[1:]  # "set a reminder for the 24th at 6pm to call mum"
    try:
        first = _time_first(words, now)
        # Without "to", so that it cannot be read as part of the time.
        task_words = words[first + 1 :] if first else words
        if first:
            phrase = " ".join(words[:first])
        # A time can only end the request before "please", never after it.
        ending_words = _before_polite_end(task_words)
        last = _time_last(ending_words, now)
    except TimeParseError:
        return None  # a date that is over or wrong: the tool says which

    # Whether the task is the last thing said, so that all of its end is kept.
    ends_message = True
    if first:
        has_day, has_clock = time_parts(phrase)
        if has_day and not has_clock and last is not None:
            ending = " ".join(ending_words[last:])
            if not time_parts(ending)[0]:
                if ending.lower().startswith("at "):
                    phrase, task_words = f"{phrase} {ending}", ending_words[:last]
                    ends_message = False
                elif not ending.lower().startswith(("for ", "by ")):
                    return None
        elif not has_day and _ANY_DAY_RE.search(_clean(" ".join(task_words))):
            return None
    elif last is not None:
        phrase = " ".join(ending_words[last:])
        task_words = ending_words[:last]
        ends_message = False
        rest = _clean(" ".join(task_words))
        # "eat after 5pm", "call between 3 and 4pm", "10 minutes before the train
        # at 5": the time found is not when to remind them.
        if rest.rpartition(" ")[2] in _ABOUT_A_DAY or _OFFSET_IN_TEXT_RE.search(rest):
            return None
        # "book a table for 7pm", but not "set a reminder to call mum for 7pm".
        if phrase.lower().startswith("for ") and (
            time_parts(phrase)[0] or re.search(r"\bremind me\b", text, re.IGNORECASE)
        ):
            return None
        soon = parse_relative(_clean(phrase))
        if soon is None or soon >= timedelta(days=1):
            if _ANY_DAY_RE.search(rest):
                return None
    else:
        return None
    task = _strip_task(" ".join(task_words), ends_message)
    plain = task.lower().rstrip(".!?")
    if not plain or plain in _TIME_STARTERS | {"to", "that", "about", "again"}:
        return None  # "remind me on friday" does not say what of
    try:
        return task, parse_when(phrase, now), phrase
    except TimeParseError:
        return None


def describe_due(due: datetime, now: Optional[datetime] = None) -> str:
    """'16:30 today', '09:00 tomorrow' or '09:00 on Monday 1 December'.

    The year is added when it is not this one.
    """
    now = now or datetime.now()
    clock = due.strftime("%H:%M")
    days = (due.date() - now.date()).days
    if days == 0:
        return f"{clock} today"
    if days == 1:
        return f"{clock} tomorrow"
    if 1 < days < 7:
        return f"{clock} on {due.strftime('%A')}"
    month = due.strftime("%B" if due.year == now.year else "%B %Y")
    return f"{clock} on {due.strftime('%A')} {due.day} {month}"


__all__ = [
    "DateError",
    "TimeParseError",
    "TimePassedError",
    "VagueTimeError",
    "describe_due",
    "find_last_day",
    "find_loose_end",
    "find_repeat",
    "mentions_time",
    "parse_day",
    "parse_relative",
    "parse_snooze",
    "parse_when",
    "split_reminder_request",
    "time_parts",
    "with_clock_times",
]
