"""Answers to "what time is it" and "what's the date", without the model.

The model gets the time too, at the end of the message it answers (see
``SystemPromptBuilder.time_note``), for "how long until 11pm" and the like.
"""

from __future__ import annotations

import re
from datetime import datetime
from functools import lru_cache
from typing import Optional
from zoneinfo import ZoneInfo, available_timezones

from openjarvis.agents import chinese_phrases
from openjarvis.core.chinese import has_chinese

_REGIONS = {
    "Africa",
    "America",
    "Asia",
    "Atlantic",
    "Australia",
    "Europe",
    "Indian",
    "Pacific",
}
# Old Australian names that are also ordinary words.
_NOT_PLACES = {"north", "south", "west", "act", "nsw", "lhi", "center"}

# Places the time zone database does not name. A country is here only when all
# of it has one time.
_PLACES = {
    "Europe/London": "uk|the uk|united kingdom|britain|england|scotland|wales|"
    "northern ireland|manchester|birmingham|edinburgh|glasgow|norwich|cambridge|"
    "oxford|bristol|leeds|liverpool|cardiff",
    "Europe/Dublin": "ireland",
    "Europe/Paris": "france|lyon|nice|marseille",
    "Europe/Berlin": "germany|munich|frankfurt|hamburg|cologne",
    "Europe/Rome": "italy|milan|florence|venice|naples",
    "Europe/Madrid": "barcelona|seville|valencia",
    "Europe/Amsterdam": "netherlands|the netherlands|holland|rotterdam",
    "Europe/Zurich": "switzerland|geneva",
    "Europe/Brussels": "belgium",
    "Europe/Vienna": "austria",
    "Europe/Stockholm": "sweden",
    "Europe/Oslo": "norway",
    "Europe/Copenhagen": "denmark",
    "Europe/Helsinki": "finland",
    "Europe/Warsaw": "poland|krakow",
    "Europe/Prague": "czechia|czech republic",
    "Europe/Athens": "greece",
    "Europe/Istanbul": "turkey",
    "Asia/Hong_Kong": "hk",
    "Asia/Shanghai": "china|mainland china|beijing|shenzhen|guangzhou|chengdu|"
    "hangzhou|wuhan|nanjing",
    "Asia/Macau": "macao",
    "Asia/Taipei": "taiwan|kaohsiung",
    "Asia/Tokyo": "japan|osaka|kyoto|sapporo|fukuoka|okinawa",
    "Asia/Seoul": "korea|south korea|busan",
    "Asia/Kolkata": "india|mumbai|delhi|new delhi|bangalore|bengaluru|chennai",
    "Asia/Bangkok": "thailand|phuket|chiang mai",
    "Asia/Manila": "philippines|the philippines",
    "Asia/Kuala_Lumpur": "malaysia|penang",
    "Asia/Ho_Chi_Minh": "vietnam|hanoi|saigon",
    "Asia/Dubai": "uae|the uae|abu dhabi",
    "Asia/Jerusalem": "israel|tel aviv",
    "Asia/Riyadh": "saudi arabia",
    "Africa/Cairo": "egypt",
    "Africa/Johannesburg": "south africa|cape town",
    "Pacific/Auckland": "wellington|christchurch|queenstown",
    "Australia/Sydney": "canberra",
    "Australia/Brisbane": "gold coast",
    "America/New_York": "nyc|new york city|boston|washington|washington dc|miami|"
    "philadelphia|atlanta|orlando|east coast",
    "America/Chicago": "houston|dallas|austin|new orleans",
    "America/Denver": "salt lake city",
    "America/Los_Angeles": "la|san francisco|seattle|san diego|las vegas|"
    "portland|california|west coast",
    "America/Toronto": "ottawa|montreal",
    "America/Edmonton": "calgary|banff",
    "Pacific/Honolulu": "hawaii",
}
_CHINESE_PLACES = {
    "Asia/Hong_Kong": "香港",
    "Asia/Macau": "澳门",
    "Asia/Shanghai": "中国|北京|上海|深圳|广州|大陆|内地",
    "Asia/Taipei": "台湾|台北|高雄|台中",
    "Asia/Tokyo": "日本|东京|大阪|京都|北海道|冲绳|福冈",
    "Asia/Seoul": "韩国|首尔|釜山",
    "Asia/Singapore": "新加坡|星加坡",
    "Asia/Kuala_Lumpur": "马来西亚|大马|吉隆坡",
    "Asia/Bangkok": "泰国|曼谷",
    "Asia/Dubai": "杜拜|迪拜",
    "Europe/London": "英国|伦敦|曼城|曼彻斯特",
    "Europe/Paris": "法国|巴黎",
    "Europe/Berlin": "德国|柏林",
    "Europe/Rome": "意大利|罗马|米兰",
    "Europe/Madrid": "马德里|巴塞罗那",
    "Australia/Sydney": "悉尼|雪梨",
    "Australia/Melbourne": "墨尔本",
    "Pacific/Auckland": "奥克兰",
    "America/New_York": "纽约|波士顿|华盛顿",
    "America/Los_Angeles": "洛杉矶|三藩市|旧金山|西雅图",
    "America/Toronto": "多伦多",
    "America/Vancouver": "温哥华",
}

