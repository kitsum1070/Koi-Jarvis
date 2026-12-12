"""Start and stop the Voice Clip phone dictation server (``jarvis voiceclip``).

The server opens in its own console window so the address and the QR codes
it prints for the phone stay visible. "Already running" is detected by its
port (8443 unless ``OPENJARVIS_VOICECLIP_PORT`` says otherwise) and by the
process record in ``<OPENJARVIS_HOME>/voiceclip/launcher.json``. Only a
server that Jarvis started can be stopped from here; one started by hand is
left alone.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools import _desktop_process as proc_util
from openjarvis.tools._stubs import BaseTool, ToolSpec

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8443
# How long a fresh launch may take before its port must be open.
_STARTUP_GRACE_SECONDS = 60.0


def _now() -> float:
    return time.time()


def voice_clip_port() -> int:
    raw = os.environ.get("OPENJARVIS_VOICECLIP_PORT", "").strip()
    try:
        port = int(raw) if raw else DEFAULT_PORT
    except ValueError:
        return DEFAULT_PORT
    return port if 0 < port < 65536 else DEFAULT_PORT


def network_chosen(args: list[str]) -> bool:
    """Whether *args* or ``[voiceclip]`` in config.toml say where to listen."""
    if any(a in ("--bind", "--public") or a.startswith("--bind=") for a in args):
        return True
    try:
        from openjarvis.voiceclip.config import load_config

        cfg = load_config()
    except Exception as exc:  # unreadable or invalid settings: choose here
        logger.debug("Could not read the [voiceclip] settings: %s", exc)
        return False
    return bool(cfg.public) or cfg.bind != "0.0.0.0"


def voice_clip_command() -> list[str]:
    """The command that runs the server: ``jarvis voiceclip``.

    Extra options come from ``OPENJARVIS_VOICECLIP_ARGS``. Unless they or
    ``[voiceclip]`` in config.toml say where to listen, the server listens
    only on the PC's address on the network it shares with the phone (the
    Wi-Fi, the phone's hotspot or USB tethering), never on every network.
    """
    exe = shutil.which("jarvis")
    base = (
        [exe, "voiceclip"]
        if exe
        else [sys.executable, "-m", "openjarvis.cli", "voiceclip"]
    )
    extra = os.environ.get("OPENJARVIS_VOICECLIP_ARGS", "").strip()
    if extra:
        base += shlex.split(extra, posix=not proc_util.IS_WINDOWS)
    if not network_chosen(base):
        from openjarvis.voiceclip.security import phone_address

        address = phone_address()
        if address:
            base += ["--bind", address]
    return base


def port_listening(port: int) -> bool:
    """Whether anything on this PC listens on *port*, on any local address."""
    if proc_util.port_open(port):
        return True
    try:
        import psutil

        return any(
            c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port
            for c in psutil.net_connections(kind="tcp")
        )
    except Exception as exc:
        logger.debug("Could not list listening ports: %s", exc)
        return False


WINDOW_TITLE = "Voice Clip"
# Console windows: the classic console host and Windows Terminal.
_CONSOLE_CLASSES = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")
# How long to wait for a fresh console window to appear before raising it.
_WINDOW_WAIT_SECONDS = 15.0


def windows_console_command(command: list[str]) -> str:
    """Run *command* in a console that stays open, so messages stay readable."""
    return f'cmd.exe /k "title {WINDOW_TITLE} & {subprocess.list2cmdline(command)}"'


def _user32() -> Any:
    """user32 with typed signatures (untyped, 64-bit handles get truncated)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    hwnd = wintypes.HWND
    user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [hwnd]
    user32.IsIconic.argtypes = [hwnd]
    user32.GetWindowTextW.argtypes = [hwnd, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [hwnd, wintypes.LPWSTR, ctypes.c_int]
    user32.ShowWindow.argtypes = [hwnd, ctypes.c_int]
    user32.SetWindowPos.argtypes = [hwnd, hwnd] + [ctypes.c_int] * 4 + [wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [hwnd]
    return user32


def _find_console_window(title_prefix: str) -> int:
    """Handle of a visible console window whose title starts with the prefix."""
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    found: list[int] = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _check(hwnd: int, _lparam: int) -> bool:
        if not hwnd or not user32.IsWindowVisible(hwnd):
            return True
        title = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, title, 512)
        if not title.value.startswith(title_prefix):
            return True
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if cls.value in _CONSOLE_CLASSES:
            found.append(int(hwnd))
            return False
        return True

    callback = enum_proc(_check)
    user32.EnumWindows(ctypes.cast(callback, ctypes.c_void_p), 0)
    return found[0] if found else 0


def _raise_window(hwnd: int) -> bool:
    """Put *hwnd* on top of the other windows.

    Windows does not let a background process (the Jarvis server) take the
    focus, so a console it opens lands behind the dashboard. Making the window
    topmost and then not topmost again moves it to the top without the focus.
    """
    user32 = _user32()
    sw_restore, hwnd_topmost, hwnd_notopmost = 9, -1, -2
    flags = 0x0001 | 0x0002 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, sw_restore)
    raised = bool(user32.SetWindowPos(hwnd, hwnd_topmost, 0, 0, 0, 0, flags))
    user32.SetWindowPos(hwnd, hwnd_notopmost, 0, 0, 0, 0, flags)
    user32.SetForegroundWindow(hwnd)  # refused from the background; harmless
    return raised


