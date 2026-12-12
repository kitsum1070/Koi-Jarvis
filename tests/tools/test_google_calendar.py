"""Tests for the live Google Calendar tool (date parsing and formatting)."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest

from openjarvis.tools import google_calendar as gc

# Monday 30 November 2026
TODAY = date(2026, 11, 30)


@pytest.mark.parametrize(
    "when, first, last",
    [
        ("today", TODAY, TODAY),
        ("", TODAY, TODAY),
        ("tomorrow", date(2026, 12, 1), date(2026, 12, 1)),
        ("Friday", date(2026, 12, 4), date(2026, 12, 4)),
        ("on friday afternoon?", date(2026, 12, 4), date(2026, 12, 4)),
        ("this evening", TODAY, TODAY),
        ("tomorrow morning", date(2026, 12, 1), date(2026, 12, 1)),
        ("monday", TODAY, TODAY),
        ("next monday", date(2026, 12, 7), date(2026, 12, 7)),
        ("this week", TODAY, date(2026, 12, 6)),
        ("next week", date(2026, 12, 7), date(2026, 12, 13)),
        ("this weekend", date(2026, 12, 5), date(2026, 12, 6)),
        ("next 7 days", TODAY, date(2026, 12, 6)),
        ("1 december", date(2026, 12, 1), date(2026, 12, 1)),
        ("Dec 25th", date(2026, 12, 25), date(2026, 12, 25)),
        ("3 november", date(2027, 11, 3), date(2027, 11, 3)),
        ("2027-01-11", date(2027, 1, 11), date(2027, 1, 11)),
    ],
)
def test_parse_when(when, first, last):
    if first is None:
        with pytest.raises(gc.WhenParseError):
            gc.parse_when(when, TODAY)
        return
    assert gc.parse_when(when, TODAY) == (first, last)


def test_parse_when_rejects_nonsense():
    with pytest.raises(gc.WhenParseError):
        gc.parse_when("blorp", TODAY)
    with pytest.raises(gc.WhenParseError):
        gc.parse_when("2026-02-30", TODAY)


def test_format_timed_event():
    event = {
        "summary": "Lecture",
        "location": "LT 20",
        "start": {"dateTime": "2026-12-01T11:00:00+00:00"},
        "end": {"dateTime": "2026-12-01T12:00:00+00:00"},
    }
    line = gc.format_event(event, "Uni", TODAY)
    assert line.startswith("Tue 1 Dec (tomorrow), ")
    assert "Lecture at LT 20 [Uni]" in line


def test_format_multi_day_all_day_event():
    event = {
        "summary": "Paris",
        "start": {"date": "2026-12-03"},
        "end": {"date": "2026-12-06"},
    }
    line = gc.format_event(event, "", TODAY)
    assert line == "Thu 3 Dec to Sat 5 Dec, all day: Paris"


def test_not_connected(tmp_path):
    creds = tmp_path / "gcalendar.json"
    creds.write_text(json.dumps({"client_id": "x", "client_secret": "y"}))
    result = gc.GoogleCalendarEventsTool(credentials_path=str(creds)).execute(
        when="tomorrow"
    )
    assert not result.success
    assert "not connected" in result.content


def test_execute_lists_events_in_order(tmp_path, monkeypatch):
    creds = tmp_path / "gcalendar.json"
    creds.write_text(json.dumps({"access_token": "tok"}))
    calls = []

    def fake_calendars(token, page_token=""):
        assert token == "tok"
        return {
            "items": [
                {"id": "primary", "primary": True, "summary": "me"},
                {"id": "uni", "summary": "Uni"},
                {"id": "hidden", "summary": "Hidden", "selected": False},
            ]
        }

    def fake_events(token, cal_id, time_min, time_max, query, page_token=""):
        calls.append((cal_id, query))
        if cal_id == "primary":
            return {
                "items": [
                    {
                        "summary": "Dentist",
                        "start": {"dateTime": "2026-12-01T15:00:00+00:00"},
                        "end": {"dateTime": "2026-12-01T15:30:00+00:00"},
                    },
                    {
                        "status": "cancelled",
                        "summary": "Gone",
                        "start": {"date": "2026-12-01"},
                    },
                ]
            }
        return {
            "items": [
                {
                    "summary": "Lecture",
                    "start": {"dateTime": "2026-12-01T11:00:00+00:00"},
                    "end": {"dateTime": "2026-12-01T12:00:00+00:00"},
                }
            ]
        }

    monkeypatch.setattr(gc, "_api_calendars", fake_calendars)
    monkeypatch.setattr(gc, "_api_events", fake_events)
    result = gc.GoogleCalendarEventsTool(credentials_path=str(creds)).execute(
        query="  "
    )
    assert result.success
    assert [c[0] for c in calls] == ["primary", "uni"]
    lines = result.content.splitlines()[1:]
    assert "Lecture" in lines[0] and "[Uni]" in lines[0]
    assert "Dentist" in lines[1] and "[" not in lines[1]
    assert "Gone" not in result.content


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def _status_error(code):
    request = httpx.Request("GET", "https://www.googleapis.com/calendar/v3/x")
    response = httpx.Response(code, request=request)
    return httpx.HTTPStatusError(f"{code}", request=request, response=response)


def _timed(summary, hour, day="2026-12-01"):
    return {
        "summary": summary,
        "start": {"dateTime": f"{day}T{hour:02d}:00:00+00:00"},
        "end": {"dateTime": f"{day}T{hour:02d}:30:00+00:00"},
    }


def _connected(tmp_path):
    creds = tmp_path / "gcalendar.json"
    creds.write_text(json.dumps({"access_token": "tok"}))
    return gc.GoogleCalendarEventsTool(credentials_path=str(creds))


def test_calendar_id_with_hash_stays_in_the_path(monkeypatch):
    # Holiday and birthday calendars have ids such as
    # "en.uk#holiday@group.v.calendar.google.com"; a raw "#" starts a URL
    # fragment, so the request would go to calendars/en.uk instead.
    seen = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        seen["url"] = httpx.URL(url)
        seen["params"] = params
        return _FakeResponse({"items": []})

    monkeypatch.setattr(gc.httpx, "get", fake_get)
    cal_id = "en.uk#holiday@group.v.calendar.google.com"
    gc._api_events("tok", cal_id, "a", "b", "", page_token="p2")
    assert seen["url"].path == f"/calendar/v3/calendars/{cal_id}/events"
    assert seen["url"].fragment == ""
    assert seen["params"]["pageToken"] == "p2"


def test_calendar_list_passes_page_token(monkeypatch):
    seen = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        seen["params"] = params or {}
        return _FakeResponse({"items": []})

    monkeypatch.setattr(gc.httpx, "get", fake_get)
    gc._api_calendars("tok", page_token="c2")
    assert seen["params"]["pageToken"] == "c2"


def test_one_failing_calendar_keeps_the_others(tmp_path, monkeypatch):
    def fake_calendars(token, page_token=""):
        return {
            "items": [
                {"id": "primary", "primary": True, "summary": "me"},
                {"id": "en.uk#holiday", "summary": "Holidays"},
            ]
        }

    def fake_events(token, cal_id, time_min, time_max, query, page_token=""):
        if cal_id == "en.uk#holiday":
            raise _status_error(404)
        return {"items": [_timed("Lecture", 11)]}

    monkeypatch.setattr(gc, "_api_calendars", fake_calendars)
    monkeypatch.setattr(gc, "_api_events", fake_events)
    result = _connected(tmp_path).execute(when="tomorrow")
    assert result.success
    lines = result.content.splitlines()
    assert "Lecture" in lines[1]
    # Listed as an item: the small model skipped a closing remark.
    assert lines[2] == (
        "- Holidays calendar: could not be read (HTTP 404), so its events are unknown"
    )
    assert "reconnect" not in result.content
    assert result.metadata["missing"] == ["Holidays"]
    assert result.metadata["count"] == 1


def test_failing_calendar_with_no_other_events_is_not_reported_as_free(
    tmp_path, monkeypatch
):
    def fake_calendars(token, page_token=""):
        return {
            "items": [
                {"id": "primary", "primary": True, "summary": "me"},
                {"id": "uni", "summary": "Uni"},
            ]
        }

    def fake_events(token, cal_id, time_min, time_max, query, page_token=""):
        if cal_id == "uni":
            raise httpx.ConnectTimeout("slow")
        return {"items": []}

    monkeypatch.setattr(gc, "_api_calendars", fake_calendars)
    monkeypatch.setattr(gc, "_api_events", fake_events)
    result = _connected(tmp_path).execute(when="tomorrow")
    assert result.success
    first, second = result.content.splitlines()
    assert first.startswith("The Uni calendar could not be read (ConnectTimeout)")
    assert second.startswith("No events for ")
    assert second.endswith("(tomorrow) in the other calendars.")


def test_every_calendar_failing_is_an_error(tmp_path, monkeypatch):
    def fake_calendars(token, page_token=""):
        return {"items": [{"id": "primary", "primary": True}, {"id": "uni"}]}

    def fake_events(token, cal_id, time_min, time_max, query, page_token=""):
        raise _status_error(500)

    monkeypatch.setattr(gc, "_api_calendars", fake_calendars)
    monkeypatch.setattr(gc, "_api_events", fake_events)
    result = _connected(tmp_path).execute(when="tomorrow")
    assert not result.success
    assert "could not be read" in result.content
    assert "HTTP 500" in result.content


def test_expired_sign_in_still_fails_the_whole_answer(tmp_path, monkeypatch):
    from openjarvis.connectors.google_auth import GoogleAuthError

    def fake_calendars(token, page_token=""):
        return {"items": [{"id": "primary", "primary": True}, {"id": "uni"}]}

    def fake_events(token, cal_id, time_min, time_max, query, page_token=""):
        raise GoogleAuthError("refresh failed")

    monkeypatch.setattr(gc, "_api_calendars", fake_calendars)
    monkeypatch.setattr(gc, "_api_events", fake_events)
    result = _connected(tmp_path).execute(when="tomorrow")
    assert not result.success
    assert "reconnect" in result.content


def test_events_and_calendars_follow_next_page_token(tmp_path, monkeypatch):
    calendar_pages = {
        "": {"items": [{"id": "primary", "primary": True}], "nextPageToken": "c2"},
        "c2": {"items": [{"id": "uni", "summary": "Uni"}]},
    }
    event_pages = {
        ("primary", ""): {
            "items": [_timed(f"Lab {i}", 9) for i in range(30)],
            "nextPageToken": "e2",
        },
        ("primary", "e2"): {"items": [_timed(f"Talk {i}", 10) for i in range(15)]},
        ("uni", ""): {"items": [_timed("Lecture", 8)]},
    }

    def fake_calendars(token, page_token=""):
        return calendar_pages[page_token]

    def fake_events(token, cal_id, time_min, time_max, query, page_token=""):
        return event_pages[(cal_id, page_token)]

    monkeypatch.setattr(gc, "_api_calendars", fake_calendars)
    monkeypatch.setattr(gc, "_api_events", fake_events)
    result = _connected(tmp_path).execute(when="tomorrow")
    assert result.success
    assert result.metadata["count"] == 46
    assert "Lecture" in result.content.splitlines()[1]
    assert "(6 more not shown" in result.content


def test_page_cap_reports_a_lower_bound(tmp_path, monkeypatch):
    monkeypatch.setattr(gc, "_MAX_PAGES", 2)

    def fake_calendars(token, page_token=""):
        return {"items": [{"id": "primary", "primary": True}]}

    def fake_events(token, cal_id, time_min, time_max, query, page_token=""):
        return {
            "items": [_timed(f"Lab {i}", 9) for i in range(25)],
            "nextPageToken": "again",
        }

    monkeypatch.setattr(gc, "_api_calendars", fake_calendars)
    monkeypatch.setattr(gc, "_api_events", fake_events)
    result = _connected(tmp_path).execute(when="tomorrow")
    assert result.metadata["count"] == 50
    assert "(at least 10 more not shown" in result.content


def test_capabilities_are_declared():
    from openjarvis.security.capabilities import canonical_tool_capabilities

    tool = gc.GoogleCalendarEventsTool()
    assert tool.spec.required_capabilities == ["network:fetch"]
    assert canonical_tool_capabilities(tool) == ["network:fetch"]
