"""The morning summary says only what its sources say, and only when asked to."""

from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.core.config import load_config
from openjarvis.core.events import EventBus, EventType
from openjarvis.quick_lists.service import close_shared, get_quick_lists
from openjarvis.server import morning_summary as summary
from openjarvis.server.summary_routes import router
from openjarvis.server.ws_bridge import create_ws_router
from openjarvis.tools import google_calendar as calendar
from openjarvis.tools import open_meteo_weather as weather

TODAY = date(2026, 12, 22)
MORNING = datetime(2026, 12, 22, 8, 30)


def timed(title, start, end, **more):
    """An event at local times such as "10:00", or "2026-12-21 22:00"."""

    def moment(text):
        full = text if " " in text else f"{TODAY} {text}"
        return {"dateTime": datetime.fromisoformat(full).astimezone().isoformat()}

    return {
        "id": title,
        "summary": title,
        "start": moment(start),
        "end": moment(end),
        **more,
    }


def all_day(title, first, after, **more):
    return {
        "id": title,
        "summary": title,
        "start": {"date": first},
        "end": {"date": after},
        **more,
    }


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("OPENJARVIS_CONFIG", raising=False)
    load_config.cache_clear()
    summary.ask_again()
    weather._geocode_cache.clear()
    weather._forecast_cache.clear()
    yield tmp_path
    close_shared()
    load_config.cache_clear()
    summary.ask_again()


class Calendars(dict):
    """Calendar names to their events, or to the error on reading them."""

    calls = 0


@pytest.fixture
def google(home, monkeypatch):
    """A connected calendar account."""
    calendars = Calendars(Main=[])

    def list_calendars(token, page_token=""):
        calendars.calls += 1
        return {
            "items": [
                {"id": n, "summary": n, "primary": n == "Main"} for n in calendars
            ]
        }

    def list_events(token, calendar_id, *_, **__):
        found = calendars[calendar_id]
        if isinstance(found, Exception):
            raise found
        return {"items": found}

    monkeypatch.setattr(calendar, "connected_path", lambda *_: "google.json")
    monkeypatch.setattr(
        "openjarvis.connectors.google_auth.current_access_token", lambda _: "token"
    )
    monkeypatch.setattr(calendar, "_api_calendars", list_calendars)
    monkeypatch.setattr(calendar, "_api_events", list_events)
    return calendars


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("looked something up on the internet")

    monkeypatch.setattr(httpx, "get", refuse)
    monkeypatch.setattr(httpx, "post", refuse)


def write_config(home, text):
    (home / "config.toml").write_text(text, encoding="utf-8")
    load_config.cache_clear()


def forecast(*hours, day=TODAY, now="08:15"):
    """Hours of (temperature, code, chance of rain) from midnight on."""
    return {
        "current": {"time": f"{day}T{now}"},
        "hourly": {
            "time": [f"{day}T{h:02d}:00" for h in range(len(hours))],
            "temperature_2m": [h[0] for h in hours],
            "weather_code": [h[1] for h in hours],
            "precipitation_probability": [h[2] for h in hours],
            "precipitation": [1.0 if h[2] >= 50 else 0.0 for h in hours],
            "wind_gusts_10m": [h[3] if len(h) > 3 else 10 for h in hours],
        },
    }


def with_weather(monkeypatch, body, name="Bristol"):
    monkeypatch.setattr(
        weather,
        "find_place",
        lambda _: {"name": name, "latitude": 51.4, "longitude": -2.6},
    )

    def fetch(*_):
        if isinstance(body, Exception):
            raise body
        return body

    monkeypatch.setattr(weather, "fetch_forecast", fetch)


def titles(facts):
    return [e["title"] for e in facts["events"]["items"]]


# -- events -------------------------------------------------------------------