def bring_window_to_front(
    title_prefix: str = WINDOW_TITLE, *, wait: float = 0.0
) -> bool:
    """Raise the Voice Clip console window, waiting up to *wait* seconds."""
    if not proc_util.IS_WINDOWS:
        return False
    deadline = time.monotonic() + wait
    while True:
        try:
            hwnd = _find_console_window(title_prefix)
            if hwnd:
                return _raise_window(hwnd)
        except (OSError, AttributeError) as exc:
            logger.debug("Could not raise the Voice Clip window: %s", exc)
            return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)


def _raise_when_ready() -> None:
    threading.Thread(
        target=bring_window_to_front,
        kwargs={"wait": _WINDOW_WAIT_SECONDS},
        name="voice-clip-window",
        daemon=True,
    ).start()


def _record_path() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir() / "voiceclip" / "launcher.json"


class VoiceClipLauncher:
    """Launches ``jarvis voiceclip`` once and remembers the process."""

    def __init__(
        self,
        record_path: Optional[Path] = None,
        *,
        port: Optional[int] = None,
    ) -> None:
        self._record_path = record_path
        self._port = port

    @property
    def port(self) -> int:
        return self._port or voice_clip_port()

    @property
    def record(self) -> proc_util.ProcessRecord:
        return proc_util.ProcessRecord(self._record_path or _record_path())

    def tracked(self) -> Optional[dict[str, Any]]:
        data = self.record.read()
        if data is None:
            return None
        if proc_util.matches_record(data):
            return data
        self.record.clear()
        return None

    def is_running(self) -> bool:
        return self.tracked() is not None or port_listening(self.port)

    def start(self) -> str:
        if port_listening(self.port):
            if bring_window_to_front():
                return (
                    "Voice Clip is already running. Its window is now in front "
                    "of the others on the PC and shows the QR code to scan with "
                    "the phone's camera."
                )
            return (
                f"Voice Clip is already running on port {self.port}, in a window "
                "Jarvis could not find (it may have been started by hand). That "
                "window shows the QR code to scan with the phone's camera."
            )
        previous = self.tracked()
        if previous is not None:
            started = float(previous.get("started_at") or 0)
            if _now() - started < _STARTUP_GRACE_SECONDS:
                _raise_when_ready()
                return (
                    "Voice Clip is still starting. Its window comes to the front "
                    "of the PC screen with the QR code in a few seconds."
                )
            # Its window is still open but the server is gone; start afresh.
            proc_util.terminate_tree(int(previous["pid"]))
            self.record.clear()
        command = voice_clip_command()
        if not network_chosen(command):
            return (
                "Voice Clip needs this PC and your phone on the same network, and "
                "the PC is not on a Wi-Fi or tethered network right now. Connect "
                "both to the same Wi-Fi, or turn on the phone's hotspot or USB "
                "tethering, then ask again."
            )
        if proc_util.IS_WINDOWS:
            flags = proc_util.CREATE_NEW_CONSOLE | proc_util.CREATE_NEW_PROCESS_GROUP
            child = subprocess.Popen(
                windows_console_command(command), creationflags=flags, close_fds=True
            )
        else:
            child = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        self.record.write(
            {
                "pid": child.pid,
                "create_time": proc_util.process_create_time(child.pid),
                "command": command,
                "started_at": _now(),
            }
        )
        if proc_util.IS_WINDOWS:
            _raise_when_ready()
        return (
            "Voice Clip is starting in its own window, which comes to the front "
            "of the PC screen in a few seconds. Scan the QR code in that window "
            "with the phone's camera to open Voice Clip in Chrome. The first "
            "time, scan the certificate QR code next to it and install the "
            "certificate."
        )

    def stop(self) -> str:
        data = self.tracked()
        if data is not None:
            proc_util.terminate_tree(int(data["pid"]))
            self.record.clear()
            return "Voice Clip stopped."
        if port_listening(self.port):
            return (
                "Voice Clip is running but was not started by Jarvis. Close its "
                "window to stop it."
            )
        return "Voice Clip was not running."


