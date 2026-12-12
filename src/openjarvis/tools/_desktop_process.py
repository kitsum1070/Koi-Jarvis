"""Process helpers for desktop tools that launch long-running local programs.

The music and Voice Clip tools start programs that outlive a single tool
call. These helpers keep that safe on Windows: hidden or separate console
windows, a Job Object that ends children when Jarvis exits, a small JSON
record so any Jarvis process can find and stop what another one started,
and process checks that never kill an unrelated program that reused a PID.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

# subprocess creation flags (Windows only; zero elsewhere).
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0
CREATE_NEW_CONSOLE = 0x00000010 if IS_WINDOWS else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if IS_WINDOWS else 0

# A recorded start time may differ from psutil's by rounding.
_CREATE_TIME_TOLERANCE = 2.0


def hidden_flags() -> int:
    """Creation flags for a background program with no console window."""
    return CREATE_NO_WINDOW


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    """Return whether something accepts TCP connections on *host*:*port*."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Kill-on-close Job Object (Windows)
# ---------------------------------------------------------------------------


class _KillOnCloseJob:
    """A Windows Job Object whose processes end when this process ends.

    Windows closes the job handle when the owning process exits for any
    reason, including a crash or a forced kill, so a child assigned to the
    job can never be left behind as an orphan.
    """

    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    def __init__(self) -> None:
        self._handle: Any = None
        self._lock = threading.Lock()

    def _create(self) -> Any:
        import ctypes
        from ctypes import wintypes

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _IoCounters(ctypes.Structure):
            _fields_ = [
                (name, ctypes.c_uint64)
                for name in (
                    "ReadOperationCount",
                    "WriteOperationCount",
                    "OtherOperationCount",
                    "ReadTransferCount",
                    "WriteTransferCount",
                    "OtherTransferCount",
                )
            ]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = self._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            wintypes.HANDLE(handle),
            self._JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
        return handle

    def assign(self, pid: int) -> bool:
        """Put process *pid* in the job. Returns ``False`` if that failed."""
        if not IS_WINDOWS:
            return False
        try:
            import ctypes
            from ctypes import wintypes

            with self._lock:
                if self._handle is None:
                    self._handle = self._create()
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            process = kernel32.OpenProcess(
                self._PROCESS_SET_QUOTA | self._PROCESS_TERMINATE, False, pid
            )
            if not process:
                return False
            try:
                return bool(
                    kernel32.AssignProcessToJobObject(
                        wintypes.HANDLE(self._handle), wintypes.HANDLE(process)
                    )
                )
            finally:
                kernel32.CloseHandle(wintypes.HANDLE(process))
        except Exception:  # noqa: BLE001 - best effort; atexit cleanup still runs
            logger.debug("Could not assign pid %s to a job object", pid, exc_info=True)
            return False


_JOB = _KillOnCloseJob()


def bind_to_this_process(pid: int) -> bool:
    """Make *pid* end when this Jarvis process ends (Windows Job Object)."""
    return _JOB.assign(pid)


# ---------------------------------------------------------------------------
# Process records
# ---------------------------------------------------------------------------


class ProcessRecord:
    """A small JSON file describing one process started by a Jarvis tool."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> Optional[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self.path)

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            logger.debug("Could not remove %s", self.path, exc_info=True)


def process_create_time(pid: int) -> Optional[float]:
    """Return the start time of *pid*, or ``None`` if it is not running."""
    try:
        import psutil

        return psutil.Process(pid).create_time()
    except Exception:  # noqa: BLE001 - missing psutil or gone process
        return None


def matches_record(record: dict[str, Any], name_hint: str = "") -> bool:
    """Return whether the process in *record* is still the one we started.

    PIDs are reused by Windows, so a PID alone is not enough: the start time
    must match and, when given, the executable name must contain *name_hint*.
    """
    pid = record.get("pid")
    started = record.get("create_time")
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        import psutil

        proc = psutil.Process(pid)
        if not proc.is_running():
            return False
        if isinstance(started, (int, float)):
            if abs(proc.create_time() - float(started)) > _CREATE_TIME_TOLERANCE:
                return False
        if name_hint and name_hint.lower() not in proc.name().lower():
            return False
        return True
    except Exception:  # noqa: BLE001
        return False


def terminate_tree(pid: int, timeout: float = 3.0) -> bool:
    """End *pid* and everything it started. Returns whether it was running."""
    try:
        import psutil

        root = psutil.Process(pid)
    except Exception:  # noqa: BLE001
        return False
    try:
        procs = [*root.children(recursive=True), root]
    except Exception:  # noqa: BLE001
        procs = [root]
    for proc in procs:
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
    try:
        import psutil

        _, alive = psutil.wait_procs(procs, timeout=timeout)
        for proc in alive:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    return True


def stop_popen(proc: subprocess.Popen, timeout: float = 3.0) -> None:
    """Stop a child started with ``subprocess.Popen`` and reap it."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            logger.warning("Process %s did not exit after kill", proc.pid)
    except OSError:
        pass


__all__ = [
    "CREATE_NEW_CONSOLE",
    "CREATE_NEW_PROCESS_GROUP",
    "CREATE_NO_WINDOW",
    "IS_WINDOWS",
    "ProcessRecord",
    "bind_to_this_process",
    "hidden_flags",
    "matches_record",
    "port_open",
    "process_create_time",
    "stop_popen",
    "terminate_tree",
]
