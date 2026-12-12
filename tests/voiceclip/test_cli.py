"""``jarvis voiceclip``: options, --print-url and the public-network guard.

``server.run`` is replaced where a test would otherwise start a real server.
"""

from __future__ import annotations

import sys

import pytest
from click.testing import CliRunner

from openjarvis.cli import cli
from openjarvis.voiceclip import security, server


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(security, "restrict_folder", lambda p: True)
    monkeypatch.setattr(security, "lan_ip", lambda: "192.168.1.23")
    monkeypatch.setattr(server, "lan_ip", lambda: "192.168.1.23")
    return tmp_path.resolve()


@pytest.fixture
def captured(monkeypatch):
    seen = {}

    def fake_run(cfg, *, new_token=False):
        seen["cfg"], seen["new_token"] = cfg, new_token
        return 0

    monkeypatch.setattr(server, "run", fake_run)
    return seen


def test_registered_with_help():
    result = CliRunner().invoke(cli, ["voiceclip", "--help"])
    assert result.exit_code == 0
    for option in (
        "--port",
        "--bind",
        "--public",
        "--engine",
        "--print-url",
        "--debug",
    ):
        assert option in result.output


def test_print_url_shows_the_phone_address(home):
    result = CliRunner().invoke(cli, ["voiceclip", "--print-url", "--port", "9443"])
    assert result.exit_code == 0, result.output
    token = (home / "voiceclip" / "token.txt").read_text(encoding="utf-8").strip()
    assert f"https://192.168.1.23:9443/?k={token}" in result.output
    assert "https://192.168.1.23:9443/ca.crt" in result.output


def test_print_url_uses_the_bind_address(home):
    result = CliRunner().invoke(cli, ["voiceclip", "--print-url", "--bind", "10.0.0.2"])
    assert "https://10.0.0.2:8443/?k=" in result.output


def test_options_reach_the_server(home, captured):
    result = CliRunner().invoke(
        cli,
        [
            "voiceclip", "--port", "9000", "--bind", "192.168.1.23", "--engine",
            "whisper", "--model", "medium", "--no-paste", "--no-force-yue",
            "--language", "yue", "--log", "--save-audio", "--new-token",
            "--jarvis-url", "http://127.0.0.1:8100", "--no-ask",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    cfg = captured["cfg"]
    assert (cfg.port, cfg.bind, cfg.engine, cfg.whisper_model) == (
        9000,
        "192.168.1.23",
        "whisper",
        "medium",
    )
    assert cfg.paste is False and cfg.force_yue is False and cfg.language == "yue"
    assert cfg.log and cfg.save_audio and not cfg.ask_jarvis
    assert cfg.jarvis_url == "http://127.0.0.1:8100"
    assert captured["new_token"] is True


def test_defaults_reach_the_server(home, captured):
    CliRunner().invoke(cli, ["voiceclip"])
    cfg = captured["cfg"]
    assert cfg.port == 8443 and cfg.bind == "0.0.0.0" and not cfg.public
    assert cfg.engine == "sensevoice" and cfg.paste and cfg.ask_jarvis


def test_google_only(home, captured):
    CliRunner().invoke(cli, ["voiceclip", "--google-only", "--public"])
    assert captured["cfg"].engine == "google-only" and captured["cfg"].public


def test_config_file_settings_are_used(home, captured):
    (home / "config.toml").write_text(
        '[voiceclip]\nport = 7443\nbind = "192.168.1.20"\n', encoding="utf-8"
    )
    CliRunner().invoke(cli, ["voiceclip"])
    assert captured["cfg"].port == 7443 and captured["cfg"].bind == "192.168.1.20"


@pytest.mark.skipif(sys.platform != "win32", reason="the server is Windows only")
def test_all_interfaces_need_public(home, monkeypatch):
    """Refuses before binding anything or loading a model."""
    monkeypatch.setattr(server, "bind_server", lambda *a: pytest.fail("must not bind"))
    result = CliRunner().invoke(cli, ["voiceclip"])
    assert result.exit_code == 2
    assert "--public" in result.output


def test_non_windows_is_refused(monkeypatch):
    from openjarvis.voiceclip.config import VoiceClipConfig

    monkeypatch.setattr(server.sys, "platform", "linux")
    assert server.run(VoiceClipConfig(public=True)) == 1


def test_stale_process_detection():
    assert server.is_stale_voiceclip(
        r"C:\x\.venv\Scripts\jarvis.exe voiceclip --public"
    )
    assert server.is_stale_voiceclip("python -m openjarvis.cli voiceclip")
    assert not server.is_stale_voiceclip("python server.py --log --public")
    assert not server.is_stale_voiceclip("code.exe voiceclip-notes.md")