def test_only_what_is_left_of_today_is_listed(google):
    google["Main"] = [
        timed("Seminar", "14:00", "15:00"),
        timed("Breakfast", "07:00", "08:00"),
        timed("Lecture", "10:00", "11:00", location="LT 20"),
        timed("Night shift", "2026-12-21 22:00", "09:00"),
        timed("Ended at midnight", "2026-12-21 22:00", "2026-12-22 00:00"),
        timed("Declined", "12:00", "13:00", attendees=[_me("declined")]),
        timed("Cancelled", "12:00", "13:00", status="cancelled"),
        all_day("Birthday", "2026-12-22", "2026-12-23"),
        all_day("Yesterday", "2026-12-21", "2026-12-22"),
        all_day("Tomorrow", "2026-12-23", "2026-12-24"),
        all_day("Holiday", "2026-12-20", "2026-12-27"),
    ]
    facts = summary.gather(MORNING)
    assert titles(facts) == ["Holiday", "Birthday", "Night shift", "Lecture", "Seminar"]
    assert facts["events"]["earlier"] == 1
    assert summary.as_text(facts).splitlines() == [
        "Today, Tue 22 Dec",
        "Holiday",
        "Birthday",
        "Until 09:00 Night shift",
        "10:00 Lecture, LT 20",
        "14:00 Seminar",
    ]


def _me(answer):
    return {"self": True, "responseStatus": answer}


def test_an_event_in_two_calendars_is_listed_once(google):
    shared = timed("Lecture", "10:00", "11:00", iCalUID="abc")
    google["Main"], google["Uni"] = [shared], [{**shared, "id": "copy"}]
    assert titles(summary.gather(MORNING)) == ["Lecture"]


def test_a_calendar_that_cannot_be_read_is_not_an_empty_day(google):
    google["Uni"] = httpx.ConnectError("down")
    text = summary.as_text(summary.gather(MORNING))
    assert text.endswith("Could not be read: Uni calendar.")

    summary.ask_again()
    google["Main"] = httpx.ConnectError("down")
    facts = summary.gather(MORNING)
    assert facts["events"]["state"] == "failed"
    assert summary.as_text(facts).endswith("Google Calendar could not be read.")


def test_google_is_asked_once_for_pages_opened_together(google):
    google["Main"] = [timed("Lecture", "10:00", "11:00")]
    for _ in range(3):
        summary.gather(MORNING)
    assert google.calls == 1
    # What is over leaves the list without another look, and a new day has one.
    assert titles(summary.gather(MORNING.replace(hour=12))) == []
    summary.gather(MORNING + timedelta(days=1))
    assert google.calls == 2


# -- due dates ----------------------------------------------------------------


def test_due_entries_are_today_or_overdue(home):
    lists = get_quick_lists()
    lists.add("Later", due_on=TODAY + timedelta(days=1))
    lists.add("Undated")
    lists.add("Essay", due_on=TODAY)
    rent = lists.add("Pay rent", due_on=TODAY - timedelta(days=4))
    done = lists.add("Done", due_on=TODAY)
    lists.complete(done.id)
    facts = summary.gather(MORNING)
    assert [i["title"] for i in facts["due"]["items"]] == ["Pay rent", "Essay"]
    assert facts["due"]["items"][0]["id"] == rent.id
    assert summary.as_text(facts) == (
        "Today, Tue 22 Dec\nDue today: Essay\nOverdue: Pay rent"
    )


def test_looking_does_not_create_the_lists_database(home):
    assert summary.gather(MORNING)["due"] == {"state": "ok", "items": []}
    assert list(home.rglob("*.db")) == []


# -- weather ------------------------------------------------------------------


@pytest.mark.parametrize(
    "hours, text",
    [
        # From 08:00 on, so the colder night before does not count.
        ([(1, 0, 0)] * 8 + [(6, 3, 5)] * 8 + [(11, 3, 5)] * 8, "Overcast, 6 to 11°C"),
        (
            [(6, 3, 0)] * 13 + [(9, 61, 80)] * 4 + [(7, 3, 10)] * 7,
            "Light rain, 6 to 9°C, rain likely 13:00 to 17:00",
        ),
        ([(6, 61, 80)] * 24, "Light rain, 6°C, rain likely"),
        ([(6, 3, 35)] * 24, "Overcast, 6°C, rain possible"),
        ([(0, 73, 90)] * 24, "Snow, 0°C, snow likely"),
        ([(6, 3, 0, 52)] * 24, "Overcast, 6°C, gusts up to 52 mph"),
    ],
)
def test_the_weather_in_a_few_words(hours, text):
    assert weather.outlook_today(forecast(*hours)) == text


