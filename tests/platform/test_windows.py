"""Windows helpers, against fake user32, PowerShell and netstat."""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import types

import pytest

from openjarvis.platform import windows as win


class FakeUser32:
    def __init__(self, windows=(), *, iconic=False, topmost_ok=True):
        # handle -> (visible, title, class)
        self.windows = dict(windows)
        self.iconic = iconic
        self.topmost_ok = topmost_ok
        self.calls = []

    def IsWindowVisible(self, hwnd):
        return self.windows[hwnd][0]

    def GetWindowTextLengthW(self, hwnd):
        return len(self.windows[hwnd][1])

    def GetWindowTextW(self, hwnd, buf, n):
        buf.value = self.windows[hwnd][1][: n - 1]
        return len(buf.value)

    def GetClassNameW(self, hwnd, buf, n):
        buf.value = self.windows[hwnd][2]
        return len(buf.value)

    def IsIconic(self, hwnd):
        return self.iconic

    def ShowWindow(self, hwnd, cmd):
        self.calls.append(("show", hwnd, cmd))

    def SetWindowPos(self, hwnd, after, x, y, cx, cy, flags):
        self.calls.append(("pos", hwnd, after, flags))
        return self.topmost_ok if after == -1 else True

    def SetForegroundWindow(self, hwnd):
        self.calls.append(("foreground", hwnd))
        return False


@pytest.fixture
def desktop(monkeypatch):
    def install(lib):
        monkeypatch.setattr(win, "IS_WINDOWS", True)
        monkeypatch.setattr(win, "user32", lambda: lib)
        monkeypatch.setattr(win, "_window_handles", lambda _lib: list(lib.windows))
        return lib

    return install


def test_flags_are_zero_off_windows():
    if sys.platform == "win32":
        assert win.hidden_flags() == 0x08000000
        assert win.CREATE_NEW_CONSOLE == 0x10
    else:
        assert win.hidden_flags() == 0
        assert win.CREATE_NEW_CONSOLE == win.CREATE_BREAKAWAY_FROM_JOB == 0


def test_top_windows_keeps_visible_titled_windows_in_order(desktop):
    lib = FakeUser32(
        {
            5: (True, "Voice Clip", "ConsoleWindowClass"),
            6: (True, "", "Shell_TrayWnd"),
            7: (False, "Hidden", "Chrome_WidgetWin_1"),
            8: (True, "   ", "Blank"),
            9: (True, "晴天 - YouTube Music", "MozillaWindowClass"),
        }
    )
    desktop(lib)
    assert win.top_windows() == [
        win.Window(5, "Voice Clip", "ConsoleWindowClass"),
        win.Window(9, "晴天 - YouTube Music", "MozillaWindowClass"),
    ]
    assert win.visible_windows() == {5: "Voice Clip", 9: "晴天 - YouTube Music"}


def test_long_titles_are_read_whole(desktop):
    title = "x" * 900
    desktop(FakeUser32({1: (True, title, "C")}))
    assert win.top_windows()[0].title == title


def test_nothing_is_listed_off_windows(monkeypatch):
    monkeypatch.setattr(win, "IS_WINDOWS", False)
    assert win.top_windows() == []
    assert win.visible_windows() == {}
    assert win.raise_new_window({}, wait=0) is None


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Windows desktop")
def test_real_desktop_lists_windows():
    windows = win.top_windows()
    assert all(isinstance(w, win.Window) and w.title.strip() for w in windows)


def test_raise_window_uses_the_topmost_trick(desktop):
    lib = desktop(FakeUser32(iconic=True))
    assert win.raise_window(42) is True
    assert lib.calls == [
        ("show", 42, 9),
        ("pos", 42, -1, 0x43),
        ("pos", 42, -2, 0x43),
        ("foreground", 42),
    ]


def test_raise_window_reports_failure(desktop):
    lib = desktop(FakeUser32(topmost_ok=False))
    assert win.raise_window(1) is False
    assert ("show", 1, 9) not in lib.calls


def test_raise_window_survives_a_missing_user32(monkeypatch):
    def broken():
        raise OSError("no user32")

    monkeypatch.setattr(win, "user32", broken)
    assert win.raise_window(1) is False


@pytest.fixture
def raising(monkeypatch):
    raised = []
    monkeypatch.setattr(win, "IS_WINDOWS", True)
    monkeypatch.setattr(win, "raise_window", lambda h: raised.append(h) or True)
    monkeypatch.setattr(win.time, "sleep", lambda s: None)
    return raised


def test_raise_new_window_prefers_a_fresh_window_named_by_the_hint(
    raising, monkeypatch
):
    before = {1: "Old"}
    monkeypatch.setattr(
        win,
        "visible_windows",
        lambda: {1: "Old", 2: "Untitled", 3: "Notes - Notepad"},
    )
    assert win.raise_new_window(before, title_hint="notepad") == "Notes - Notepad"
    assert raising == [3]


def test_raise_new_window_waits_for_the_window(raising, monkeypatch):
    seen = iter([{1: "Old"}, {1: "Old"}, {1: "Old", 4: "Calculator"}])
    monkeypatch.setattr(win, "visible_windows", lambda: next(seen))
    assert win.raise_new_window({1: "Old"}, wait=5) == "Calculator"
    assert raising == [4]


