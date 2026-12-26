"""Live weather from Open-Meteo (free, no API key).

Weather questions used to go to web_search, which returned forecast pages
that were weeks old or in Fahrenheit. This tool asks Open-Meteo for the
place's forecast and returns a few short lines in °C that a small model can
read back: the conditions now, and one line per day asked about.

The model passes the user's words for the day ("tomorrow", "this weekend");
the date arithmetic happens here, in the place's own time zone. With no place
given, ``[tools.weather] default_location`` from the config is used.
"""

from __future__ import annotations

import math
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

_TOOL_NAME = "weather"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_DAYS = 16
_TIMEOUT = 8.0
_RETRY_DELAYS = (1.0, 2.0)
# Open-Meteo updates its current conditions every 15 minutes.
_FORECAST_TTL = 600.0
_MAX_LOCATION_LENGTH = 120
_CACHE_SIZE = 64
_sleep = time.sleep
_clock = time.monotonic

_CURRENT_FIELDS = (
    "temperature_2m,apparent_temperature,weather_code,"
    "wind_speed_10m,wind_direction_10m,precipitation"
)
_DAILY_FIELDS = (
    "weather_code,temperature_2m_max,temperature_2m_min,"
    "precipitation_probability_max,precipitation_sum,"
    "wind_speed_10m_max,wind_gusts_10m_max"
)
_HOURLY_FIELDS = (
    "temperature_2m,weather_code,precipitation_probability,precipitation,"
    "wind_speed_10m,wind_gusts_10m"
)

# WMO weather interpretation codes, as documented by Open-Meteo.
_WMO = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "freezing fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "light freezing drizzle",
    57: "freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light showers",
    81: "showers",
    82: "heavy showers",
    85: "light snow showers",
    86: "snow showers",
    95: "thunderstorms",
    96: "thunderstorms with hail",
    99: "thunderstorms with heavy hail",
}
_SNOW_CODES = frozenset({71, 73, 75, 77, 85, 86})
_COMPASS = (
    "north",
    "north-east",
    "east",
    "south-east",
    "south",
    "south-west",
    "west",
    "north-west",
)
_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTH_NAMES = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

# The geocoder matches place names only, so country words after the name are
# checked against each result's country code, country and regions instead.
_COUNTRY_ALIASES = {
    "uk": "gb",
    "u k": "gb",
    "britain": "gb",
    "great britain": "gb",
    "united kingdom": "gb",
    "us": "us",
    "usa": "us",
    "u s": "us",
    "u s a": "us",
    "america": "us",
    "united states": "us",
    "united states of america": "us",
    "uae": "ae",
}
# Words the model passes when the user named no place.
_HOME_WORDS = frozenset(
    {
        "here",
        "home",
        "local",
        "outside",
        "nearby",
        "near me",
        "my area",
        "my city",
        "my town",
        "my location",
        "current location",
        "where i am",
        "where i live",
        "the user's location",
        "user's location",
        "user location",
    }
)
# Weather wording that the calendar day parser does not know.
_TODAY_WORDS = frozenset(
    {
        "currently",
        "current",
        "right now",
        "at the moment",
        "atm",
        "later",
        "later today",
        "outside",
    }
)
_FEW_DAYS_RE = re.compile(
    r"^(?:the |over the )?(?:next|coming|following)? ?(?:few|couple of|couple) days$"
)
_COUNT_WORDS = {
    "a": 1,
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
}
# One day some days ahead: "the day after tomorrow", "in 3 days". Group 1 is
# the count; it is empty for the day after tomorrow.
_DAYS_AHEAD_RE = re.compile(
    r"^(?:(?:the )?day after tomorrow|overmorrow|in (\d{1,2}|"
    + "|".join(_COUNT_WORDS)
    + r") days?)(?: (?:morning|afternoon|evening|night))?$"
)
_WHEN_HELP = (
    "Use 'now', 'today', 'tonight', 'tomorrow', 'the day after tomorrow', a "
    "weekday such as 'friday', 'this weekend', 'next 7 days' or a date such as "
    "2026-12-12."
)
# Closes every forecast. The model otherwise sometimes copies the units or
# figures of an earlier weather answer in the chat, such as "48°F".
ANSWER_NOTE = (
    "Answer from these figures only, in °C. They replace any weather given "
    "earlier in this chat."
)

