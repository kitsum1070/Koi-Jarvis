"""Runs ``jarvis`` for hidden.cjs: the real server, kept away from the desktop.

It does not start other programs (notifications, music, apps and PowerShell all
need one), apart from the server that takes over when it restarts, which is as
hidden as this one. It does not open pages, press keys, change the volume, move
windows, write to the registry, read what Windows is playing or touch the user's
own Jarvis folder.
Whatever it tried is printed as a line that starts with "hidden:".
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path(os.environ.get("OPENJARVIS_HOME") or "/").resolve()
if Path(tempfile.gettempdir()).resolve() not in HOME.parents:
    sys.exit("Jarvis stays closed: its folder has to be in the temporary folder.")
OWN = os.path.normcase(str(Path(os.environ["HIDDEN_OWN_HOME"], ".openjarvis")))

STARTS = {
    "subprocess.Popen",
    "_winapi.CreateProcess",
    "os.system",
    "os.exec",
    "os.posix_spawn",
    "os.spawn",
    "os.startfile",
    "os.startfile/2",
    "webbrowser.open",
}
# Media sessions, notifications and saved passwords of the Windows account.
DESKTOP = {"winrt", "winsound", "keyring"}
# Windows functions that act on the desktop. Asking ctypes for one already fails.
# CoCreateInstance is how the volume of the speakers is changed.
ACTS = {
    "CoCreateInstance",
    "EmptyClipboard",
    "MessageBeep",
    "MessageBoxW",
    "OpenClipboard",
    "PostMessageW",
    "SendInput",
    "SendMessageW",
    "SetClipboardData",
    "SetForegroundWindow",
    "SetWindowPos",
    "ShellExecuteW",
    "ShowWindow",
    "keybd_event",
    "mouse_event",
}
REGISTRY = {
    "winreg.CreateKey",
    "winreg.DeleteKey",
    "winreg.DeleteValue",
    "winreg.SetValue",
}


_restarting = False


def _guard(event: str, args: tuple) -> None:
    if event in STARTS and not _restarting:
        what = args[1] if event == "subprocess.Popen" else args[0]
        first = what[0] if isinstance(what, (list, tuple)) and what else what
        print(f"hidden: {event} {str(first)[:200]}", file=sys.stderr, flush=True)
        raise PermissionError("a hidden Jarvis starts no other programs")
    if event == "ctypes.dlsym" and args[1] in ACTS:
        print(f"hidden: {args[1]}", file=sys.stderr, flush=True)
        raise PermissionError("a hidden Jarvis leaves the desktop alone")
    if event in REGISTRY:
        print(f"hidden: {event} {args[1]}", file=sys.stderr, flush=True)
        raise PermissionError("a hidden Jarvis writes nothing to the registry")
    if event == "import" and str(args[0]).split(".")[0] in DESKTOP:
        raise ImportError(f"{args[0]} is left out of a hidden Jarvis")
    if event in ("open", "sqlite3.connect") and isinstance(args[0], (str, os.PathLike)):
        path = os.path.normcase(os.path.abspath(os.fspath(args[0])))
        if path == OWN or path.startswith(OWN + os.sep):
            print(f"hidden: open {path}", file=sys.stderr, flush=True)
            raise PermissionError("a hidden Jarvis keeps out of the user's own folder")


sys.addaudithook(_guard)

from openjarvis.cli import daemon_cmd, main  # noqa: E402


def _spawn_server(
    options: list[str], env: dict[str, str], **popen_options: object
) -> subprocess.Popen:
    """Stands in for the one that starts the next server, which would not be hidden."""
    global _restarting
    _restarting = True
    try:
        successor = subprocess.Popen(
            [sys.executable, __file__, "serve", *options],
            env=env,
            stdout=sys.stdout,
            stderr=sys.stderr,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            **popen_options,
        )
    finally:
        _restarting = False
    print(f"next server: {successor.pid}", file=sys.stderr, flush=True)
    return successor


daemon_cmd._spawn_server = _spawn_server

main()
