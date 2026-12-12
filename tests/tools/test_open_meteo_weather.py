"""The Open-Meteo weather tool: place lookup, day ranges and wording.

No network: httpx.get is replaced by a fake that serves canned geocoder and
forecast bodies shaped like Open-Meteo's real responses.
"""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import date, timedelta
from typing import Any, Dict, List

import pytest

import openjarvis.tools.open_meteo_weather as mod
from openjarvis.tools.open_meteo_weather import (
    ANSWER_NOTE,
    OpenMeteoWeatherTool,
    find_place,
    format_forecast,
)

BRISTOL_GB = {
    "name": "Bristol",
    "latitude": 51.45523,
    "longitude": -2.59665,
    "country_code": "GB",
    "country": "United Kingdom",
    "admin1": "England",
    "admin2": "City of Bristol",
}
BRISTOL_US = {
    "name": "Bristol",
    "latitude": 36.59511,
    "longitude": -82.18874,
    "country_code": "US",
    "country": "United States",
    "admin1": "Tennessee",
}
PARIS_FR = {
    "name": "Paris",
    "latitude": 48.85341,
    "longitude": 2.3488,
    "country_code": "FR",
    "country": "France",
    "admin1": "Île-de-France",
}
PARIS_TX = {
    "name": "Paris",
    "latitude": 33.66094,
    "longitude": -95.55551,
    "country_code": "US",
    "country": "United States",
    "admin1": "Texas",
}

TODAY = date(2026, 12, 10)  # a Thursday


def _forecast(now_hour: int = 10, days: int = 4) -> Dict[str, Any]:
    """Thu 10 Dec onwards: rain this morning and this afternoon on day one."""
    day_list = [TODAY + timedelta(days=i) for i in range(days)]
    hourly: Dict[str, List[Any]] = {
        "time": [],
        "temperature_2m": [],
        "weather_code": [],
        "precipitation_probability": [],
        "precipitation": [],
        "wind_speed_10m": [],
        "wind_gusts_10m": [],
    }
    for d in day_list:
        for h in range(24):
            hourly["time"].append(f"{d.isoformat()}T{h:02d}:00")
            wet = d == TODAY and (h in (6, 7) or 13 <= h <= 16)
            hourly["temperature_2m"].append(5.0 + h / 4)
            hourly["weather_code"].append(61 if wet else 3)
            hourly["precipitation_probability"].append(85 if wet else 10)
            hourly["precipitation"].append(0.6 if wet else 0.0)
            hourly["wind_speed_10m"].append(10.0)
            hourly["wind_gusts_10m"].append(20.0)
    return {
        "timezone": "Europe/London",
        "timezone_abbreviation": "GMT",
        "current": {
            "time": f"{TODAY.isoformat()}T{now_hour:02d}:00",
            "temperature_2m": 8.4,
            "apparent_temperature": 5.2,
            "weather_code": 3,
            "wind_speed_10m": 12.0,
            "wind_direction_10m": 225,
            "precipitation": 0.0,
        },
        "daily": {
            "time": [d.isoformat() for d in day_list],
            "weather_code": [61, 2, 71, 3][:days],
            "temperature_2m_max": [9.6, 5.1, 1.2, 7.0][:days],
            "temperature_2m_min": [4.5, 0.8, -2.6, 3.0][:days],
            "precipitation_probability_max": [85, 5, 70, 35][:days],
            "precipitation_sum": [3.6, 0.0, 4.2, 0.3][:days],
            "wind_speed_10m_max": [16.2, 8.5, 22.0, 9.0][:days],
            "wind_gusts_10m_max": [28.0, 17.4, 41.3, 18.0][:days],
        },
        "hourly": hourly,
    }


class _Resp:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeHttp:
    """Serves geocoder results by name and one forecast body."""

    def __init__(self, places: Dict[str, List[Dict[str, Any]]], forecast=None):
        self.places = places
        self.forecast = forecast if forecast is not None else _forecast()
        self.calls: List[tuple] = []
        self.failures: List[_Resp] = []

    def __call__(self, url: str, params: Dict[str, Any], timeout: float):
        self.calls.append((url, dict(params)))
        if self.failures:
            return self.failures.pop(0)
        if url == mod.GEOCODE_URL:
            return _Resp(200, {"results": self.places.get(params["name"], [])})
        return _Resp(200, self.forecast)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    mod._geocode_cache.clear()
    mod._forecast_cache.clear()
    monkeypatch.setattr(mod, "_sleep", lambda s: None)
    yield
    mod._geocode_cache.clear()
    mod._forecast_cache.clear()