_TIME = re.compile(
    r"^(?:(?:do\s+you\s+know\s+|tell\s+me\s+)?(?:what|wat)(?:'?s|\s+is)?\s+"
    r"(?:the\s+)?(?:current\s+|local\s+)?time(?:\s+is\s+it|\s+it\s+is|\s+is)?"
    r"|(?:have\s+you\s+got|do\s+you\s+have)\s+the\s+time|(?:the\s+)?(?:current\s+)?time)"
    r"(?:\s+(?:right\s+)?now|\s+currently|\s+at\s+the\s+moment)?"
    r"(?:\s+(?:in|over\s+in)\s+(?P<place>[a-z][a-z .'-]{1,30}?))?"
    r"(?:\s+(?:right\s+)?now|\s+right|\s+currently|\s+at\s+the\s+moment)?$"
)
_DATE = re.compile(
    r"^(?:tell\s+me\s+)?(?:what|which|wat)(?:'?s|\s+is)?\s+"
    r"(?:(?:the\s+|today'?s\s+)(?:date|day)(?:\s+(?:is\s+it\s+)?today)?"
    r"|(?:date|day)(?:\s+of\s+the\s+week)?\s+(?:is\s+it|is\s+today|it\s+is|is\s+this)"
    r"(?:\s+today)?)$"
    r"|^(?:today'?s\s+date|what'?s\s+today)$"
)
_DAYS = "一二三四五六日"


def _date(when: datetime) -> str:
    return f"{when:%A} {when.day} {when:%B %Y}"


@lru_cache(maxsize=1)
def _zones() -> dict[str, str]:
    """Time zones by the name of a place, in lower case."""
    zones: dict[str, str] = {}
    for zone in sorted(available_timezones()):
        region, _, city = zone.partition("/")
        if region in _REGIONS and city:
            name = city.rsplit("/", 1)[-1].replace("_", " ").lower()
            if name not in _NOT_PLACES:
                zones.setdefault(name, zone)
    for table in (_PLACES, _CHINESE_PLACES):
        for zone, names in table.items():
            zones.update(dict.fromkeys(names.split("|"), zone))
    return zones


def _difference(there: datetime, here: datetime) -> str:
    """ "8 hours ahead of you", or "the same time as here"."""
    minutes = int(
        (
            (there.utcoffset() or there - there) - (here.utcoffset() or here - here)
        ).total_seconds()
        // 60
    )
    if not minutes:
        return "the same time as here"
    hours, rest = divmod(abs(minutes), 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if rest:
        parts.append(f"{rest} minutes")
    return f"{' and '.join(parts)} {'ahead of' if minutes > 0 else 'behind'} you"


def _in_chinese(text: str, now: datetime) -> Optional[str]:
    asked = chinese_phrases.match_time_question(text)
    if asked is None:
        return None
    kind, place = asked
    if place:
        zone = _zones().get(place)
        if zone is None:
            return None
        now = now.astimezone(ZoneInfo(zone))
    day = f"{now.month}月{now.day}日星期{_DAYS[now.weekday()]}"
    if kind == "date":
        return f"{now.year}年{day}。"
    return f"{now:%H:%M}，{day}。"


def match_time_question(text: str, now: Optional[datetime] = None) -> Optional[str]:
    """The answer to a message that only asks for the time or date, or None.

    Also None for a place that is not known, or that has several time zones, so
    the model answers those.
    """
    if not text or len(text) > 80 or "\n" in text.strip():
        return None
    now = now or datetime.now().astimezone()
    if has_chinese(text):
        return _in_chinese(text, now)

    from openjarvis.agents.quick_commands import normalise

    phrase = normalise(text)
    if _DATE.match(phrase):
        return f"It's {_date(now)}."
    asked = _TIME.match(phrase)
    if asked is None:
        return None
    place = asked.group("place")
    if not place:
        return f"It's {now:%H:%M}."
    zone = _zones().get(place.strip().removeprefix("the "))
    if zone is None:
        return None
    there = now.astimezone(ZoneInfo(zone))
    named = _original_words(text, place)
    day = "" if there.date() == now.date() else f" on {there:%A}"
    return f"It's {there:%H:%M}{day} in {named}, {_difference(there, now)}."


def _original_words(text: str, words: str) -> str:
    """*words* as they were typed, with a capital if they had none."""
    at = text.lower().find(words)
    typed = text[at : at + len(words)] if at >= 0 else words
    if typed != typed.lower():
        return typed
    if len(typed.removeprefix("the ")) <= 3:
        return typed.upper().replace("THE ", "the ")
    return typed.title().replace("The ", "the ")


__all__ = ["match_time_question"]
