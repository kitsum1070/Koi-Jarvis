"""Times in Chinese, written the way :mod:`openjarvis.reminders.timeparse` reads.

聽朝八點半 is "tomorrow at 8:30am", 二十分鐘後 is "in 20 minutes" and
逢星期一朝早九點 is "every monday at 9am". ``in_english`` turns the words around
and nothing more: which day that is, whether it has passed and how it repeats is
worked out in one place, for both languages.

Cantonese and Mandarin are read, in Traditional and Simplified characters and
with Chinese or ordinary digits. A phrase is understood completely or left as it
is, and the reader of English then refuses it: 五六點, 陣間 and 八點十, which is
ten past eight to some and ten to nine to others.
"""

from __future__ import annotations

import re
from typing import Optional

from openjarvis.core.chinese import has_chinese

_FOLD = str.maketrans(
    "點時鐘鍾後個號禮週兩過這晝聽約隔閒嚟〇：頭黃",
    "点时钟钟后个号礼周两过这昼听约隔闲来零:头黄",
)


def fold(text: str) -> str:
    """*text* with the characters that times are written with in Simplified."""
    return text.translate(_FOLD)


# ----------------------------------------------------------------------------
# The words. The patterns hold no groups, so that others can build on them.
# ----------------------------------------------------------------------------

ONES = "一二两三四五六七八九"
# One number, so that 星期五三點 is three o'clock on a Friday.
NUMBER = rf"(?:\d{{1,2}}|[{ONES}]?十[{ONES}]?|[廿零][{ONES}]?|[{ONES}])"
_DIGITS = {c: n for n, c in enumerate("零一二三四五六七八九")} | {"两": 2}

CLOCK = (
    r"(?:\d{1,2}[:.]\d{2}\s*(?:am|pm)?|\d{1,2}\s*(?:am|pm)"
    rf"|{NUMBER}\s*(?:点|时)(?:钟|正|整|半|[一三]刻|{NUMBER}个字|{NUMBER}分?)?)"
)
_AN_HOUR = r"(?:小时|个钟头?|钟头|粒钟)"
SPAN = (
    rf"(?:(?:{NUMBER}|半)\s*{_AN_HOUR}半?(?:{NUMBER}分钟?)?"
    rf"|(?:{NUMBER}|(?<![{ONES}十\d]))\s*(?:个半(?:小时|钟头?)|粒半钟)"
    rf"|(?:\d{{3}}|{NUMBER})\s*分钟?|{NUMBER}\s*个字|[一三]刻钟)"
)
_WEEK = r"(?:星期|礼拜|周)"
_WEEKDAYS = "一二三四五六日天"
_ONE_DAY = {
    "今日": "today",
    "今天": "today",
    "今晚": "today night",
    "今夜": "today night",
    "今朝": "today morning",
    "今早": "today morning",
    "听日": "tomorrow",
    "明日": "tomorrow",
    "明天": "tomorrow",
    "听朝": "tomorrow morning",
    "明早": "tomorrow morning",
    "明朝": "tomorrow morning",
    "听晚": "tomorrow night",
    "明晚": "tomorrow night",
    "大后日": "in 3 days",
    "大后天": "in 3 days",
    "后日": "the day after tomorrow",
    "后天": "the day after tomorrow",
    "后朝": "the day after tomorrow morning",
    "后晚": "the day after tomorrow night",
}
_PARTS = {
    "morning": "朝头早 朝早 早上 早晨 上午 上昼 清晨 朝 早",
    "noon": "中午 正午",
    "afternoon": "下午 下昼 晏昼",
    "evening": "傍晚 黄昏",
    "night": "夜晚 晚上 晚 夜",
    # After midnight, on the day that is named.
    "small hours": "凌晨",
}
_PART_OF = {word: part for part, words in _PARTS.items() for word in words.split()}
PART = f"(?:{'|'.join(_PART_OF)})"
# Without 日 or 號 the number has to end there: 1月110點 may be the 1st or the 11th.
_DATE = (
    rf"(?:(?:20\d\d年)?{NUMBER}月{NUMBER}"
    rf"(?:[日号]|(?<=\d)(?!\d)|(?<!\d)(?![{ONES}十廿零]))"
    rf"(?:[(（]?{_WEEK}[{_WEEKDAYS}][)）]?)?|{NUMBER}号)"
)
_AFTER = r"(?:之后|以后|后)"
_AHEAD = rf"{NUMBER}(?:日|天|个?{_WEEK}){_AFTER}"
_ONE_WEEKDAY = rf"(?:下个?|今个|呢个|这个?|本)?{_WEEK}[{_WEEKDAYS}]"
DAY = rf"(?:{'|'.join(_ONE_DAY)}|{_ONE_WEEKDAY}|{_DATE}|{_AHEAD})"
_EVERY_DAY = {
    "每一?[日天]|日日|天天": "every day",
    "每一?晚|晚晚": "every day night",
    "每一?[朝早]|朝朝": "every day morning",
    r"(?:每个?|逢)?(?:平日|闲日|工作日)": "every weekday",
    rf"(?:每个?|逢){_WEEK}末": "every weekend",
}
_AND = rf"(?:[、,/和及与同]|同埋|以及)?(?:(?:逢|每个?)?{_WEEK})?"
# 逢星期一, 每個禮拜二四, 逢星期一同星期四. Several days need no 每: 星期一至五.
REPEAT = (
    rf"(?:{'|'.join(_EVERY_DAY)}"
    rf"|(?:逢|每个?|逢每个?){_WEEK}[{_WEEKDAYS}](?:{_AND}[{_WEEKDAYS}])*"
    rf"|(?:逢|每个?|逢每个?)?{_WEEK}[{_WEEKDAYS}][至到-]{_WEEK}?[{_WEEKDAYS}])"
)