def test_no_figures_for_today_is_not_a_forecast(home, monkeypatch):
    write_config(home, '[tools.weather]\ndefault_location = "Bristol"\n')
    for body in ({}, forecast(), weather.WeatherServiceError("busy")):
        summary.ask_again()
        with_weather(monkeypatch, body)
        assert summary.weather_today()["state"] == "failed"
    # A busy service is left alone for a while, unless the town changes.
    with_weather(monkeypatch, forecast(*[(6, 3, 0)] * 24))
    assert summary.weather_today()["state"] == "failed"
    write_config(home, '[tools.weather]\ndefault_location = "Bath"\n')
    assert summary.weather_today()["state"] == "ok"


def test_without_a_town_no_weather_is_looked_up(home):
    facts = summary.gather(MORNING)
    assert facts["weather"]["state"] == "no_place"
    assert summary.as_text(facts) == ""


def test_an_empty_day_is_called_empty_only_when_the_calendar_was_read(
    google, home, monkeypatch
):
    write_config(home, '[tools.weather]\ndefault_location = "Bristol"\n')
    with_weather(monkeypatch, forecast(*[(6, 3, 0)] * 24))
    assert summary.as_text(summary.gather(MORNING)) == (
        "Today, Tue 22 Dec\nNothing in your calendar and nothing due.\nOvercast, 6°C"
    )
    monkeypatch.setattr(calendar, "connected_path", lambda *_: "")
    assert summary.as_text(summary.gather(MORNING)) == (
        "Today, Tue 22 Dec\nOvercast, 6°C"
    )


# -- the dashboard's side -----------------------------------------------------


@pytest.fixture
def client(home):
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as test_client:
        yield test_client


def test_it_is_off_and_looks_nothing_up_until_switched_on(client, monkeypatch):
    monkeypatch.setattr(summary, "gather", lambda: pytest.fail("looked something up"))
    assert client.get("/v1/daily/summary").json() == {"enabled": False}
    assert client.get("/v1/daily/summary/settings").json() == {
        "enabled": False,
        "in_koi": True,
        "place": "",
        "calendar_connected": False,
    }


def test_the_switch_works_at_once_and_keeps_the_rest_of_the_file(client, home):
    before = '# mine\n[digest]\nschedule = "0 7 * * *"  # early\n'
    write_config(home, before)
    answer = client.put("/v1/daily/summary/settings", json={"enabled": True})
    assert answer.json()["enabled"] is True
    assert (home / "config.toml").read_text() == before + "summary = true\n"
    assert client.get("/v1/daily/summary").json()["enabled"] is True
    assert load_config().digest.summary is True
    # The spoken digest has its own switch.
    assert load_config().digest.enabled is False
    client.put("/v1/daily/summary/settings", json={"enabled": False})
    assert client.get("/v1/daily/summary").json() == {"enabled": False}


def test_events_reach_the_page_as_local_times(client, home, google):
    write_config(home, "[digest]\nsummary = true\n")
    now = datetime.now()
    google["Main"] = [
        all_day("All day", str(now.date()), str(now.date() + timedelta(days=1)))
    ]
    got = client.get("/v1/daily/summary").json()
    assert got["day"] == str(now.date())
    assert got["events"]["items"][0]["start"] == f"{now.date()}T00:00:00"


def test_a_town_is_saved_only_when_it_is_a_place(client, home, monkeypatch):
    found = {"name": "Bristol", "admin1": "England", "country": "United Kingdom"}
    places = {"Bristol": found, "Blorp": None}
    monkeypatch.setattr(weather, "find_place", places.get)

    def put(place):
        return client.put("/v1/daily/summary/settings", json={"place": place})

    saved = put(" Bristol ").json()
    assert saved["place"] == "Bristol"
    assert saved["found"] == "Bristol, England, United Kingdom"
    for wrong in ("Blorp", "x" * 121, "Bris\ntol"):
        assert put(wrong).status_code == 422

    def busy(_):
        raise weather.WeatherServiceError("busy")

    monkeypatch.setattr(weather, "find_place", busy)
    assert put("Bath").status_code == 502
    assert summary.home_place() == "Bristol"
    # Removing the town needs no lookup.
    assert put("").json()["place"] == ""


