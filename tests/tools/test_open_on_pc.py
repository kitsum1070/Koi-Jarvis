"""Tests for open_on_pc. Nothing is launched: the launcher is a fake."""

from __future__ import annotations

import pytest

from openjarvis.platform import processes as proc_util
from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES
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


CHINESE_APPS = [
    *APPS,
    {"name": "WeChat", "id": "wechat"},
    {"name": "网易云音乐", "id": "netease"},
    {"name": "Calculator", "id": "calc"},
]


@pytest.fixture
def places(tmp_path):
    """A search folder with project folders and files in Chinese and English."""
    for folder in ("論文大綱", "實習報告", "旅行/台北", "OpenJarvis", "OpenJarvis old"):
        (tmp_path / folder).mkdir(parents=True)
    for file in (
        "論文大綱/第一章.docx",
        "實習報告/實習報告 v2.docx",
        "開會筆記.txt",
        "Café menu.pdf",
        "about openjarvis.md",
    ):
        (tmp_path / file).write_text("x", encoding="utf-8")
    return Opener(
        apps=lambda: CHINESE_APPS, settings={"search_folders": [str(tmp_path)]}
    )


@pytest.mark.parametrize(
    "said, kind, label",
    [
        ("論文大綱", "folder", "論文大綱"),
        ("打開我的論文大綱資料夾", "folder", "論文大綱"),
        ("論文大綱個資料夾", "folder", "論文大綱"),
        ("唔該幫我打開實習報告嘅文件夾", "folder", "實習報告"),
        ("台北", "folder", "台北"),
        ("第一章", "file", "第一章.docx"),
        ("開會筆記", "file", "開會筆記.txt"),
        ("cafe menu", "file", "Café menu.pdf"),
        ("the openjarvis folder", "folder", "OpenJarvis"),
        ("openjarvis", "folder", "OpenJarvis"),
        ("about openjarvis", "file", "about openjarvis.md"),
        ("微信", "app", "WeChat"),
        ("打開YouTube", "website", "YouTube"),
    ],
)
def test_finds_names_in_chinese_and_english(places, said, kind, label):
    target, problem = places.resolve(said)
    assert problem == ""
    assert (target.kind, target.label) == (kind, label)


def test_traditional_and_simplified_names_are_the_same(places):
    pytest.importorskip("opencc")
    assert places.resolve("論文大纲")[0].label == "論文大綱"
    assert places.resolve("网易雲音樂")[0].label == "网易云音乐"
    assert places.resolve("計算機")[0].label == "Calculator"
    assert places.resolve("藍牙設定")[0].value == "ms-settings:bluetooth"
    assert places.resolve_exact("網易雲音樂").label == "网易云音乐"
    assert places.resolve_exact("微信").label == "WeChat"
    assert places.resolve_exact("論文大綱") is None


def test_two_folders_ask_which(places):
    target, problem = places.resolve("jarvis folder")
    assert target is None and "More than one folder" in problem


@pytest.mark.parametrize(
    "raw, cleaned",
    [
        ("個人簡歷", "個人簡歷"),
        ("請假信", "請假信"),
        ("開會筆記", "開會筆記"),
        ("幫我打開個人簡歷", "個人簡歷"),
        ("打開「論文大綱」", "論文大綱"),
        ("資料夾", "資料夾"),
        ("D:/我的文件/資料夾", "D:/我的文件/資料夾"),
    ],
)
def test_clean_target_keeps_chinese_names_whole(raw, cleaned):
    assert clean_target(raw) == cleaned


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
