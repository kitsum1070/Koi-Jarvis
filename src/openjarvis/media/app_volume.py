"""The volume Windows keeps for one program, as the volume mixer shows it.

It changes what a running player sounds like at once, without starting it again.
Windows remembers it for each program file and each output device.
"""

from __future__ import annotations

import ctypes
import sys
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

_ENUMERATOR_CLASS = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_SESSION_MANAGER = "{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"
_SESSION_CONTROL = "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}"
_SESSION_VOLUME = "{87CE5498-68D6-44E5-9215-6DA47EF883D8}"

_ALL_CONTEXTS = 0x17
_SPEAKERS = 0
_ACTIVE = 1
_CHANGED_MODE = -2147417850  # RPC_E_CHANGED_MODE: COM is already usable here

_OUT = ctypes.POINTER(ctypes.c_void_p)
_COUNT = ctypes.POINTER(ctypes.c_int)
_NUMBER = ctypes.POINTER(ctypes.c_ulong)


def _guid(text: str) -> Any:
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _method(obj: Any, index: int, *argtypes: Any) -> Callable[..., int]:
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    kind = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
    call = kind(table[index])
    return lambda *args: call(obj, *args)


@contextmanager
def _held(get: Callable[..., int], *args: Any) -> Iterator[ctypes.c_void_p]:
    """The object *get* hands out as its last argument, released afterwards."""
    obj = ctypes.c_void_p()
    if get(*args, ctypes.byref(obj)) < 0 or not obj:
        raise OSError("Windows audio did not answer.")
    try:
        yield obj
    finally:
        _method(obj, 2)()


@contextmanager
def _com() -> Iterator[Any]:
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None
    began = ole32.CoInitializeEx(None, 0)
    if began < 0 and began != _CHANGED_MODE:
        raise OSError("Windows audio is not available.")
    try:
        yield ole32
    finally:
        if began >= 0:
            ole32.CoUninitialize()


def _create_enumerator(ole32: Any) -> Callable[..., int]:
    create = ole32.CoCreateInstance
    create.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_void_p,
        _OUT,
    ]
    create.restype = ctypes.c_long
    return create


def _sessions(ole32: Any) -> Iterator[ctypes.c_void_p]:
    """Every program's sound on every output device in use."""
    create = _create_enumerator(ole32)
    ids = _guid(_ENUMERATOR_CLASS), _guid(_ENUMERATOR), _guid(_SESSION_MANAGER)
    this, that, manager_id = (ctypes.byref(i) for i in ids)
    count = ctypes.c_int()
    with _held(create, this, None, _ALL_CONTEXTS, that) as enumerator:
        listing = _method(enumerator, 3, ctypes.c_int, ctypes.c_ulong, _OUT)
        with _held(listing, _SPEAKERS, _ACTIVE) as devices:
            _method(devices, 3, _COUNT)(ctypes.byref(count))
            for number in range(count.value):
                item = _method(devices, 4, ctypes.c_uint, _OUT)
                with _held(item, number) as device:
                    activate = _method(
                        device,
                        3,
                        ctypes.c_void_p,
                        ctypes.c_ulong,
                        ctypes.c_void_p,
                        _OUT,
                    )
                    yield from _on_device(activate, manager_id)


def _on_device(
    activate: Callable[..., int], manager_id: Any
) -> Iterator[ctypes.c_void_p]:
    count = ctypes.c_int()
    with _held(activate, manager_id, _ALL_CONTEXTS, None) as manager:
        with _held(_method(manager, 5, _OUT)) as sessions:
            _method(sessions, 3, _COUNT)(ctypes.byref(count))
            for number in range(count.value):
                with _held(_method(sessions, 4, ctypes.c_int, _OUT), number) as session:
                    yield session


def _ask(obj: Any, interface: str) -> Any:
    wanted = _guid(interface)
    query = _method(obj, 0, ctypes.c_void_p, _OUT)
    return _held(query, ctypes.byref(wanted))


def set_app_volume(pid: int, volume: int) -> bool:
    """Set how loud the program *pid* is, from 0 to 100.

    Returns False when it has no sound open, or anywhere but on Windows.
    """
    if sys.platform != "win32":
        return False
    found = False
    try:
        with _com() as ole32:
            for session in _sessions(ole32):
                owner = ctypes.c_ulong()
                with _ask(session, _SESSION_CONTROL) as control:
                    _method(control, 14, _NUMBER)(ctypes.byref(owner))
                if owner.value != pid:
                    continue
                with _ask(session, _SESSION_VOLUME) as level:
                    change = _method(level, 3, ctypes.c_float, ctypes.c_void_p)
                    found = change(volume / 100, None) >= 0 or found
    except OSError:
        return False
    return found


def output_device() -> str:
    """Which output device programs play on now, or nothing when there is none."""
    if sys.platform != "win32":
        return ""
    this, that = _guid(_ENUMERATOR_CLASS), _guid(_ENUMERATOR)
    name = ctypes.c_void_p()
    try:
        with _com() as ole32:
            create = _create_enumerator(ole32)
            args = ctypes.byref(this), None, _ALL_CONTEXTS, ctypes.byref(that)
            with _held(create, *args) as enumerator:
                pick = _method(enumerator, 4, ctypes.c_int, ctypes.c_int, _OUT)
                with _held(pick, _SPEAKERS, 0) as device:
                    if _method(device, 5, _OUT)(ctypes.byref(name)) < 0 or not name:
                        return ""
                    text = ctypes.wstring_at(name.value)
                    ole32.CoTaskMemFree(name)
                    return text
    except OSError:
        return ""
