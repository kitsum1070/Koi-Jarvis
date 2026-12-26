"""Toast building, app id registration and the PowerShell call (all faked)."""

from __future__ import annotations

import base64
import subprocess
import sys
import types
from pathlib import Path

import pytest

from openjarvis.reminders import notify


def test_toast_xml_escapes_text_and_picks_the_sound():
    xml = notify.build_toast_xml("A & B", "<go>", "from <me>")
    assert "<text>A &amp; B</text>" in xml and "<text>&lt;go&gt;</text>" in xml
    assert 'placement="attribution">from &lt;me&gt;</text>' in xml
    assert "Notification.Reminder" in xml
    quiet = notify.build_toast_xml("t", "b", silent=True)
    assert '<audio silent="true"/>' in quiet and "attribution" not in quiet


def test_icon_path_finds_the_project_logo(monkeypatch):
    icon = notify._icon_path()
    assert icon is not None and icon.name == "OpenJarvis_Circular_Logo.png"
    monkeypatch.setattr(Path, "is_file", lambda self: False)
    assert notify._icon_path() is None


class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1

    def __init__(self):
        self.keys = {}
        self.path = None

    def CreateKey(self, root, path):
        self.path = (root, path)
        values = self.keys.setdefault(path, {})
        return _Key(values)

    def SetValueEx(self, key, name, reserved, kind, value):
        key.values[name] = value


class _Key:
    def __init__(self, values):
        self.values = values

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_register_app_id_writes_name_and_icon_for_the_current_user(monkeypatch):
    reg = FakeWinreg()
    monkeypatch.setitem(sys.modules, "winreg", reg)
    monkeypatch.setattr(notify, "sys", types.SimpleNamespace(platform="win32"))
    notify.register_app_id()
    root, path = reg.path
    assert root == "HKCU" and path.endswith(notify.APP_ID)
    values = reg.keys[path]
    assert values["DisplayName"] == notify.APP_NAME
    assert values["IconUri"].endswith("OpenJarvis_Circular_Logo.png")


def test_register_app_id_without_an_icon_only_sets_the_name(monkeypatch):
    reg = FakeWinreg()
    monkeypatch.setitem(sys.modules, "winreg", reg)
    monkeypatch.setattr(notify, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setattr(notify, "_icon_path", lambda: None)
    notify.register_app_id()
    assert list(next(iter(reg.keys.values()))) == ["DisplayName"]


def test_register_app_id_does_nothing_off_windows(monkeypatch):
    monkeypatch.setattr(notify, "sys", types.SimpleNamespace(platform="linux"))
    monkeypatch.setitem(sys.modules, "winreg", None)
    notify.register_app_id()


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(notify, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setattr(notify, "register_app_id", lambda: None)


def _fake_run(monkeypatch, stdout=b"shown", stderr=b"", code=0):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return types.SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def _script(cmd):
    return base64.b64decode(cmd[-1]).decode("utf-16-le")


def test_show_toast_passes_xml_app_id_and_a_clean_tag(windows, monkeypatch):
    calls = _fake_run(monkeypatch)
    notify.show_toast("Title", "Body <x>", "foot", tag="id-42 !x", silent=True)
    cmd, kwargs = calls[0]
    script = _script(cmd)
    xml = notify.build_toast_xml("Title", "Body <x>", "foot", silent=True)
    assert base64.b64encode(xml.encode("utf-8")).decode("ascii") in script
    assert notify.APP_ID in script and "id42x" in script
    assert "__XML__" not in script and "__APPID__" not in script
    assert kwargs["timeout"] == notify._TIMEOUT


def test_show_toast_tag_defaults_and_is_capped(windows, monkeypatch):
    calls = _fake_run(monkeypatch)
    notify.show_toast("t", "b")
    assert "reminder" in _script(calls[0][0])
    notify.show_toast("t", "b", tag="a" * 40)
    script = _script(calls[1][0])
    assert "a" * 16 in script and "a" * 17 not in script


def test_show_toast_still_runs_when_registration_fails(windows, monkeypatch):
    def broken():
        raise OSError("registry locked")

    monkeypatch.setattr(notify, "register_app_id", broken)
    calls = _fake_run(monkeypatch)
    notify.show_toast("t", "b")
    assert len(calls) == 1


def test_show_toast_reports_the_script_error(windows, monkeypatch):
    _fake_run(monkeypatch, stdout=b"", stderr=b"first\nsecond", code=1)
    with pytest.raises(RuntimeError, match="first"):
        notify.show_toast("t", "b")


def test_show_toast_requires_the_shown_marker(windows, monkeypatch):
    _fake_run(monkeypatch, stdout=b"hidden")
    with pytest.raises(RuntimeError, match="notification script failed"):
        notify.show_toast("t", "b")


def test_show_toast_off_windows_raises_without_running_anything(monkeypatch):
    monkeypatch.setattr(notify, "sys", types.SimpleNamespace(platform="linux"))
    calls = _fake_run(monkeypatch)
    with pytest.raises(RuntimeError, match="only shown on Windows"):
        notify.show_toast("t", "b")
    assert calls == []


def test_withdraw_toast_names_the_same_tag_group_and_app(windows, monkeypatch):
    calls = _fake_run(monkeypatch, stdout=b"withdrawn")
    notify.withdraw_toast("r-42")
    script = _script(calls[0][0])
    assert f"History.Remove('r42', 'reminders', '{notify.APP_ID}')" in script
    assert "$toast.Group = 'reminders'" in notify._SCRIPT_PATH.read_text("utf-8")


def test_withdraw_toast_reports_a_failure(windows, monkeypatch):
    _fake_run(monkeypatch, stdout=b"", stderr=b"no such type", code=1)
    with pytest.raises(RuntimeError, match="no such type"):
        notify.withdraw_toast("r42")


def test_withdraw_toast_off_windows_raises(monkeypatch):
    monkeypatch.setattr(notify, "sys", types.SimpleNamespace(platform="linux"))
    with pytest.raises(RuntimeError, match="only shown on Windows"):
        notify.withdraw_toast("r42")