_PHRASE_RE = re.compile(
    r"(?:喺|在|于|就|大约|大概|约|差唔多)*"
    rf"(?:(?P<repeat>{REPEAT})|(?P<day>{DAY}))?的?(?P<part>{PART})?"
    rf"(?P<clock>{CLOCK})?(?:左右|度)?(?:[啦喇啊呀吖])*"
)
_SPAN_RE = re.compile(rf"(?:再?过)?{SPAN}{_AFTER}?(?:左右)?[啦喇啊呀吖]*")
_CLOCK_RE = re.compile(
    r"(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?(?P<half>am|pm)?"
    rf"|(?P<zh>{NUMBER})[点时](?:[钟正整]|(?P<to>半|[一三]刻)"
    rf"|(?P<fives>{NUMBER})个字|(?P<minutes>{NUMBER})分|(?P<rest>{NUMBER}))?"
)
_BEFORE_RE = re.compile(r"(?P<time>.+?)(?:之前|以前|前)")
# English words that may stand before the Chinese ones: "by 星期五".
_LEAD_RE = re.compile(
    r"(?P<lead>at|on|around|about|by|for|until|till?|before|after)\s+"
)

_NAMES = "monday tuesday wednesday thursday friday saturday sunday".split()
_MONTHS = (
    "january february march april may june july august september october november "
    "december"
).split()
# The hours that belong to a part of the day, and when it starts if no hour is said.
_HOURS = {
    "morning": (range(1, 12), "9am"),
    "noon": (range(11, 15), "noon"),
    "afternoon": (range(12, 20), "3pm"),
    "evening": (range(16, 22), "6pm"),
    "night": (range(17, 24), "8pm"),
    "small hours": (range(0, 7), ""),
}


def number(text: str) -> int:
    """The number in *text*: 12, 十二, 廿四 or 零五. -1 if it is none."""
    if text.isdecimal():
        return int(text)
    if text[0] == "零":
        return _DIGITS.get(text[-1], 0)
    if text[0] == "廿":
        return 20 + _DIGITS.get(text[1:], 0)
    if "十" not in text:
        return _DIGITS.get(text, -1)
    tens, _, ones = text.partition("十")
    return (_DIGITS.get(tens, 1) if tens else 1) * 10 + _DIGITS.get(ones, 0)


# ----------------------------------------------------------------------------
# Reading
# ----------------------------------------------------------------------------


def _weekday(text: str) -> str:
    return _NAMES[min(_WEEKDAYS.index(text[-1]), 6)]


