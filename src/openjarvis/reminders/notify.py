"""Show a reminder as a Windows notification.

The toast is shown by a short PowerShell script through the Windows
notification API, under the app id ``OpenJarvis.Jarvis``. That id is
registered once under ``HKCU\\Software\\Classes\\AppUserModelId`` so the
notification says "Jarvis" (with the Jarvis logo) and can be switched off in
Windows Settings like any other app's. The reminder scenario keeps it on
screen until it is dismissed, and it stays in the notification centre.

Snooze and Dismiss are Windows's own actions: Windows shows a snoozed
notification again by itself, also if Jarvis has been closed since.
"""

from __future__ import annotations

import base64
import logging
import sys
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape, quoteattr

from openjarvis.platform import windows as win

logger = logging.getLogger(__name__)

APP_ID = "OpenJarvis.Jarvis"
APP_NAME = "Jarvis"
_TIMEOUT = 20.0
_LAUNCH = 'launch="jarvis-reminder"'

# Minutes offered beside the Snooze button; the first is chosen already.
SNOOZE_TIMES = ((10, "10 minutes"), (60, "1 hour"), (180, "3 hours"))

_SCRIPT_PATH = Path(__file__).parent / "data" / "toast.ps1"
_WITHDRAW_PATH = Path(__file__).parent / "data" / "withdraw.ps1"


def _icon_path() -> Optional[Path]:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "assets" / "OpenJarvis_Circular_Logo.png"
        if candidate.is_file():
            return candidate
    return None


def register_app_id() -> None:
    """Give the toast app id a display name and icon (current user only)."""
    if sys.platform != "win32":
        return
    import winreg

    key_path = rf"Software\Classes\AppUserModelId\{APP_ID}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        icon = _icon_path()
        if icon is not None:
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(icon))


def build_toast_xml(
    title: str,
    body: str,
    footer: str = "",
    *,
    silent: bool = False,
    open_url: str = "",
) -> str:
    """Toast XML for a reminder; all text is escaped.

    With *open_url*, a press on it or its button opens that page in the browser,
    in place of the choice to snooze.
    """
    url = quoteattr(open_url)
    opens = f'activationType="protocol" launch={url}' if open_url else _LAUNCH
    parts = [
        f'<toast scenario="reminder" {opens}>',
        '<visual><binding template="ToastGeneric">',
        f"<text>{escape(title)}</text>",
        f"<text>{escape(body)}</text>",
    ]
    if footer:
        parts.append(f'<text placement="attribution">{escape(footer)}</text>')
    snooze = [
        f'<input id="snooze" type="selection" defaultInput="{SNOOZE_TIMES[0][0]}">',
        *(
            f'<selection id="{minutes}" content="{label}"/>'
            for minutes, label in SNOOZE_TIMES
        ),
        "</input>",
        '<action content="Snooze" arguments="snooze" activationType="system" '
        'hint-inputId="snooze"/>',
    ]
    show = f'<action content="Show them" activationType="protocol" arguments={url}/>'
    parts += [
        "</binding></visual>",
        "<actions>",
        *([show] if open_url else snooze),
        '<action content="Dismiss" arguments="dismiss" activationType="system"/>',
        "</actions>",
        '<audio silent="true"/>'
        if silent
        else '<audio src="ms-winsoundevent:Notification.Reminder"/>',
        "</toast>",
    ]
    return "".join(parts)


def show_toast(
    title: str,
    body: str,
    footer: str = "",
    *,
    tag: str = "",
    silent: bool = False,
    open_url: str = "",
) -> None:
    """Show a Windows notification. Raises RuntimeError when it fails."""
    if sys.platform != "win32":
        raise RuntimeError("Notifications are only shown on Windows.")
    try:
        register_app_id()
    except OSError as exc:
        logger.debug("Could not register the notification app id: %s", exc)
    xml = build_toast_xml(title, body, footer, silent=silent, open_url=open_url)
    script = (
        _SCRIPT_PATH.read_text(encoding="utf-8")
        .replace("__XML__", base64.b64encode(xml.encode("utf-8")).decode("ascii"))
        .replace("__APPID__", APP_ID)
        .replace("__TAG__", _clean_tag(tag))
    )
    _run(script, b"shown")


def withdraw_toast(tag: str) -> None:
    """Remove the notification shown with *tag*. Raises RuntimeError when it fails."""
    if sys.platform != "win32":
        raise RuntimeError("Notifications are only shown on Windows.")
    _run(
        _WITHDRAW_PATH.read_text(encoding="utf-8")
        .replace("__APPID__", APP_ID)
        .replace("__TAG__", _clean_tag(tag)),
        b"withdrawn",
    )


def _clean_tag(tag: str) -> str:
    return "".join(ch for ch in tag if ch.isalnum())[:16] or "reminder"


def _run(script: str, marker: bytes) -> None:
    done = win.run_powershell(script, timeout=_TIMEOUT)
    if done.returncode != 0 or marker not in done.stdout:
        raise RuntimeError(win.first_error_line(done, "the notification script failed"))


__all__ = [
    "APP_ID",
    "build_toast_xml",
    "register_app_id",
    "show_toast",
    "withdraw_toast",
]