def test_raise_new_window_falls_back_to_the_hint(raising, monkeypatch):
    monkeypatch.setattr(win, "visible_windows", lambda: {1: "Inbox - Outlook"})
    assert win.raise_new_window({1: "Inbox - Outlook"}, wait=0, title_hint="Outlook")
    assert raising == [1]
    assert win.raise_new_window({1: "Inbox - Outlook"}, wait=0) is None


def test_raise_new_window_gives_up_when_listing_fails(raising, monkeypatch):
    def broken():
        raise OSError("denied")

    monkeypatch.setattr(win, "visible_windows", broken)
    assert win.raise_new_window({}, wait=0) is None


def _fake_run(monkeypatch, stdout=b"", stderr=b"", code=0, raises=None):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if raises:
            raise raises
        out = (
            stdout.encode()
            if isinstance(stdout, str) and kwargs.get("text") is None
            else stdout
        )
        return types.SimpleNamespace(returncode=code, stdout=out, stderr=stderr)

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_run_powershell_sends_an_encoded_script_hidden(monkeypatch):
    calls = _fake_run(monkeypatch, stdout=b"ok")
    done = win.run_powershell("Get-Date", timeout=7)
    cmd, kwargs = calls[0]
    assert cmd[: len(win.POWERSHELL)] == list(win.POWERSHELL)
    assert cmd[-2] == "-EncodedCommand"
    script = base64.b64decode(cmd[-1]).decode("utf-16-le")
    assert script.startswith("[Console]::OutputEncoding")
    assert script.endswith("Get-Date")
    assert kwargs["timeout"] == 7 and kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["creationflags"] == win.hidden_flags()
    assert done.stdout == b"ok"


def test_powershell_output_decodes_utf8(monkeypatch):
    _fake_run(monkeypatch, stdout="晴天\n".encode())
    assert win.powershell_output("x") == "晴天\n"


def test_powershell_output_raises_the_first_error_line(monkeypatch):
    _fake_run(monkeypatch, stderr=b"Access denied\nat line 1", code=1)
    with pytest.raises(win.PowerShellError, match="^Access denied$"):
        win.powershell_output("x")
    _fake_run(monkeypatch, code=3)
    with pytest.raises(RuntimeError, match="exited with 3"):
        win.powershell_output("x")


def test_start_apps_parses_and_caches(monkeypatch):
    monkeypatch.setattr(win, "_start_apps_cache", (0.0, []))
    answers = iter(
        [
            json.dumps(
                [
                    {"Name": "Calculator", "AppID": "calc!App"},
                    {"Name": "", "AppID": "blank"},
                    "junk",
                ]
            ),
            json.dumps({"Name": "Paint", "AppID": "mspaint"}),
        ]
    )
    monkeypatch.setattr(win, "powershell_output", lambda script: next(answers))
    assert win.start_apps() == [{"name": "Calculator", "id": "calc!App"}]
    assert win.start_apps() == [{"name": "Calculator", "id": "calc!App"}]
    assert win.start_apps(refresh=True) == [{"name": "Paint", "id": "mspaint"}]


def test_start_apps_handles_an_empty_answer(monkeypatch):
    monkeypatch.setattr(win, "_start_apps_cache", (0.0, []))
    monkeypatch.setattr(win, "powershell_output", lambda script: "  ")
    assert win.start_apps() == []


def test_process_command_line(monkeypatch):
    seen = []

    def output(script, timeout):
        seen.append(script)
        return "  python.exe -m openjarvis voiceclip \r\n"

    monkeypatch.setattr(win, "powershell_output", output)
    assert win.process_command_line(42) == "python.exe -m openjarvis voiceclip"
    assert "ProcessId=42" in seen[0]


@pytest.mark.parametrize(
    "error",
    [
        OSError("missing"),
        win.PowerShellError("denied"),
        subprocess.TimeoutExpired("x", 1),
    ],
)
def test_process_command_line_is_empty_on_failure(monkeypatch, error):
    def output(script, timeout):
        raise error

    monkeypatch.setattr(win, "powershell_output", output)
    assert win.process_command_line(42) == ""


NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:8443           0.0.0.0:0              LISTENING       4120
  TCP    127.0.0.1:8443         127.0.0.1:50000        ESTABLISHED     4120
  TCP    192.168.1.5:8443       0.0.0.0:0              LISTENING       5000
  TCP    0.0.0.0:18443          0.0.0.0:0              LISTENING       6000
  TCP    [::]:8443              [::]:0                 LISTENING       4120
  TCP    0.0.0.0:8000           0.0.0.0:0              LISTENING       7000
"""


def test_listening_pids_reads_netstat(monkeypatch):
    calls = _fake_run(monkeypatch, stdout=NETSTAT)
    assert win.listening_pids(8443) == {4120, 5000}
    assert win.listening_pids(9999) == set()
    assert calls[0][0] == ["netstat", "-ano", "-p", "tcp"]


@pytest.mark.parametrize(
    "error", [OSError("no netstat"), subprocess.TimeoutExpired("x", 1)]
)
def test_listening_pids_is_empty_when_netstat_fails(monkeypatch, error):
    _fake_run(monkeypatch, raises=error)
    assert win.listening_pids(8443) == set()
