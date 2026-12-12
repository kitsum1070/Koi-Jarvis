"""Windows clipboard and keyboard input through ctypes (no extra packages).

Everything that touches the real PC lives here, so tests can replace the
whole module with a fake. The Win32 bindings are set up on first use, which
keeps the module importable on other platforms.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from functools import lru_cache

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
BELOW_NORMAL_PRIORITY_CLASS = 0x4000

# The only keys the phone may press. No Win, Alt or function keys.
VK = {
    "shift": 0x10, "ctrl": 0x11, "alt": 0x12,
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "escape": 0x1B, "space": 0x20,
    "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "delete": 0x2E, "pageup": 0x21, "pagedown": 0x22,
    "a": 0x41, "c": 0x43, "v": 0x56, "x": 0x58, "y": 0x59, "z": 0x5A,
}  # fmt: skip
MODIFIERS = ("shift", "ctrl", "alt")
ALLOWED_MODIFIERS = ("shift", "ctrl")
EXTENDED = {
    "end",
    "home",
    "left",
    "up",
    "right",
    "down",
    "delete",
    "pageup",
    "pagedown",
}


def key_allowed(key: str, mods: tuple[str, ...]) -> bool:
    """True for a key from VK (not a bare modifier) with only Shift/Ctrl held."""
    return (
        key in VK and key not in MODIFIERS and all(m in ALLOWED_MODIFIERS for m in mods)
    )


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [
        ("ki", KEYBDINPUT),
        ("_pad", ctypes.c_byte * 32),
    ]  # MOUSEINPUT is 32 bytes


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


@lru_cache(maxsize=1)
def _dlls():
    if sys.platform != "win32":
        raise OSError("Voice Clip needs Windows (Win32 clipboard and SendInput)")
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    return user32, kernel32


def set_clipboard(text: str) -> None:
    user32, kernel32 = _dlls()
    data = text.encode("utf-16-le") + b"\x00\x00"
    if not user32.OpenClipboard(None):
        raise OSError("OpenClipboard failed")
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        ptr = kernel32.GlobalLock(handle)
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(handle)
        user32.SetClipboardData(CF_UNICODETEXT, handle)
    finally:
        user32.CloseClipboard()


def _key(name: str, up: bool = False) -> INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (
        KEYEVENTF_EXTENDEDKEY if name in EXTENDED else 0
    )
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(wVk=VK[name], dwFlags=flags)
    return i


def _send(seq: list[INPUT]) -> None:
    user32, _ = _dlls()
    arr = (INPUT * len(seq))(*seq)
    if user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT)) != len(seq):
        raise OSError("SendInput failed")


def send_keys(key: str, modifiers: tuple[str, ...] = ()) -> None:
    """Press modifiers, tap key, release modifiers, into the foreground window."""
    _send(
        [_key(m) for m in modifiers]
        + [_key(key), _key(key, True)]
        + [_key(m, True) for m in reversed(modifiers)]
    )


def press_ctrl_v() -> None:
    send_keys("v", ("ctrl",))


def press_backspaces(n: int) -> None:
    """Delete n characters before the caret, in one SendInput batch."""
    if n > 0:
        _send(
            [k for _ in range(n) for k in (_key("backspace"), _key("backspace", True))]
        )


def lower_priority() -> None:
    """Below-normal priority, so Windows serves the mouse, audio and foreground
    apps first."""
    _, kernel32 = _dlls()
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)
