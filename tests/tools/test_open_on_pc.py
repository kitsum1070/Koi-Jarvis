"""Tests for open_on_pc. Nothing is launched: the launcher is a fake."""

from __future__ import annotations

import pytest

from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
from openjarvis.tools import _desktop_process as proc_util
from openjarvis.tools.open_on_pc import Opener, clean_target, match_app

APPS = [
    {"name": "Spotify", "id": "C:\\Spotify.exe"},
    {"name": "Visual Studio Code", "id": "Microsoft.VisualStudioCode"},
    {"name": "Claude", "id": "Claude_x!Claude"},
    {"name": "Uninstall Spotify", "id": "uninstall"},
    {"name": "Microsoft Teams", "id": "MSTeams!MSTeams"},
    {"name": "Steam Support Center", "id": "http://support.steampowered.com/"},
]


def opener(launched=None, **kw):
    return Opener(
        apps=lambda: APPS,
        launcher=(launched.append if launched is not None else lambda t: None),
        raiser=lambda before, hint: "New window",
        windows=lambda: {},
        settings=kw.get("settings", {}),
    )


@pytest.mark.parametrize(
    "raw, cleaned",
    [
        ("open spotify please", "spotify"),
        ("my downloads folder", "downloads"),
        ("the Spotify app", "spotify"),
        ("bluetooth settings", "bluetooth settings"),
    ],
)
def test_clean_target(raw, cleaned):
    assert clean_target(raw).lower() == cleaned


@pytest.mark.parametrize(
    "query, name",
    [
        ("spotify", "Spotify"),
        ("vs code", "Visual Studio Code"),
        ("teams", "Microsoft Teams"),
        ("spotfy", "Spotify"),
        ("pod bay doors", None),
    ],
)
def test_match_app(query, name):
    app = match_app(query, APPS)
    assert (app["name"] if app else None) == name


def test_resolve_kinds(tmp_path):
    o = opener()
    assert o.resolve("youtube")[0].kind == "website"
    assert o.resolve("bbc.co.uk")[0].value == "https://bbc.co.uk"
    assert o.resolve("bluetooth settings")[0].value == "ms-settings:bluetooth"
    assert o.resolve("settings")[0].label == "Settings"
    assert o.resolve(str(tmp_path))[0].kind == "folder"
    doc = tmp_path / "notes.pdf"
    doc.write_text("x")
    assert o.resolve(str(doc))[0].kind == "file"
    # Other suites reload the tool modules to re-register them, which replaces
    # the Target class, so compare fields rather than class identity.
    app = o.resolve("spotify")[0]
    assert (app.kind, app.value, app.label) == ("app", "C:\\Spotify.exe", "Spotify")


@pytest.mark.parametrize(
    "name",
    [
        "run.exe",
        "script.ps1",
        "tool.py",
        "link.lnk",
        "x.bat",
        "budget.xlsm",
        "report.docm",
        "help.chm",
        "server.rdp",
        "query.iqy",
    ],
)
def test_programs_are_never_opened_as_files(tmp_path, name):
    path = tmp_path / name
    path.write_text("x")
    target, problem = opener().resolve(str(path))
    assert target is None and "program or script" in problem


@pytest.mark.parametrize(
    "path",
    [r"\\fileserver\share\slides.pdf", "//fileserver/share/slides.pdf"],
)
def test_network_paths_are_refused_before_any_lookup(monkeypatch, path):
    def no_lookup(*_a, **_k):
        raise AssertionError("a network path must not be looked up")

    monkeypatch.setattr("openjarvis.tools.open_on_pc.Path.exists", no_lookup)
    launched: list = []
    target, problem = opener(launched).resolve(path)
    assert target is None and "other computers" in problem
    assert launched == []


def test_unknown_target_is_reported(monkeypatch):
    monkeypatch.setattr(
        "openjarvis.tools.open_on_pc.find_files", lambda words, roots: []
    )
    target, problem = opener().resolve("the pod bay doors")
    assert target is None and "Could not find" in problem


def test_several_files_ask_which(monkeypatch, tmp_path):
    files = [tmp_path / "a nlp.md", tmp_path / "b nlp.md"]
    monkeypatch.setattr(
        "openjarvis.tools.open_on_pc.find_files", lambda words, roots: files
    )
    target, problem = opener().resolve("nlp brief")
    assert target is None and "More than one file" in problem


def test_open_launches_and_reports(monkeypatch):
    monkeypatch.setattr(proc_util, "IS_WINDOWS", True)
    launched = []
    ok, text = opener(launched).open("spotify")
    assert ok and launched[0].kind == "app" and "in front" in text


def test_resolve_exact_is_strict():
    o = opener()
    assert o.resolve_exact("spotify").label == "Spotify"
    assert o.resolve_exact("claude session") is None
    assert o.resolve_exact("steam support center") is None  # a web link, not an app


def test_capability():
    assert DEFAULT_TOOL_CAPABILITIES["open_on_pc"] == ["code:execute"]