_geocode_cache: Dict[str, Dict[str, Any]] = {}
_forecast_cache: Dict[Tuple[float, float], Tuple[float, Dict[str, Any]]] = {}


class WeatherServiceError(RuntimeError):
    """Open-Meteo could not be reached or returned an error."""


def _get_json(url: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """GET *url* and return the JSON body, raising WeatherServiceError.

    Open-Meteo's free tier answers 503 "The service is overloaded" now and
    then, so rate limits, server errors and network errors are retried.
    """
    error = WeatherServiceError("Open-Meteo could not be reached")
    for delay in (0.0, *_RETRY_DELAYS):
        if delay:
            _sleep(delay)
        try:
            resp = httpx.get(url, params=params, timeout=_TIMEOUT)
        except httpx.HTTPError:
            continue
        try:
            body = resp.json()
        except ValueError:
            body = None
        if resp.status_code >= 400 or not isinstance(body, dict):
            reason = body.get("reason") if isinstance(body, dict) else None
            error = WeatherServiceError(
                f"Open-Meteo returned HTTP {resp.status_code}"
                + (f": {reason}" if reason else "")
            )
            if resp.status_code == 429 or resp.status_code >= 500:
                continue
            raise error
        if body.get("error"):
            raise WeatherServiceError(f"Open-Meteo error: {body.get('reason', '')}")
        return body
    raise error


def fetch_forecast(latitude: float, longitude: float) -> Dict[str, Any]:
    """The Open-Meteo forecast for a point, reused for a few minutes."""
    key = (round(latitude, 3), round(longitude, 3))
    cached = _forecast_cache.get(key)
    if cached is not None and _clock() - cached[0] < _FORECAST_TTL:
        return cached[1]
    body = _get_json(
        FORECAST_URL,
        {
            "latitude": latitude,
            "longitude": longitude,
            "timezone": "auto",
            "forecast_days": FORECAST_DAYS,
            "temperature_unit": "celsius",
            "wind_speed_unit": "mph",
            "precipitation_unit": "mm",
            "current": _CURRENT_FIELDS,
            "daily": _DAILY_FIELDS,
            "hourly": _HOURLY_FIELDS,
        },
    )
    if len(_forecast_cache) >= _CACHE_SIZE:
        _forecast_cache.pop(next(iter(_forecast_cache)))
    _forecast_cache[key] = (_clock(), body)
    return body


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def _qualifier_matches(qualifier: str, place: Dict[str, Any]) -> bool:
    q = _norm(qualifier)
    if not q:
        return True
    code = str(place.get("country_code") or "").lower()
    if q == code or _COUNTRY_ALIASES.get(q) == code:
        return True
    for key in ("country", "admin1", "admin2", "admin3", "admin4"):
        value = _norm(str(place.get(key) or ""))
        # Whole words only, so "us" does not match "Russia".
        if value and f" {q} " in f" {value} ":
            return True
    return False


def _search_candidates(text: str) -> List[Tuple[str, List[str]]]:
    """Ways to split *text* into a place name and qualifiers, best first."""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) > 1:
        return [(parts[0], parts[1:])]
    words = text.split()
    candidates = [(text, [])]
    # "Bristol UK", "Paris France": try the leading words as the name.
    for cut in range(len(words) - 1, max(0, len(words) - 3), -1):
        candidates.append((" ".join(words[:cut]), [" ".join(words[cut:])]))
    return candidates