class _VoiceClipTool(BaseTool):
    is_local = True

    def __init__(self, launcher: Optional[VoiceClipLauncher] = None, **_: Any) -> None:
        self._launcher = launcher or VoiceClipLauncher()

    def _run(self, action: str) -> ToolResult:
        try:
            text = (
                self._launcher.start() if action == "start" else self._launcher.stop()
            )
        except FileNotFoundError:
            return ToolResult(
                tool_name=self.tool_id,
                content="Could not find the jarvis command to start Voice Clip.",
                success=False,
            )
        except OSError as exc:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Could not {action} Voice Clip: {exc}",
                success=False,
            )
        return ToolResult(tool_name=self.tool_id, content=text)


@ToolRegistry.register("start_voice_clip")
class StartVoiceClipTool(_VoiceClipTool):
    """Start the Voice Clip dictation server."""

    tool_id = "start_voice_clip"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Start the Voice Clip dictation server so the user can speak into "
                "their phone and have the text typed on this computer. If it is "
                "already running, this brings its window (with the QR code for "
                "the phone) to the front. Use for 'voice clip', 'vc', 'start "
                "dictation', 'voice typing', and whenever the user cannot find "
                "the Voice Clip window or its QR code."
            ),
            parameters={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            category="system",
            timeout_seconds=15.0,
            required_capabilities=["code:execute"],
        )

    def execute(self, **params: Any) -> ToolResult:
        return self._run("start")


@ToolRegistry.register("stop_voice_clip")
class StopVoiceClipTool(_VoiceClipTool):
    """Stop the Voice Clip dictation server that Jarvis started."""

    tool_id = "stop_voice_clip"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description="Stop the Voice Clip dictation server.",
            parameters={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            category="system",
            timeout_seconds=15.0,
            required_capabilities=["code:execute"],
        )

    def execute(self, **params: Any) -> ToolResult:
        return self._run("stop")


__all__ = [
    "DEFAULT_PORT",
    "StartVoiceClipTool",
    "StopVoiceClipTool",
    "VoiceClipLauncher",
    "network_chosen",
    "port_listening",
    "voice_clip_command",
    "voice_clip_port",
]
