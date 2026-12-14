"""Fork features read their own config.toml tables, honouring OPENJARVIS_CONFIG."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from openjarvis.core import user_config

CONFIG = """
[voiceclip]
port = 9443
claude_folders = ["D:\\\\work"]

[lyrics]
providers = ["local"]

[reminders]
sound = false

[igdigest]
username = "someone"

[tools.open_on_pc]
folders = { notes = "D:\\\\notes" }

[tools.coding_session]
command = "claude-dev"
"""


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "custom.toml"
    path.write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv("OPENJARVIS_CONFIG", str(path))
    return path


def test_config_file_follows_the_environment(config: Path) -> None:
    assert user_config.config_file() == config


def test_config_file_expands_the_home_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENJARVIS_CONFIG", "~/jarvis.toml")
    assert user_config.config_file() == Path.home() / "jarvis.toml"


def test_config_file_defaults_to_the_jarvis_home(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENJARVIS_CONFIG", raising=False)
    assert user_config.config_file().name == "config.toml"


def test_missing_file_reads_as_empty(tmp_path: Path) -> None:
    assert user_config.read_config(tmp_path / "absent.toml") == {}


def test_broken_file_reads_as_empty_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "broken.toml"
    path.write_text("[lyrics\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="openjarvis.core.user_config"):
        assert user_config.read_config(path) == {}
    assert "Could not read" in caplog.text


def test_section_lookup(config: Path) -> None:
    assert user_config.config_section("reminders") == {"sound": False}
    assert user_config.config_section("tools", "coding_session") == {
        "command": "claude-dev"
    }
    assert user_config.config_section("tools", "absent") == {}
    assert user_config.config_section("reminders", "sound") == {}


def test_voiceclip_reads_the_custom_file(config: Path) -> None:
    from openjarvis.voiceclip.config import load_config

    assert load_config().port == 9443


def test_lyrics_reads_the_custom_file(config: Path) -> None:
    from openjarvis.lyrics.service import lyrics_config

    assert lyrics_config() == {"providers": ["local"]}


def test_reminders_read_the_custom_file(config: Path) -> None:
    from openjarvis.reminders.service import reminder_sound_on

    assert reminder_sound_on() is False


def test_igdigest_reads_the_custom_file(config: Path) -> None:
    from openjarvis.igdigest.settings import load_settings

    assert load_settings().username == "someone"
    assert load_settings({"username": "other"}).username == "other"


def test_open_on_pc_reads_the_custom_file(config: Path) -> None:
    from openjarvis.tools.open_on_pc import _config_section

    assert _config_section() == {"folders": {"notes": "D:\\notes"}}


def test_coding_session_reads_the_custom_file(config: Path) -> None:
    from openjarvis.tools.coding_session import _settings

    section, roots = _settings()
    assert section == {"command": "claude-dev"}
    assert roots == ["D:\\work"]