@pytest.fixture
def http(monkeypatch):
    fake = FakeHttp(
        {
            "Bristol": [BRISTOL_GB, BRISTOL_US],
            "Bristol, United Kingdom": [],
            "Paris": [PARIS_FR, PARIS_TX],
            "London": [
                {
                    "name": "London",
                    "latitude": 51.50853,
                    "longitude": -0.12574,
                    "country_code": "GB",
                    "country": "United Kingdom",
                    "admin1": "England",
                }
            ],
        }
    )
    monkeypatch.setattr(mod.httpx, "get", fake)
    return fake


def _forecast_calls(fake: FakeHttp) -> List[Dict[str, Any]]:
    return [p for url, p in fake.calls if url == mod.FORECAST_URL]


# ---- registration ----


def test_tools_package_registers_the_weather_tool():
    # A fresh interpreter: this test module has already imported the tool.
    code = (
        "import openjarvis.tools\n"
        "from openjarvis.core.registry import ToolRegistry\n"
        "print(ToolRegistry.get('weather').__name__)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120
    )
    assert out.stdout.strip() == "OpenMeteoWeatherTool", out.stderr


def test_tool_has_a_network_capability():
    from openjarvis.security.capabilities import canonical_tool_capabilities

    tool = OpenMeteoWeatherTool(default_location="Bristol, United Kingdom")
    assert canonical_tool_capabilities(tool) == ["network:fetch"]
    assert tool.spec.name == "weather"
    assert tool.is_local is False


def test_spec_names_the_home_place_and_steers_away_from_web_search():
    spec = OpenMeteoWeatherTool(default_location="Bristol, United Kingdom").spec
    assert "Bristol, United Kingdom" in spec.description
    assert "instead of web_search" in spec.description
    assert "°C" in spec.description
    assert "even if an earlier reply in the chat used °F" in spec.description
    assert spec.parameters["required"] == []

    bare = OpenMeteoWeatherTool(default_location="").spec
    assert "Always pass the place" in bare.description


def test_every_day_example_in_the_spec_is_understood():
    # Without "the day after tomorrow" among the examples, the model passed
    # "tomorrow" or "friday" for it and answered with tomorrow's weather.
    spec = OpenMeteoWeatherTool(default_location="Bristol").spec
    described = spec.parameters["properties"]["when"]["description"]
    examples = re.findall(r"(?<!\w)'([^']+)'", described) + re.findall(
        r"\d{4}-\d{2}-\d{2}", described
    )
    assert "the day after tomorrow" in examples
    for when in examples:
        text, ok = format_forecast(_forecast(), "Bristol", when)
        assert ok, when
        assert "Could not read" not in text, when


# ---- place lookup ----


def test_country_words_after_the_name_pick_the_right_country(http):
    # "Bristol UK" finds nothing as a name, so the last word becomes a filter.
    http.places["Bristol"] = [BRISTOL_US, BRISTOL_GB]
    assert find_place("Bristol UK") is BRISTOL_GB
    assert [p["name"] for u, p in http.calls] == ["Bristol UK", "Bristol"]


def test_region_after_a_comma_picks_the_matching_place(http):
    assert find_place("Paris, Texas") is PARIS_TX
    assert find_place("Paris, France") is PARIS_FR


def test_unknown_region_falls_back_to_the_most_populous_match(http):
    assert find_place("Bristol, Avon") is BRISTOL_GB


def test_short_country_code_does_not_match_inside_a_word():
    from openjarvis.tools.open_meteo_weather import _qualifier_matches

    russia = {"country_code": "RU", "country": "Russia", "admin1": "Moscow"}
    assert not _qualifier_matches("us", russia)
    assert _qualifier_matches("usa", PARIS_TX)
    assert _qualifier_matches("uk", BRISTOL_GB)
    assert _qualifier_matches("England", BRISTOL_GB)


def test_unknown_place_is_reported(http):
    tool = OpenMeteoWeatherTool(default_location="Bristol")
    result = tool.execute(location="Atlantis")
    assert not result.success
    assert "Could not find a place called 'Atlantis'" in result.content


def test_place_lookups_are_cached(http):
    tool = OpenMeteoWeatherTool(default_location="Bristol")
    tool.execute(when="today")
    tool.execute(when="tomorrow")
    geocodes = [p for url, p in http.calls if url == mod.GEOCODE_URL]
    assert len(geocodes) == 1


# ---- the default place ----