def find_place(text: str) -> Optional[Dict[str, Any]]:
    """Look *text* up with the Open-Meteo geocoder; None if nothing matches."""
    key = _norm(text)
    if key in _geocode_cache:
        return _geocode_cache[key]
    fallback: Optional[Dict[str, Any]] = None
    found: Optional[Dict[str, Any]] = None
    candidates = _search_candidates(text)
    for name, qualifiers in candidates:
        if len(name.strip()) < 2:
            continue
        body = _get_json(
            GEOCODE_URL,
            {"name": name, "count": 10, "language": "en", "format": "json"},
        )
        results = [r for r in body.get("results") or [] if isinstance(r, dict)]
        results = [
            r
            for r in results
            if isinstance(r.get("latitude"), (int, float))
            and isinstance(r.get("longitude"), (int, float))
        ]
        if not results:
            continue
        if fallback is None:
            fallback = results[0]
        found = next(
            (r for r in results if all(_qualifier_matches(q, r) for q in qualifiers)),
            None,
        )
        if found is not None:
            break
    # "Bristol, Avon": no result carries the region, but the most
    # populous place with the name is still the likely one.
    found = found or fallback
    if found is not None:
        if len(_geocode_cache) >= _CACHE_SIZE:
            _geocode_cache.pop(next(iter(_geocode_cache)))
        _geocode_cache[key] = found
    return found


def place_label(place: Dict[str, Any]) -> str:
    parts: List[str] = []
    for key in ("name", "admin1", "country"):
        value = str(place.get(key) or "").strip()
        if value and value not in parts:
            parts.append(value)
    return ", ".join(parts)