def _read_repeat(words: str) -> str:
    for pattern, meaning in _EVERY_DAY.items():
        if re.fullmatch(pattern, words):
            return meaning
    days = [_weekday(d) for d in re.findall(rf"[{_WEEKDAYS}]", words)]
    return "every " + (" to " if re.search("[至到-]", words) else " and ").join(days)


def _read_day(words: str) -> str:
    """The day in English, with "morning" or "night" after it if *words* say so."""
    if words in _ONE_DAY:
        return _ONE_DAY[words]
    if ahead := re.fullmatch(rf"({NUMBER})(日|天|个?{_WEEK}){_AFTER}", words):
        unit = "days" if ahead[2] in "日天" else "weeks"
        return f"in {number(ahead[1])} {unit}"
    if re.fullmatch(_ONE_WEEKDAY, words):
        which = {"下": " next week"}.get(words[0], " this week")
        return _weekday(words) + ("" if re.match(_WEEK, words) else which)
    if alone := re.fullmatch(rf"({NUMBER})号", words):
        return f"the {number(alone[1])}th"
    date = re.match(rf"(?:(20\d\d)年)?({NUMBER})月({NUMBER})", words)
    name = re.search(rf"{_WEEK}([{_WEEKDAYS}])", words)
    if not date or not 1 <= number(date[2]) <= 12:
        return ""
    day = f"{number(date[3])} {_MONTHS[number(date[2]) - 1]} {date[1] or ''}"
    return f"{_weekday(name[1])} {day}" if name else day.strip()


def _read_clock(words: str) -> Optional[tuple[int, int, bool]]:
    """(hour, minute, exact), or None. Not exact is an hour with no am or pm."""
    clock = _CLOCK_RE.fullmatch(words)
    if clock is None:
        return None
    if clock["h"]:
        hour, minute = int(clock["h"]), int(clock["m"] or 0)
        if clock["half"]:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if clock["half"] == "pm" else 0)
            return (hour, minute, True) if minute < 60 else None
        exact = clock["h"][0] == "0"
    else:
        hour, exact = number(clock["zh"]), False
        if clock["to"]:
            minute = {"半": 30, "一刻": 15, "三刻": 45}[clock["to"]]
        elif clock["fives"]:
            minute = 5 * number(clock["fives"])
        elif clock["rest"]:
            minute = number(clock["rest"])
            if re.fullmatch(rf"[{ONES}]", clock["rest"]):
                minute *= 5  # 八點三: the long hand is on the 3.
            elif minute in (10, 11) and not clock["rest"].isdecimal():
                return None
            elif len(clock["rest"]) == 1:
                return None
        else:
            minute = number(clock["minutes"] or "零")
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return None
    return hour, minute, exact or hour == 0 or hour > 12


def _told(hour: int, minute: int) -> str:
    return f"{hour % 12 or 12}:{minute:02d}{'pm' if hour >= 12 else 'am'}"


def _read_time(day: str, part: str, clock: str) -> Optional[str]:
    """*day* with the time in English, or None if the words do not go together."""
    at = f"{day} at " if day else ""
    if not clock:
        start = _HOURS[part][1] if part else ""
        if not part:
            return day
        # 下晝 alone may be any day.
        return f"{at}{start}" if start and (day or part == "noon") else None
    read = _read_clock(clock)
    if read is None:
        return None
    hour, minute, exact = read
    if not part:
        return f"{at}{_told(hour, minute) if exact else f'{hour}:{minute:02d}'}"
    if part == "night" and (hour in (0, 12) or hour < 5):
        # 今晚十二點 is after the midnight that ends the evening.
        if exact and hour == 12:
            return None
        if not day:
            return _told(hour % 12, minute)
        night = {"today": "tonight", "every day": "every night"}.get(
            day, f"{day} night"
        )
        if day.startswith(("in ", "the day ")) or day.endswith(" week"):
            return None
        return f"{night} at {hour % 12 or 12}:{minute:02d}"
    hours = _HOURS[part][0]
    fits = [h for h in ({hour} if exact else {hour % 12, hour % 12 + 12}) if h in hours]
    return f"{at}{_told(fits[0], minute)}" if len(fits) == 1 else None


