"""The Win32 layer, with user32/kernel32 replaced so no key is pressed and the
real clipboard is never touched."""

from __future__ import annotations

import ctypes

import pytest

from openjarvis.voiceclip import win32


class FakeUser32:
    def __init__(self):
        self.sent: list[list[tuple[int, int]]] = []

    def SendInput(self, n, arr, size):  # noqa: N802 - Win32 name
        assert size == ctypes.sizeof(win32.INPUT)
        self.sent.append([(arr[i].u.ki.wVk, arr[i].u.ki.dwFlags) for i in range(n)])
        return n


@pytest.fixture
def user32(monkeypatch):
    fake = FakeUser32()
    monkeypatch.setattr(win32, "_dlls", lambda: (fake, None))
    return fake


def test_input_structure_has_the_windows_size():
    # 40 bytes on 64-bit Windows: type (4) + padding (4) + 32-byte union
    assert ctypes.sizeof(win32.INPUT) == (
        40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 36
    )


def test_ctrl_v_is_press_and_release_in_order(user32):
    win32.press_ctrl_v()
    up = win32.KEYEVENTF_KEYUP
    assert user32.sent == [[(0x11, 0), (0x56, 0), (0x56, up), (0x11, up)]]


def test_arrows_are_extended_keys(user32):
    win32.send_keys("left", ("shift",))
    ext, up = win32.KEYEVENTF_EXTENDEDKEY, win32.KEYEVENTF_KEYUP
    assert user32.sent == [[(0x10, 0), (0x25, ext), (0x25, ext | up), (0x10, up)]]


def test_backspaces_go_in_one_batch(user32):
    win32.press_backspaces(3)
    assert len(user32.sent) == 1 and len(user32.sent[0]) == 6
    win32.press_backspaces(0)
    assert len(user32.sent) == 1


def test_send_input_failure_is_an_oserror(monkeypatch):
    class Broken(FakeUser32):
        def SendInput(self, n, arr, size):  # noqa: N802
            return 0

    monkeypatch.setattr(win32, "_dlls", lambda: (Broken(), None))
    with pytest.raises(OSError):
        win32.press_ctrl_v()


@pytest.mark.parametrize(
    "key, mods, ok",
    [
        ("left", (), True),
        ("a", ("ctrl",), True),
        ("left", ("shift", "ctrl"), True),
        ("shift", (), False),
        ("alt", (), False),
        ("f4", ("alt",), False),
        ("left", ("alt",), False),
        ("q", (), False),
    ],
)
def test_key_allowlist(key, mods, ok):
    assert win32.key_allowed(key, mods) is ok
