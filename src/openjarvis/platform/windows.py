"""Windows desktop helpers: process flags, top-level windows, PowerShell and ports.

The Jarvis server is a background process, and Windows does not let a
background process give the focus to a window it opens, so new windows land
behind the one the user is looking at. :func:`raise_window` lifts a window to
the top without the focus, and :func:`raise_new_window` finds the window that
appeared after a launch and lifts it.

Everything here returns an empty result off Windows instead of failing, so
callers can stay platform neutral.
"""

from __future__ import annotations

import base64
import json
import logging
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

# subprocess creation flags (zero off Windows).
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0
CREATE_NEW_CONSOLE = 0x00000010 if IS_WINDOWS else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if IS_WINDOWS else 0
CREATE_BREAKAWAY_FROM_JOB = 0x01000000 if IS_WINDOWS else 0

POWERSHELL = (
    "powershell.exe",
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy",
    "Bypass",
)
_UTF8_OUTPUT = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"

_START_APPS_TTL = 600.0
_start_apps_lock = threading.Lock()
_start_apps_cache: tuple[float, list[dict[str, str]]] = (0.0, [])


def hidden_flags() -> int:
    """Creation flags for a background program with no console window."""
    return CREATE_NO_WINDOW


# ---------------------------------------------------------------------------
# Top-level windows
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Window:
    handle: int
    title: str
    class_name: str


def user32() -> Any:
    """user32 with typed signatures (untyped, 64-bit handles get truncated)."""
    import ctypes
    from ctypes import wintypes

    lib = ctypes.WinDLL("user32", use_last_error=True)
    hwnd = wintypes.HWND
    lib.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    lib.IsWindowVisible.argtypes = [hwnd]
    lib.IsIconic.argtypes = [hwnd]
    lib.GetWindowTextLengthW.argtypes = [hwnd]
    lib.GetWindowTextW.argtypes = [hwnd, wintypes.LPWSTR, ctypes.c_int]
    lib.GetClassNameW.argtypes = [hwnd, wintypes.LPWSTR, ctypes.c_int]
    lib.ShowWindow.argtypes = [hwnd, ctypes.c_int]
    lib.SetWindowPos.argtypes = [hwnd, hwnd] + [ctypes.c_int] * 4 + [wintypes.UINT]
    lib.SetWindowPos.restype = wintypes.BOOL
    lib.SetForegroundWindow.argtypes = [hwnd]
    return lib


def _window_handles(lib: Any) -> list[int]:
    """Every top-level window handle, front to back."""
    import ctypes
    from ctypes import wintypes

    handles: list[int] = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _collect(hwnd: int, _lparam: int) -> bool:
        if hwnd:
            handles.append(int(hwnd))
        return True

    callback = enum_proc(_collect)
    lib.EnumWindows(ctypes.cast(callback, ctypes.c_void_p), 0)
    return handles


def _describe(lib: Any, hwnd: int) -> Optional[Window]:
    """The window if it is visible and has a title."""
    import ctypes

    if not lib.IsWindowVisible(hwnd):
        return None
    length = lib.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return None
    title = ctypes.create_unicode_buffer(length + 1)
    lib.GetWindowTextW(hwnd, title, length + 1)
    if not title.value.strip():
        return None
    cls = ctypes.create_unicode_buffer(256)
    lib.GetClassNameW(hwnd, cls, 256)
    return Window(hwnd, title.value, cls.value)


def top_windows() -> list[Window]:
    """Visible top-level windows that have a title, front to back."""
    if not IS_WINDOWS:
        return []
    lib = user32()
    found = (_describe(lib, hwnd) for hwnd in _window_handles(lib))
    return [w for w in found if w is not None]


def visible_windows() -> dict[int, str]:
    """Visible top-level windows with a title: {handle: title}."""
    return {w.handle: w.title for w in top_windows()}


def raise_window(hwnd: int) -> bool:
    """Put *hwnd* on top of the other windows, without taking the focus.

    Making the window topmost and then not topmost again moves it to the top;
    Windows refuses ``SetForegroundWindow`` from a background process.
    """
    try:
        lib = user32()
        sw_restore, hwnd_topmost, hwnd_notopmost = 9, -1, -2
        flags = 0x0001 | 0x0002 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
        if lib.IsIconic(hwnd):
            lib.ShowWindow(hwnd, sw_restore)
        raised = bool(lib.SetWindowPos(hwnd, hwnd_topmost, 0, 0, 0, 0, flags))
        lib.SetWindowPos(hwnd, hwnd_notopmost, 0, 0, 0, 0, flags)
        lib.SetForegroundWindow(hwnd)
        return raised
    except (OSError, AttributeError) as exc:
        logger.debug("Could not raise window %s: %s", hwnd, exc)
        return False