@pytest.mark.parametrize("location", [None, "", "here", "my location", "home"])
def test_no_place_uses_the_configured_home(http, location):
    tool = OpenMeteoWeatherTool(default_location="Bristol")
    params = {"when": "tomorrow"}
    if location is not None:
        params["location"] = location
    result = tool.execute(**params)
    assert result.success, result.content
    assert result.content.startswith("Weather for Bristol, England, United Kingdom")


def test_no_place_and_no_home_asks_for_the_place(http):
    result = OpenMeteoWeatherTool(default_location="").execute(when="today")
    assert not result.success
    assert "which town or city" in result.content
    assert http.calls == []


def test_named_place_is_looked_up(http):
    result = OpenMeteoWeatherTool(default_location="Bristol").execute(
        location="London", when="tomorrow"
    )
    assert result.content.startswith("Weather for London, England, United Kingdom")
    assert result.metadata["location"] == "London, England, United Kingdom"


# ---- request ----


def test_forecast_is_asked_for_in_celsius_and_local_time(http):
    OpenMeteoWeatherTool(default_location="Bristol").execute(when="today")
    (params,) = _forecast_calls(http)
    assert params["temperature_unit"] == "celsius"
    assert params["wind_speed_unit"] == "mph"
    assert params["timezone"] == "auto"
    assert params["latitude"] == BRISTOL_GB["latitude"]
    assert params["forecast_days"] == 16