def test_a_file_that_cannot_be_read_is_left_alone(client, home):
    write_config(home, "[digest\n")
    answer = client.put("/v1/daily/summary/settings", json={"enabled": True})
    assert answer.status_code == 500
    assert (home / "config.toml").read_text() == "[digest\n"


# -- Koi ----------------------------------------------------------------------


class Koi:
    """A summary service with a clock to set and a buddy that comes and goes."""

    def __init__(self):
        self.now = MORNING
        self.there = True
        self.said = []
        bus = EventBus()
        bus.subscribe(EventType.MORNING_SUMMARY, lambda e: self.said.append(e.data))
        self.bus = bus
        self.service = self.start()

    def start(self):
        return summary.MorningSummary(
            self.bus, can_be_shown=lambda: self.there, clock=lambda: self.now
        )


@pytest.fixture
def koi(home):
    write_config(home, "[digest]\nsummary = true\n")
    get_quick_lists().add("Essay", due_on=TODAY)
    return Koi()


def test_koi_shows_it_once_a_day(koi):
    assert koi.service.check()
    assert koi.said == [
        {"text": "Today, Tue 22 Dec\nDue today: Essay", "note": "Morning summary"}
    ]
    assert not koi.service.check()
    # Nor after Jarvis restarts, until the next morning.
    assert not koi.start().check()
    koi.now += timedelta(days=1)
    assert koi.service.check()
    assert koi.said[-1]["text"].endswith("Overdue: Essay")


@pytest.mark.parametrize(
    "hour, shown", [(5, False), (6, True), (14, True), (15, False)]
)
def test_koi_shows_it_in_the_morning(koi, hour, shown):
    koi.now = koi.now.replace(hour=hour, minute=0)
    assert koi.service.check() is shown


def test_it_waits_for_koi(koi):
    koi.there = False
    assert not koi.service.check()
    koi.there = True
    assert koi.service.check()


@pytest.mark.parametrize(
    "settings", ["", "summary = false", "summary = true\nsummary_in_koi = false"]
)
def test_koi_says_nothing_when_switched_off(koi, home, settings):
    write_config(home, f"[digest]\n{settings}\n")
    assert not koi.service.check()
    assert koi.said == []


def test_koi_stays_quiet_with_nothing_to_say(koi, home):
    get_quick_lists().complete(1)
    assert not koi.service.check()
    assert koi.said == []


def test_koi_waits_a_little_for_the_network(koi, google):
    google["Main"] = httpx.ConnectError("no network yet")
    assert not koi.service.check()
    google["Main"] = [timed("Lecture", "10:00", "11:00")]
    summary.ask_again()
    assert koi.service.check()
    assert "10:00 Lecture" in koi.said[0]["text"]


def test_koi_says_what_is_missing_when_it_stays_missing(koi, google):
    google["Main"] = httpx.ConnectError("no network")
    shown = [koi.service.check() for _ in range(summary.TRIES)]
    assert shown == [False] * (summary.TRIES - 1) + [True]
    assert "Google Calendar could not be read." in koi.said[0]["text"]


def test_only_a_client_that_asks_for_it_gets_it():
    app, bus = FastAPI(), EventBus()
    ws = create_ws_router(bus)
    app.include_router(ws)
    with TestClient(app) as client:
        with client.websocket_connect("/v1/agents/events?reminders=1") as older:
            assert not ws.summary_can_be_shown()
            with client.websocket_connect(
                "/v1/agents/events?reminders=1&summary=1"
            ) as koi:
                assert ws.summary_can_be_shown()
                bus.publish(EventType.MORNING_SUMMARY, {"text": "Today"})
                bus.publish(EventType.REMINDER_DUE, {"text": "tea"})
                assert koi.receive_json()["type"] == "morning_summary"
                assert older.receive_json()["type"] == "reminder_due"
        deadline = time.monotonic() + 2
        while ws.summary_can_be_shown() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not ws.summary_can_be_shown()


def test_the_shown_day_is_noted_without_what_was_said(koi, home):
    koi.service.check()
    noted = json.loads((home / "morning-summary.json").read_text())
    assert noted == {"shown_on": "2026-12-22"}
