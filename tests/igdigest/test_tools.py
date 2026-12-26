"""Agent tools for the collection, used from chat and channels."""

from __future__ import annotations

import pytest

from openjarvis.igdigest import service
from openjarvis.security.capabilities import (
    DEFAULT_TOOL_CAPABILITIES,
    canonical_tool_capabilities,
)
from openjarvis.tools.igdigest_tools import (
    IgDigestListTool,
    IgDigestMarkWatchedTool,
    IgDigestRateTool,
    IgDigestRemoveTool,
    IgDigestRunDailyTool,
    IgDigestUndoRemoveTool,
)

from .conftest import make_item

TOOLS = [
    IgDigestListTool,
    IgDigestRemoveTool,
    IgDigestUndoRemoveTool,
    IgDigestMarkWatchedTool,
    IgDigestRateTool,
    IgDigestRunDailyTool,
]


@pytest.fixture()
def tool_store(settings, monkeypatch):
    monkeypatch.setattr(service, "load_settings", lambda overrides=None: settings)
    service.reset_store()
    s = service.get_store(settings)
    s.add_items(
        [
            make_item(
                "ToolSalm1",
                "Silver",
                category="Cooking",
                title="Honey garlic salmon recipe",
            ),
            make_item(
                "ToolRice1",
                "Gold",
                category="Cooking",
                title="Rinse rice for fluffier grains",
            ),
            make_item(
                "ToolRice2",
                "Bronze",
                category="Cooking",
                title="Fried rice with leftover rice",
            ),
        ]
    )
    yield s
    service.reset_store()


def test_remove_by_description_and_undo(tool_store):
    res = IgDigestRemoveTool().execute(query="the salmon recipe reel")
    assert res.success and "ToolSalm1" in res.content and "7 days" in res.content
    assert tool_store.get("ToolSalm1")["removed_at"]
    undo = IgDigestUndoRemoveTool().execute()
    assert undo.success and "ToolSalm1" in undo.content
    assert tool_store.get("ToolSalm1")["removed_at"] is None


def test_a_reel_is_known_by_its_title(tool_store):
    assert IgDigestRemoveTool().known_as(id="ToolSalm1") == "Honey garlic salmon recipe"
    assert IgDigestRateTool().known_as(query="salmon") == "Honey garlic salmon recipe"
    assert IgDigestRemoveTool().known_as(query="rice") == ""
    assert IgDigestRemoveTool().known_as() == ""


def test_remove_ambiguous_asks_instead(tool_store):
    res = IgDigestRemoveTool().execute(query="rice")
    assert not res.success and "Several reels match" in res.content
    assert all(r["removed_at"] is None for r in tool_store.list())
    none = IgDigestRemoveTool().execute(query="knitting")
    assert not none.success and "No reel" in none.content
    assert not IgDigestRemoveTool().execute().success


def test_list_mark_watched_and_rate(tool_store):
    import json

    data = json.loads(
        IgDigestListTool().execute(verdicts="gold,silver", unwatched=True).content
    )
    assert [r["id"] for r in data["reels"]] == ["ToolRice1", "ToolSalm1"]
    assert IgDigestMarkWatchedTool().execute(id="ToolRice1").success
    data = json.loads(
        IgDigestListTool().execute(verdicts="gold,silver", unwatched=True).content
    )
    assert [r["id"] for r in data["reels"]] == ["ToolSalm1"]
    assert IgDigestRateTool().execute(id="ToolSalm1", rating="up").success
    assert tool_store.get("ToolSalm1")["rating"] == "up"
    assert not IgDigestRateTool().execute(id="ToolSalm1", rating="great").success
    found = json.loads(IgDigestListTool().execute(query="leftover").content)
    assert found["count"] == 1 and found["reels"][0]["url"].endswith("/ToolRice2/")


def test_capability_inventory_covers_every_tool():
    for cls in TOOLS:
        tool = cls()
        name = tool.spec.name
        assert name in DEFAULT_TOOL_CAPABILITIES
        assert canonical_tool_capabilities(tool) == list(
            DEFAULT_TOOL_CAPABILITIES[name]
        )
    assert "code:execute" in DEFAULT_TOOL_CAPABILITIES["igdigest_run_daily"]
    assert DEFAULT_TOOL_CAPABILITIES["igdigest_list"] == ["memory:read"]


def test_operator_manifest_matches_tool_capabilities():
    from pathlib import Path

    from openjarvis.operators.loader import load_operator

    path = (
        Path(__file__).parents[2]
        / "src"
        / "openjarvis"
        / "operators"
        / "data"
        / "ig_digest.toml"
    )
    m = load_operator(path)
    assert m.schedule_type == "cron" and m.schedule_value == "0 9 * * *"
    assert "igdigest_run_daily" in m.tools
    needed = {
        str(c.value if hasattr(c, "value") else c)
        for t in m.tools
        if t in DEFAULT_TOOL_CAPABILITIES
        for c in DEFAULT_TOOL_CAPABILITIES[t]
    }
    assert needed <= set(m.required_capabilities)


def test_run_daily_follows_the_schedule_unless_forced(
    tool_store, settings, monkeypatch
):
    import subprocess

    import openjarvis.igdigest.settings as settings_mod

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(settings_mod, "load_settings", lambda overrides=None: settings)
    tool = IgDigestRunDailyTool()
    assert tool.execute().success
    assert tool.execute(force=True).success
    assert calls[0][-2:] == ["daily", "--scheduled"]
    assert calls[1][-1] == "daily"