def test_forecast_is_reused_for_a_few_minutes(http, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(mod, "_clock", lambda: clock[0])
    tool = OpenMeteoWeatherTool(default_location="Bristol")
    tool.execute(when="today")
    tool.execute(when="tomorrow")
    assert len(_forecast_calls(http)) == 1
    clock[0] += mod._FORECAST_TTL + 1
    tool.execute(when="today")
    assert len(_forecast_calls(http)) == 2


# ---- wording ----


def test_tomorrow_gives_only_tomorrow_in_celsius():
    place = "Bristol, England, United Kingdom"
    text, ok = format_forecast(_forecast(), place, "tomorrow")
    assert ok
    lines = text.splitlines()
    assert lines[0] == (
        "Weather for Bristol, England, United Kingdom from Open-Meteo. Local time "
        "there: Thu 10 Dec 10:00 GMT. Temperatures in °C, wind in mph."
    )
    assert lines[1:] == [
        "Tomorrow, Fri 11 Dec: partly cloudy, 1 to 5°C, rain unlikely (5%), "
        "wind up to 9 mph.",
        "Answer from these figures only, in °C. They replace any weather "
        "given earlier in this chat.",
    ]
    assert "°F" not in text


def test_today_covers_now_and_the_rest_of_the_day_only():
    text, ok = format_forecast(_forecast(now_hour=10), "Bristol", "today")
    assert ok
    lines = text.splitlines()
    assert lines[1] == (
        "Now: 8°C, feels like 5°C, overcast, wind 12 mph from the south-west."
    )
    # The 06:00 to 08:00 rain is over; only the afternoon is left.
    assert lines[2].startswith("Rest of today, Thu 10 Dec (from 10:00): light rain")
    assert "mostly 13:00 to 17:00" in lines[2]
    assert "06:00" not in lines[2]
    assert lines[3:] == [ANSWER_NOTE]


def test_empty_when_means_today():
    text, _ = format_forecast(_forecast(), "Bristol", "")
    assert "Rest of today" in text
    assert "Tomorrow" not in text


def test_weekend_lists_each_day_and_marks_snow():
    # Thu 10 Dec: the weekend is Sat 12 and Sun 13.
    text, ok = format_forecast(_forecast(), "Bristol", "this weekend")
    assert ok
    lines = text.splitlines()[1:-1]
    assert lines == [
        "Sat 12 Dec: light snow, -3 to 1°C, snow likely (70%, 4.2 mm), "
        "wind up to 22 mph, gusts up to 41 mph.",
        "Sun 13 Dec: overcast, 3 to 7°C, rain possible (35%, 0.3 mm), "
        "wind up to 9 mph.",
    ]


def test_iso_date_is_understood():
    text, ok = format_forecast(_forecast(), "Bristol", "2026-12-12")
    assert ok
    assert text.splitlines()[1].startswith("Sat 12 Dec:")


def test_few_days_covers_today_to_three_days_ahead():
    text, _ = format_forecast(_forecast(), "Bristol", "next few days")
    assert "Rest of today" in text and "Sun 13 Dec" in text


@pytest.mark.parametrize(
    "when",
    [
        "day after tomorrow",
        "The day after tomorrow?",
        "day after tomorrow afternoon",
        "overmorrow",
        "in 2 days",
        "in two days",
    ],
)
def test_day_after_tomorrow_gives_that_day_only(when):
    # Thu 10 Dec: two days ahead is Sat 12 Dec.
    text, ok = format_forecast(_forecast(), "Bristol", when)
    assert ok
    assert text.splitlines()[1:] == [
        "Sat 12 Dec: light snow, -3 to 1°C, snow likely (70%, 4.2 mm), "
        "wind up to 22 mph, gusts up to 41 mph.",
        ANSWER_NOTE,
    ]


def test_in_a_few_named_days_counts_from_today():
    text, ok = format_forecast(_forecast(), "Bristol", "in 3 days")
    assert ok
    assert text.splitlines()[1].startswith("Sun 13 Dec:")
    text, ok = format_forecast(_forecast(), "Bristol", "in a day")
    assert text.splitlines()[1].startswith("Tomorrow, Fri 11 Dec:")
    text, ok = format_forecast(_forecast(days=4), "Bristol", "in 20 days")
    assert not ok
    assert "up to Sun 13 Dec" in text


def test_unreadable_day_shows_today_and_tomorrow_with_a_note():
    text, ok = format_forecast(_forecast(), "Bristol", "whenever")
    assert ok
    assert "Rest of today" in text and "Tomorrow, Fri 11 Dec" in text
    assert "Could not read the day 'whenever'" in text


def test_past_days_are_refused():
    text, ok = format_forecast(_forecast(), "Bristol", "yesterday")
    assert not ok
    assert "Past weather is not available" in text


def test_days_beyond_the_forecast_are_refused_or_trimmed():
    text, ok = format_forecast(_forecast(days=4), "Bristol", "2026-12-30")
    assert not ok
    assert "up to Sun 13 Dec" in text

    text, ok = format_forecast(_forecast(days=4), "Bristol", "next 7 days")
    assert ok
    assert text.splitlines()[-2:] == [
        "Forecasts reach only up to Sun 13 Dec.",
        ANSWER_NOTE,
    ]


@pytest.mark.parametrize(
    "when", ["now", "today", "tomorrow", "this weekend", "whenever"]
)
def test_every_forecast_ends_by_overriding_earlier_weather_in_the_chat(when):
    # Verify run 1: after an earlier "48°F (approx. 9°C)" answer in the chat,
    # the model called this tool and still replied "48°F and 49°F (9-10°C)".
    text, ok = format_forecast(_forecast(), "Bristol", when)
    assert ok
    assert text.splitlines()[-1] == ANSWER_NOTE
    assert "°C" in ANSWER_NOTE and "earlier" in ANSWER_NOTE


def test_refusals_do_not_carry_the_answer_note():
    for when in ("yesterday", "2026-12-30"):
        text, ok = format_forecast(_forecast(days=4), "Bristol", when)
        assert not ok
        assert ANSWER_NOTE not in text


def test_missing_daily_values_do_not_invent_weather():
    body = _forecast(days=2)
    body["daily"]["precipitation_probability_max"][1] = None
    body["daily"]["precipitation_sum"][1] = None
    body["hourly"]["precipitation_probability"] = [None] * 48
    body["hourly"]["precipitation"] = [None] * 48
    text, _ = format_forecast(body, "Bristol", "tomorrow")
    assert "rain" not in text.splitlines()[1]


# ---- service errors ----


def test_busy_service_is_retried(http):
    http.failures = [
        _Resp(503, {"error": True, "reason": "The service is overloaded"}),
        _Resp(503, {"error": True, "reason": "The service is overloaded"}),
    ]
    result = OpenMeteoWeatherTool(default_location="Bristol").execute(when="today")
    assert result.success, result.content


def test_service_down_says_not_to_guess(http):
    overloaded = _Resp(503, {"error": True, "reason": "The service is overloaded"})
    http.failures = [overloaded] * 3
    result = OpenMeteoWeatherTool(default_location="Bristol").execute(when="today")
    assert not result.success
    assert "The service is overloaded" in result.content
    assert "do not guess" in result.content


def test_bad_request_is_not_retried(http):
    http.failures = [_Resp(400, {"error": True, "reason": "Invalid name"})]
    result = OpenMeteoWeatherTool(default_location="Bristol").execute(when="today")
    assert not result.success
    assert "Invalid name" in result.content
    assert len(http.calls) == 1


def test_network_error_is_reported(monkeypatch):
    import httpx

    def boom(*a, **k):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(mod.httpx, "get", boom)
    result = OpenMeteoWeatherTool(default_location="Bristol").execute()
    assert not result.success
    assert "could not be reached" in result.content