def raise_new_window(
    before: dict[int, str], *, wait: float = 6.0, title_hint: str = ""
) -> Optional[str]:
    """Raise the first window that was not in *before*; return its title.

    When no new window appears (the app was already open, or a browser added
    a tab), a window whose title contains *title_hint* is raised instead.
    """
    if not IS_WINDOWS:
        return None
    deadline = time.monotonic() + wait
    hint = title_hint.lower().strip()
    while True:
        try:
            now = visible_windows()
        except OSError:
            return None
        fresh = [(h, t) for h, t in now.items() if h not in before]
        if fresh:
            # Prefer one that names what was opened.
            fresh.sort(key=lambda ht: (hint not in ht[1].lower()) if hint else 0)
            hwnd, title = fresh[0]
            raise_window(hwnd)
            return title
        if time.monotonic() >= deadline:
            break
        time.sleep(0.25)
    if hint:
        for hwnd, title in now.items():
            if hint in title.lower():
                raise_window(hwnd)
                return title
    return None


# ---------------------------------------------------------------------------
# PowerShell
# ---------------------------------------------------------------------------


class PowerShellError(RuntimeError):
    """PowerShell exited with an error; the message is its first error line."""


def run_powershell(
    script: str, *, timeout: float = 20.0
) -> subprocess.CompletedProcess[bytes]:
    """Run *script* in a hidden PowerShell with UTF-8 output.

    The exit code is left to the caller; see :func:`powershell_output`.
    """
    encoded = base64.b64encode((_UTF8_OUTPUT + script).encode("utf-16-le"))
    return subprocess.run(
        [*POWERSHELL, "-EncodedCommand", encoded.decode("ascii")],
        capture_output=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        creationflags=hidden_flags(),
    )


def first_error_line(done: subprocess.CompletedProcess[bytes], fallback: str) -> str:
    lines = done.stderr.decode("utf-8", errors="replace").strip().splitlines()
    return lines[0] if lines else fallback


def powershell_output(script: str, *, timeout: float = 20.0) -> str:
    """Stdout of *script*; raises :class:`PowerShellError` when it fails."""
    done = run_powershell(script, timeout=timeout)
    if done.returncode != 0:
        raise PowerShellError(
            first_error_line(done, f"PowerShell exited with {done.returncode}")
        )
    return done.stdout.decode("utf-8", errors="replace")


def start_apps(refresh: bool = False) -> list[dict[str, str]]:
    """Apps in the Start menu: [{"name": ..., "id": ...}] (cached 10 minutes)."""
    global _start_apps_cache
    with _start_apps_lock:
        stamp, apps = _start_apps_cache
        if apps and not refresh and time.monotonic() - stamp < _START_APPS_TTL:
            return apps
        out = powershell_output(
            "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"
        ).strip()
        data = json.loads(out) if out else []
        if isinstance(data, dict):
            data = [data]
        apps = [
            {"name": str(d.get("Name") or ""), "id": str(d.get("AppID") or "")}
            for d in data
            if isinstance(d, dict) and d.get("Name") and d.get("AppID")
        ]
        _start_apps_cache = (time.monotonic(), apps)
        return apps


def process_command_line(pid: int) -> str:
    """The command line of process *pid*, or "" when it cannot be read."""
    try:
        return powershell_output(
            f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}')"
            ".CommandLine",
            timeout=15.0,
        ).strip()
    except (OSError, PowerShellError, subprocess.TimeoutExpired):
        return ""


# ---------------------------------------------------------------------------
# Ports
# ---------------------------------------------------------------------------


def listening_pids(port: int) -> set[int]:
    """PIDs of processes listening on TCP *port* (from ``netstat``)."""
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            timeout=15.0,
            stdin=subprocess.DEVNULL,
            creationflags=hidden_flags(),
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return set()
    pids = set()
    for line in (out or "").splitlines():
        parts = line.split()
        if (
            len(parts) >= 5
            and parts[0].upper() == "TCP"
            and parts[1].endswith(f":{port}")
            and parts[3].upper() == "LISTENING"
            and parts[4].isdigit()
        ):
            pids.add(int(parts[4]))
    return pids


__all__ = [
    "CREATE_BREAKAWAY_FROM_JOB",
    "CREATE_NEW_CONSOLE",
    "CREATE_NEW_PROCESS_GROUP",
    "CREATE_NO_WINDOW",
    "IS_WINDOWS",
    "POWERSHELL",
    "PowerShellError",
    "Window",
    "first_error_line",
    "hidden_flags",
    "listening_pids",
    "powershell_output",
    "process_command_line",
    "raise_new_window",
    "raise_window",
    "run_powershell",
    "start_apps",
    "top_windows",
    "user32",
    "visible_windows",
]