def _round(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(math.floor(float(value) + 0.5))


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _describe(code: Any) -> str:
    if isinstance(code, bool) or not isinstance(code, (int, float)):
        return ""
    return _WMO.get(int(code), "")


def _compass(degrees: Any) -> str:
    deg = _num(degrees)
    if deg is None:
        return ""
    return _COMPASS[int((deg % 360) / 45 + 0.5) % 8]


def _day_name(day: date) -> str:
    return f"{_DAY_NAMES[day.weekday()]} {day.day} {_MONTH_NAMES[day.month - 1]}"


def _hour_label(hour: int) -> str:
    return "midnight" if hour >= 24 else f"{hour:02d}:00"


def _parse_time(text: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


def _wet_windows(hours: Sequence[Tuple[int, Optional[float], Optional[float]]]) -> str:
    """'13:00 to 17:00' for the runs of hours where rain is likely."""
    wet = [
        hour
        for hour, prob, amount in hours
        if (prob is not None and prob >= 50)
        or (prob is None and amount is not None and amount >= 0.2)
    ]
    if not wet:
        return ""
    runs: List[List[int]] = []
    for hour in wet:
        if runs and hour == runs[-1][1] + 1:
            runs[-1][1] = hour
        else:
            runs.append([hour, hour])
    spans = [f"{_hour_label(a)} to {_hour_label(b + 1)}" for a, b in runs[:3]]
    return " and ".join(spans)


def _rain_phrase(
    prob: Optional[float],
    amount: Optional[float],
    code: Any,
    windows: str,
) -> str:
    word = "snow" if _round(code) in _SNOW_CODES else "rain"
    amount_text = f", {amount:.1f} mm" if amount is not None and amount >= 0.1 else ""
    if prob is None:
        if amount is None:
            return ""
        if amount >= 1.0:
            phrase = f"{word} likely ({amount:.1f} mm)"
        elif amount >= 0.2:
            phrase = f"{word} possible ({amount:.1f} mm)"
        else:
            return f"{word} unlikely"
    elif prob >= 50:
        phrase = f"{word} likely ({_round(prob)}%{amount_text})"
    elif prob >= 30:
        phrase = f"{word} possible ({_round(prob)}%{amount_text})"
    else:
        return f"{word} unlikely ({_round(prob)}%)"
    if windows:
        phrase += f", mostly {windows}"
    return phrase


def _wind_phrase(speed: Any, gusts: Any) -> str:
    top = _round(speed)
    if top is None:
        return ""
    text = f"wind up to {top} mph"
    gust = _round(gusts)
    if gust is not None and gust >= 30:
        text += f", gusts up to {gust} mph"
    return text


def _join(parts: Sequence[str]) -> str:
    return ", ".join(p for p in parts if p)


def _temp_range(low: Any, high: Any) -> str:
    lo, hi = _round(low), _round(high)
    if lo is None or hi is None:
        return ""
    return f"{lo} to {hi}°C"


class _Forecast:
    """Index the Open-Meteo response by local date and hour."""

    def __init__(self, body: Dict[str, Any]) -> None:
        self.current = body.get("current") or {}
        self.timezone = str(body.get("timezone_abbreviation") or "").strip()
        daily = body.get("daily") or {}
        self.days: Dict[date, Dict[str, Any]] = {}
        for i, raw in enumerate(daily.get("time") or []):
            try:
                day = date.fromisoformat(str(raw))
            except ValueError:
                continue
            self.days[day] = {
                key: values[i] if isinstance(values, list) and i < len(values) else None
                for key, values in daily.items()
                if key != "time"
            }
        hourly = body.get("hourly") or {}
        self.hours: Dict[date, List[Tuple[int, Dict[str, Any]]]] = {}
        for i, raw in enumerate(hourly.get("time") or []):
            moment = _parse_time(raw)
            if moment is None:
                continue
            row = {
                key: values[i] if isinstance(values, list) and i < len(values) else None
                for key, values in hourly.items()
                if key != "time"
            }
            self.hours.setdefault(moment.date(), []).append((moment.hour, row))
        now = _parse_time(self.current.get("time"))
        if now is None and self.days:
            now = datetime.combine(min(self.days), datetime.min.time())
        self.now = now

    def hours_of(self, day: date, from_hour: int = 0):
        return [(h, row) for h, row in self.hours.get(day, []) if h >= from_hour]


def _now_line(forecast: _Forecast) -> str:
    cur = forecast.current
    temp = _round(cur.get("temperature_2m"))
    if temp is None:
        return ""
    feels = _round(cur.get("apparent_temperature"))
    wind = _round(cur.get("wind_speed_10m"))
    direction = _compass(cur.get("wind_direction_10m"))
    wind_text = ""
    if wind is not None:
        wind_text = f"wind {wind} mph" + (f" from the {direction}" if direction else "")
    parts = [
        f"{temp}°C",
        f"feels like {feels}°C" if feels is not None and feels != temp else "",
        _describe(cur.get("weather_code")),
        wind_text,
    ]
    return f"Now: {_join(parts)}."


def _values(hours: Sequence[Tuple[int, Dict[str, Any]]], key: str) -> List[float]:
    return [v for v in (_num(row.get(key)) for _, row in hours) if v is not None]


def _rain_hours(hours: Sequence[Tuple[int, Dict[str, Any]]]) -> str:
    return _wet_windows(
        [
            (h, _num(r.get("precipitation_probability")), _num(r.get("precipitation")))
            for h, r in hours
        ]
    )


def _rest_of_today_line(forecast: _Forecast, today: date) -> str:
    start = forecast.now.hour if forecast.now else 0
    hours = forecast.hours_of(today, start)
    if not hours:
        return _day_line(forecast, today, f"Today, {_day_name(today)}")
    temps = _values(hours, "temperature_2m")
    codes = _values(hours, "weather_code")
    probs = _values(hours, "precipitation_probability")
    amounts = _values(hours, "precipitation")
    winds = _values(hours, "wind_speed_10m")
    gusts = _values(hours, "wind_gusts_10m")
    code = max(codes) if codes else None
    parts = [
        _describe(code),
        _temp_range(min(temps), max(temps)) if temps else "",
        _rain_phrase(
            max(probs) if probs else None,
            sum(amounts) if amounts else None,
            code,
            _rain_hours(hours),
        ),
        _wind_phrase(max(winds) if winds else None, max(gusts) if gusts else None),
    ]
    return (
        f"Rest of today, {_day_name(today)} (from {_hour_label(start)}): "
        f"{_join(parts)}."
    )


def outlook_today(body: Dict[str, Any]) -> str:
    """The rest of today in a few words: 'Light rain, 6 to 11°C, rain likely ...'.

    Leaves out what does not matter (no rain, ordinary wind). Empty when the
    forecast has no figures for today.
    """
    forecast = _Forecast(body)
    if forecast.now is None:
        return ""
    hours = forecast.hours_of(forecast.now.date(), forecast.now.hour)
    temps = _values(hours, "temperature_2m")
    if not temps:
        return ""
    codes = _values(hours, "weather_code")
    probs = _values(hours, "precipitation_probability")
    amounts = _values(hours, "precipitation")
    gust = max(_values(hours, "wind_gusts_10m"), default=0)
    code = max(codes) if codes else None
    rain = ""
    if any(p >= 30 for p in probs) or (not probs and sum(amounts) >= 0.2):
        word = "snow" if _round(code) in _SNOW_CODES else "rain"
        likely = max(probs) >= 50 if probs else sum(amounts) >= 1.0
        rain = f"{word} {'likely' if likely else 'possible'}"
        windows = _rain_hours(hours)
        # From this hour to midnight is the whole of what is described.
        if windows and windows != f"{_hour_label(forecast.now.hour)} to midnight":
            rain += f" {windows}"
    low, high = _round(min(temps)), _round(max(temps))
    text = _join(
        [
            _describe(code),
            f"{low}°C" if low == high else f"{low} to {high}°C",
            rain,
            f"gusts up to {_round(gust)} mph" if gust >= 40 else "",
        ]
    )
    return text[:1].upper() + text[1:]


def _day_line(forecast: _Forecast, day: date, label: str) -> str:
    row = forecast.days.get(day) or {}
    code = row.get("weather_code")
    windows = _rain_hours(forecast.hours_of(day))
    parts = [
        _describe(code),
        _temp_range(row.get("temperature_2m_min"), row.get("temperature_2m_max")),
        _rain_phrase(
            _num(row.get("precipitation_probability_max")),
            _num(row.get("precipitation_sum")),
            code,
            windows,
        ),
        _wind_phrase(row.get("wind_speed_10m_max"), row.get("wind_gusts_10m_max")),
    ]
    return f"{label}: {_join(parts) or 'no forecast data'}."


def _parse_when(when: str, today: date) -> Tuple[date, date, str]:
    """Return (first, last, note) for the user's words for the day."""
    from openjarvis.tools.google_calendar import WhenParseError, parse_when

    text = _norm(when)
    if text in _TODAY_WORDS:
        return today, today, ""
    if _FEW_DAYS_RE.match(text):
        return today, today + timedelta(days=3), ""
    ahead = _DAYS_AHEAD_RE.match(text)
    if ahead:
        count = ahead.group(1)
        day = today + timedelta(
            days=2 if count is None else _COUNT_WORDS.get(count) or int(count)
        )
        return day, day, ""
    try:
        # The raw words: parse_when needs the hyphens in 2026-12-12.
        first, last = parse_when(when or "today", today)
    except WhenParseError:
        return (
            today,
            today + timedelta(days=1),
            f"Could not read the day '{when}', so this shows today and tomorrow. "
            + _WHEN_HELP,
        )
    return first, last, ""


def format_forecast(body: Dict[str, Any], place: str, when: str) -> Tuple[str, bool]:
    """Turn an Open-Meteo forecast into short lines; returns (text, ok)."""
    forecast = _Forecast(body)
    if forecast.now is None or not forecast.days:
        return "Open-Meteo returned no forecast data.", False
    today = forecast.now.date()
    first, last, note = _parse_when(when, today)
    last_day = max(forecast.days)
    if last < today:
        return (
            "Past weather is not available, only forecasts from today "
            f"({_day_name(today)}) up to {_day_name(last_day)}.",
            False,
        )
    if first > last_day:
        return (
            f"Forecasts reach only {len(forecast.days)} days ahead, up to "
            f"{_day_name(last_day)}.",
            False,
        )
    first = max(first, today)
    if last > last_day:
        note = (
            note + " " if note else ""
        ) + f"Forecasts reach only up to {_day_name(last_day)}."
        last = last_day

    tz = f" {forecast.timezone}" if forecast.timezone else ""
    lines = [
        f"Weather for {place} from Open-Meteo. Local time there: "
        f"{_day_name(today)} {forecast.now:%H:%M}{tz}. "
        "Temperatures in °C, wind in mph."
    ]
    day = first
    while day <= last:
        if day == today:
            now_line = _now_line(forecast)
            if now_line:
                lines.append(now_line)
            lines.append(_rest_of_today_line(forecast, day))
        elif day == today + timedelta(days=1):
            lines.append(_day_line(forecast, day, f"Tomorrow, {_day_name(day)}"))
        else:
            lines.append(_day_line(forecast, day, _day_name(day)))
        day += timedelta(days=1)
    if note:
        lines.append(note)
    lines.append(ANSWER_NOTE)
    return "\n".join(lines), True


# A literal name: the capability inventory test reads it from the source.
@ToolRegistry.register("weather")
class OpenMeteoWeatherTool(BaseTool):
    """Current weather and daily forecast for a place, from Open-Meteo."""

    tool_id = _TOOL_NAME
    is_local = False

    def __init__(self, default_location: Optional[str] = None, **_: Any) -> None:
        self._default_location = (
            default_location.strip() if isinstance(default_location, str) else None
        )

    def _home(self) -> str:
        if self._default_location is None:
            try:
                from openjarvis.core.config import load_config

                configured = load_config().tools.weather.default_location
                self._default_location = str(configured or "").strip()
            except Exception:
                self._default_location = ""
        return self._default_location

    @property
    def spec(self) -> ToolSpec:
        home = self._home()
        empty_means = (
            f"Leave empty for {home}, the user's home."
            if home
            else "Always pass the place."
        )
        return ToolSpec(
            name=_TOOL_NAME,
            description=(
                "Live weather for any place: the conditions now and the "
                "forecast for up to 16 days, in °C with the chance of rain and "
                "the wind. Call it for every question about weather, "
                "temperature, rain, snow, wind, an umbrella or what to wear, "
                "instead of web_search. Answer from its result only, in °C, "
                "even if an earlier reply in the chat used °F. " + empty_means
            ),
            parameters={
                "type": "object",
                "properties": {
                    "when": {
                        "type": "string",
                        "description": (
                            "The day or range in the user's words: 'now', "
                            "'today', 'tonight', 'tomorrow', 'the day after "
                            "tomorrow', 'friday', 'this weekend', 'next 7 "
                            "days' or 2026-12-12. Defaults "
                            "to today."
                        ),
                    },
                    "location": {
                        "type": "string",
                        "description": (
                            "A place the user named, such as 'London' or "
                            "'Paris, France'. " + empty_means
                        ),
                    },
                },
                "required": [],
            },
            category="weather",
            latency_estimate=1.0,
            # Two lookups, each retried twice when the free API is busy.
            timeout_seconds=45.0,
            required_capabilities=["network:fetch"],
            metadata={"provider": "open-meteo"},
        )

    def _result(self, text: str, ok: bool = True, **meta: Any) -> ToolResult:
        return ToolResult(tool_name=_TOOL_NAME, content=text, success=ok, metadata=meta)

    def execute(self, **params: Any) -> ToolResult:
        raw_location = params.get("location")
        location = raw_location.strip() if isinstance(raw_location, str) else ""
        if _norm(location) in _HOME_WORDS:
            location = ""
        location = location or self._home()
        if not location:
            return self._result(
                "No place given and no home location is set. Ask the user "
                "which town or city they mean.",
                ok=False,
            )
        if len(location) > _MAX_LOCATION_LENGTH or any(ord(ch) < 32 for ch in location):
            return self._result("That place name is not valid.", ok=False)
        raw_when = params.get("when")
        when = raw_when.strip() if isinstance(raw_when, str) else ""

        try:
            place = find_place(location)
            if place is None:
                return self._result(
                    f"Could not find a place called '{location}'. Ask the user "
                    "for the town and country, such as 'Paris, France'.",
                    ok=False,
                )
            body = fetch_forecast(float(place["latitude"]), float(place["longitude"]))
        except WeatherServiceError as exc:
            return self._result(
                f"The weather service is not answering right now ({exc}). "
                "Tell the user the forecast could not be fetched; do not guess "
                "the weather.",
                ok=False,
            )

        label = place_label(place)
        text, ok = format_forecast(body, label, when)
        return self._result(text, ok=ok, location=label, when=when or "today")


__all__ = [
    "OpenMeteoWeatherTool",
    "WeatherServiceError",
    "fetch_forecast",
    "find_place",
    "format_forecast",
    "outlook_today",
    "place_label",
]
