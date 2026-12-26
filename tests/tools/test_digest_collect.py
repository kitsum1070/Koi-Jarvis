"""Tests for the digest_collect tool."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from openjarvis.connectors._stubs import Document
from openjarvis.core.registry import ConnectorRegistry, ToolRegistry
from openjarvis.tools.digest_collect import _format_date, _format_time


def test_digest_collect_registered():
    from openjarvis.tools.digest_collect import DigestCollectTool

    ToolRegistry.register_value("digest_collect", DigestCollectTool)
    assert ToolRegistry.contains("digest_collect")


def test_digest_collect_executes():
    from openjarvis.tools.digest_collect import DigestCollectTool

    tool = DigestCollectTool()

    mock_docs = [
        Document(
            doc_id="test-1",
            source="gmail",
            doc_type="email",
            content="Meeting at 3pm",
            title="Team standup",
            author="alice@example.com",
            timestamp=datetime(2026, 4, 1, 10, 0),
        )
    ]

    mock_connector = MagicMock()
    mock_connector.return_value.is_connected.return_value = True
    mock_connector.return_value.sync.return_value = mock_docs

    with patch.object(ConnectorRegistry, "contains", return_value=True):
        with patch.object(ConnectorRegistry, "get", return_value=mock_connector):
            result = tool.execute(sources=["gmail"], hours_back=24)

    assert result.success is True
    assert "=== MESSAGES ===" in result.content
    assert "[gmail id=test-1] From: alice@example.com" in result.content
    assert "Team standup" in result.content
    assert result.metadata["total_items"] == 1


def test_digest_collect_missing_connector():
    from openjarvis.tools.digest_collect import DigestCollectTool

    tool = DigestCollectTool()

    with patch.object(ConnectorRegistry, "contains", return_value=False):
        result = tool.execute(sources=["nonexistent"])

    assert result.success is True  # Partial success
    assert "not available" in result.content


@pytest.mark.parametrize(
    ("moment", "date", "clock"),
    [
        (datetime(2026, 4, 1, 0, 5), "April 1", "12:05 AM"),
        (datetime(2026, 12, 22, 9, 30), "December 22", "9:30 AM"),
        (datetime(2026, 12, 22, 12, 0), "December 22", "12:00 PM"),
        (datetime(2026, 12, 22, 23, 59), "December 22", "11:59 PM"),
    ],
)
def test_dates_and_times_have_no_leading_zero(moment, date, clock):
    assert _format_date(moment) == date
    assert _format_time(moment) == clock


def test_each_calendar_event_names_its_day():
    """The connector also gives later events, which are not today's."""
    from datetime import datetime, timedelta

    from openjarvis.connectors._stubs import Document
    from openjarvis.tools.digest_collect import _format_gcalendar

    now = datetime.now().replace(hour=10, minute=30)

    def line(start, content=""):
        return _format_gcalendar(
            Document("e1", "gcalendar", "event", content, "Seminar", timestamp=start)
        )

    assert "(today), 10:30 AM \u2014 Seminar" in line(now)
    assert "(tomorrow), 10:30 AM" in line(now + timedelta(days=1))
    later = now + timedelta(days=9)
    assert f"{later:%a} {later:%B} {later.day}, 10:30 AM" in line(later)
    whole = line(now, "Title: Seminar\nWhen: 2026-12-22 \u2013 2026-12-23")
    assert whole.endswith("(today), all day \u2014 Seminar")
