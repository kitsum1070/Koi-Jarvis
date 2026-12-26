"""The tool list in config.toml: reading it and switching single tools."""

from __future__ import annotations

import pytest

from openjarvis.cli.serve import _resolve_allowed_tools
from openjarvis.core import tool_selection
from openjarvis.core.config import load_config
from openjarvis.core.tool_selection import (
    DEFAULT_TOOLS,
    FILE_ONLY,
    SWITCHABLE,
    SelectionError,
    change_selection,
    read_selection,
)

CONFIGS = [
    "",
    '[tools]\nenabled = "think,weather"\n',
    '[tools]\nenabled = ["think", "weather"]\n',
    '[tools]\nenabled = []\n[agent]\ntools = "lyrics"\n',
    '[agent]\ntools = "lyrics, think"\n',
    '[agent]\ndefault_tools = "lyrics"\n',
    '[tools]\nenabled = "think"\n[agent]\ntools = "lyrics"\n',
    '[tools.weather]\ndefault_location = "Hong Kong"\n',
]


@pytest.mark.parametrize("text", CONFIGS)
def test_reads_the_same_tools_as_the_server(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")

    names, chosen = read_selection(path)

    assert (set(names), chosen) == _resolve_allowed_tools(load_config(path))


@pytest.mark.parametrize("text", CONFIGS)
def test_a_switched_tool_is_what_the_server_loads_next(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    before, _ = read_selection(path)

    change_selection(path, {"calculator": False, "reminder_set": True})

    allowed, explicit = _resolve_allowed_tools(load_config(path))
    assert allowed == ({*before} - {"calculator"}) | {"reminder_set"}
    assert explicit is True


def test_missing_file_is_created(tmp_path):
    path = tmp_path / "new" / "config.toml"

    assert read_selection(path) == (list(DEFAULT_TOOLS), False)
    change_selection(path, {"weather": True})

    assert read_selection(path) == ([*DEFAULT_TOOLS, "weather"], True)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_the_rest_of_the_file_stays_the_same(tmp_path, newline):
    path = tmp_path / "config.toml"
    text = (
        "# My settings\n"
        "[server]\n"
        "port = 8000  # keep\n"
        "\n"
        "[tools]\n"
        'enabled = "think,custom_tool"  # chosen by hand\n'
        "\n"
        "[tools.open_on_pc]\n"
        'apps = { editor = "D:\\\\Apps\\\\editor.exe" }\n'
        "\n"
        "[voiceclip]\n"
        'claude_folders = ["D:\\\\code"]\n'
    ).replace("\n", newline)
    path.write_bytes(text.encode("utf-8"))

    change_selection(path, {"weather": True})

    assert path.read_bytes().decode("utf-8") == text.replace(
        '"think,custom_tool"', '"think,custom_tool,weather"'
    )
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]


def test_comments_inside_the_list_are_kept(tmp_path):
    path = tmp_path / "config.toml"
    text = (
        "[tools]\n"
        "enabled = [\n"
        "  # Everyday\n"
        '  "think", "weather", "lyrics",\n'
        "  # Reminders\n"
        '  "reminder_set",  # with a sound\n'
        "]\n"
    )
    path.write_text(text, encoding="utf-8")

    change_selection(path, {"weather": False, "calculator": True})

    expected = text.replace(' "weather",', "").replace("\n]", '\n  "calculator",\n]')
    assert path.read_text(encoding="utf-8") == expected


def test_tools_that_were_on_by_default_stay_on(tmp_path):
    path = tmp_path / "config.toml"

    names = change_selection(path, {"weather": True}, implied=["mcp_notes"])

    assert names == [*DEFAULT_TOOLS, "mcp_notes", "weather"]


def test_implied_tools_are_not_added_to_a_chosen_list(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[tools]\nenabled = "think"\n', encoding="utf-8")

    names = change_selection(path, {"weather": True}, implied=["mcp_notes"])

    assert names == ["think", "weather"]


def test_no_change_leaves_the_file_alone(tmp_path):
    path = tmp_path / "config.toml"

    change_selection(path, {"think": True, "weather": False})

    assert not path.exists()


def test_the_last_tool_cannot_be_switched_off(tmp_path):
    path = tmp_path / "config.toml"
    text = '[tools]\nenabled = "think"\n'
    path.write_text(text, encoding="utf-8")

    with pytest.raises(SelectionError):
        change_selection(path, {"think": False})

    assert path.read_text(encoding="utf-8") == text


def test_a_file_with_mistakes_is_not_overwritten(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[tools\nenabled = ", encoding="utf-8")

    with pytest.raises(ValueError):
        change_selection(path, {"weather": True})

    assert path.read_text(encoding="utf-8") == "[tools\nenabled = "


def test_a_failed_save_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    text = '[tools]\nenabled = "think"\n'
    path.write_text(text, encoding="utf-8")

    def fail(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(tool_selection.Path, "replace", fail)
    with pytest.raises(OSError):
        change_selection(path, {"weather": True})

    assert path.read_text(encoding="utf-8") == text
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]


def test_no_tool_is_both_switchable_and_file_only():
    assert not SWITCHABLE.keys() & FILE_ONLY.keys()
