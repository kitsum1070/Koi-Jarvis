"""Small Windows desktop helpers shared by the PC control tools.

The Jarvis server is a background process, and Windows does not let a
background process give the focus to a window it opens, so new windows land
behind the one the user is looking at. ``raise_new_window`` finds the window
that appeared after a launch and lifts it to the top (the same topmost trick
Voice Clip uses), without stealing the keyboard focus.
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
from typing import Any, Optional

from openjarvis.tools import _desktop_process as proc_util

logger = logging.getLogger(__name__)

_START_APPS_TTL = 600.0
_start_apps_lock = threading.Lock()
_start_apps_cache: tuple[float, list[dict[str, str]]] = (0.0, [])


def _user32() -> Any:
    from openjarvis.tools.voice_clip import _user32 as typed_user32

    return typed_user32()


def visible_windows() -> dict[int, str]:
    """Visible top-level windows with a title: {handle: title}."""
    if not proc_util.IS_WINDOWS:
        return {}
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    found: dict[int, str] = {}
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _check(hwnd: int, _lparam: int) -> bool:
        if hwnd and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            if title.value.strip():
                found[int(hwnd)] = title.value
        return True

    callback = enum_proc(_check)
    user32.EnumWindows(ctypes.cast(callback, ctypes.c_void_p), 0)
    return found


def raise_window(hwnd: int) -> bool:
    from openjarvis.tools.voice_clip import _raise_window

    try:
        return _raise_window(hwnd)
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
    if not proc_util.IS_WINDOWS:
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


def run_powershell(script: str, timeout: float = 20.0) -> str:
    """Run a PowerShell script hidden and return its stdout (UTF-8)."""
    import base64

    prefix = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
    encoded = base64.b64encode((prefix + script).encode("utf-16-le")).decode("ascii")
    done = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded,
        ],
        capture_output=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        creationflags=proc_util.hidden_flags(),
    )
    if done.returncode != 0:
        err = done.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise RuntimeError(
            err[0] if err else f"PowerShell exited with {done.returncode}"
        )
    return done.stdout.decode("utf-8", errors="replace")


def start_apps(refresh: bool = False) -> list[dict[str, str]]:
    """Apps in the Start menu: [{"name": ..., "id": ...}] (cached 10 minutes)."""
    global _start_apps_cache
    with _start_apps_lock:
        stamp, apps = _start_apps_cache
        if apps and not refresh and time.monotonic() - stamp < _START_APPS_TTL:
            return apps
        out = run_powershell(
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


__all__ = [
    "raise_new_window",
    "raise_window",
    "run_powershell",
    "start_apps",
    "visible_windows",
]
