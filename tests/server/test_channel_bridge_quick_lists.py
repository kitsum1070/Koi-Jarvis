"""Deterministic quick-list commands and per-channel agents on the bridge."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("fastapi", reason="openjarvis[server] not installed")

from openjarvis.core.events import EventBus
from openjarvis.quick_lists.service import QuickLists
from openjarvis.quick_lists.store import Repository
from openjarvis.server.channel_bridge import ChannelBridge
from openjarvis.server.session_store import SessionStore

from .test_channel_bridge import FakeChannel


@pytest.fixture
def quick_lists(tmp_path):
    repo = Repository.open(tmp_path / "ql.db")
    yield QuickLists(repo, ZoneInfo("Europe/London"))
    repo.close()


@pytest.fixture
def agent():
    mock = MagicMock()
    mock.run.return_value = SimpleNamespace(content="from the agent")
    return mock


@pytest.fixture
def bridge(tmp_path, quick_lists, agent):
    store = SessionStore(db_path=str(tmp_path / "sessions.db"))
    return ChannelBridge(
        channels={"fake": FakeChannel()},
        session_store=store,
        bus=EventBus(),
        deep_research_agent=agent,
        quick_lists=quick_lists,
    )


def test_commands_never_reach_the_agent(bridge, agent) -> None:
    assert bridge.handle_incoming("u", "/add shopping: oat milk", "fake") == (
        "Added #1 oat milk (shopping)"
    )
    assert bridge.handle_incoming("u", "/add Book dentist", "fake") == (
        "Added #2 Book dentist (tasks)"
    )
    assert bridge.handle_incoming("u", "/list shopping", "fake") == (
        "Shopping\n#1 oat milk"
    )
    assert "#2 Book dentist" in bridge.handle_incoming("u", "/due 2 today", "fake")
    assert "due today" in bridge.handle_incoming("u", "/due", "fake")
    assert "No due date" in bridge.handle_incoming("u", "/due 2 none", "fake")
    assert bridge.handle_incoming("u", "/done 1", "fake") == "Done: #1 oat milk"
    assert bridge.handle_incoming("u", "/reopen 1", "fake") == (
        "Reopened #1 oat milk (shopping)"
    )
    assert "Tasks\n#2 Book dentist" in bridge.handle_incoming("u", "/list", "fake")
    agent.run.assert_not_called()


def test_command_word_is_case_insensitive(bridge) -> None:
    assert bridge.handle_incoming("u", "/ADD milk", "fake").startswith("Added #1")


def test_help_lists_quick_list_commands(bridge) -> None:
    reply = bridge.handle_incoming("u", "/help", "fake")
    for command in ("/add [list:] text", "/list [name]", "/due", "/done", "/reopen"):
        assert command in reply
    assert chr(0x2014) not in reply  # no em dashes in user-facing help


def test_plain_text_still_goes_to_the_agent(bridge, agent) -> None:
    assert bridge.handle_incoming("u", "add oat milk to shopping", "fake") == (
        "from the agent"
    )
    agent.run.assert_called_once()


def test_registered_channel_uses_its_own_agent(bridge, agent) -> None:
    other = MagicMock()
    other.run.return_value = SimpleNamespace(content="bound agent")
    channel = FakeChannel()
    bridge.register_channel("telegram", channel, other)
    assert bridge.get_channel("telegram") is channel
    assert bridge.handle_incoming("u", "hello", "telegram") == "bound agent"
    assert bridge.handle_incoming("u", "hello", "fake") == "from the agent"
    assert bridge.unregister_channel("telegram") is channel
    assert bridge.handle_incoming("u", "hello", "telegram") == "from the agent"


def test_unavailable_store_gives_a_clear_reply(tmp_path) -> None:
    broken = MagicMock()
    broken.handle_command.side_effect = RuntimeError("disk is full")
    bridge = ChannelBridge(
        channels={},
        session_store=SessionStore(db_path=str(tmp_path / "s.db")),
        bus=EventBus(),
        quick_lists=broken,
    )
    assert bridge.handle_incoming("u", "/list", "fake") == (
        "Quick lists are unavailable: disk is full"
    )