def _read_span(words: str) -> str:
    """How long 一個半鐘 is: "in 90 minutes"."""
    words = re.sub(rf"^(?:再?过)|{_AFTER}.*$", "", words)
    found = re.match(rf"\d{{3}}|{NUMBER}|半", words)
    count = found[0] if found else "一"  # 個半鐘
    rest = words[len(count) :] if found else words
    if "刻" in words:
        return f"in {15 * number(count)} minutes"
    if rest.startswith("个字"):
        return f"in {5 * number(count)} minutes"
    if rest.startswith("分"):
        return f"in {number(count)} minutes"
    minutes = 30 if count == "半" else 60 * number(count)
    if "半" in rest:
        minutes += 30
    if more := re.search(rf"({NUMBER})分钟?$", rest):
        minutes += number(more[1])
    return f"in {minutes} minutes"


_MENTION_RE = re.compile(
    rf"{REPEAT}|{DAY}|{CLOCK}|{SPAN}|"
    # Not 早餐 and 晚飯.
    + "|".join(word for word in _PART_OF if len(word) > 1)
)
# 多一點 and 一點都唔好食: a little, and not one o'clock.
_A_LITTLE_RE = re.compile(r"[多少早快慢大小好有]一点|一点[都也儿]")
_DAY_RE = re.compile(rf"{REPEAT}|{DAY}|每|逢")


# Spaces and commas are taken out before a phrase is read, and these would then
# read as another number: 2,3個鐘 is two or three hours, and not 23.
_TWO_NUMBERS_RE = re.compile(
    rf"\d[\s,，]+\d|[十廿][\s,，]+[{ONES}十]|(?<![期拜周])[{ONES}][\s,，]+十"
)
_DATE_THEN_HOUR_RE = re.compile(rf"(月\s*{NUMBER})[\s,，]+(?={NUMBER}\s*[点时:])")


def mentions_time(text: str) -> bool:
    """Whether *text* may speak of a day or a time in Chinese."""
    found = _MENTION_RE.finditer(_A_LITTLE_RE.sub(" ", fold(text)))
    return any(has_chinese(time[0]) for time in found)  # Not the 5pm beside 買牛奶.


def mentions_day(text: str) -> bool:
    """Whether *text* may speak of a day, or of a repeat, in Chinese."""
    return has_chinese(text) and bool(_DAY_RE.search(fold(text)))


def in_english(text: str) -> Optional[str]:
    """The Chinese time in *text* in English, or None if it is not only a time."""
    if not has_chinese(text):
        return None
    lead = _LEAD_RE.match(text.lower())
    words = fold(text.lower()[lead.end() if lead else 0 :])
    words = _DATE_THEN_HOUR_RE.sub(r"\1号", words)
    if _TWO_NUMBERS_RE.search(words):
        return None
    words = re.sub(r"[\s，]+", "", words).strip("。！？!?,")
    if before := _BEFORE_RE.fullmatch(words):
        # More than one time fits, which the reader says.
        inner = in_english(before["time"])
        return f"before {inner}" if inner and not inner.startswith("in ") else None
    if _SPAN_RE.fullmatch(words):
        # 十分 alone is "very".
        return _read_span(words) if re.search("[钟时字后过]", words) else None
    phrase = _PHRASE_RE.fullmatch(words)
    if phrase is None or not any(phrase[n] for n in ("repeat", "day", "part", "clock")):
        return None
    if phrase["day"] in ("大后日", "大后天") and not (
        phrase["part"] or phrase["clock"]
    ):
        return "in 3 days at 9am"  # As 後日 is, and not at this time of day.
    day = _read_day(phrase["day"]) if phrase["day"] else ""
    if phrase["day"] and not day:
        return None
    if phrase["repeat"]:
        day = _read_repeat(phrase["repeat"])
    part = _PART_OF.get(phrase["part"] or "", "")
    if own := re.fullmatch(r"(.+) (morning|night)", day):
        if part and part != own[2]:
            return None
        day, part = own[1], own[2]
    read = _read_time(day, part, phrase["clock"] or "")
    if read and lead and lead["lead"] not in ("at", "on", "around", "about"):
        return f"{lead['lead']} {read}"
    return read


__all__ = [
    "CLOCK",
    "DAY",
    "NUMBER",
    "ONES",
    "PART",
    "REPEAT",
    "SPAN",
    "fold",
    "in_english",
    "mentions_day",
    "mentions_time",
    "number",
]
