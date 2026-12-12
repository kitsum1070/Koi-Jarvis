"""Timestamped, size-bounded log for the background server.

``jarvis start`` runs the server as::

    python -m openjarvis.cli.server_log <log file> serve [options]

Before the command line starts, this module points the process's standard
output and error at the log file, prefixes every line with the local time,
keeps the file below ``MAX_BYTES`` with ``BACKUP_COUNT`` numbered copies
(``server.log.1`` is the newest), and leaves out Uvicorn's access lines for
``/health``, which the dashboard, the buddy and the launcher poll every few
seconds.
"""

from __future__ import annotations

import atexit
import io
import logging
import os
import re
import shutil
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

MAX_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 3

# After a failed rotation (for example a backup open in another program),
# wait this long before trying again instead of retrying on every line.
_RETRY_SECONDS = 60.0

# Text without a newline is held until its line ends. A line that never ends,
# such as a progress bar redrawn with carriage returns, is written out once it
# reaches this many characters.
_MAX_PENDING_CHARS = 64 * 1024

# Uvicorn access lines read: 127.0.0.1:5000 - "GET /health HTTP/1.1" 200
_HEALTH_REQUEST = re.compile(r'"[A-Z]+ /health(?:\?[^" ]*)? HTTP/[0-9.]+"')


class HealthCheckFilter(logging.Filter):
    """Drop access records for ``/health``; every other request is kept."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - keep a record that cannot be formatted
            return True
        return _HEALTH_REQUEST.search(message) is None


class RotatingLogFile:
    """Append bytes to a log file through *fd* and keep it below *max_bytes*.

    Rotation shifts the numbered copies up by one, copies the file to
    ``<name>.1`` and then empties it in place. The file itself is never
    renamed: on Windows a file cannot be renamed while another process holds
    it open, and the venv's ``python.exe`` launcher keeps the handle it passed
    to the interpreter open for as long as the server runs.
    """

    def __init__(
        self,
        path: Path,
        fd: int,
        *,
        max_bytes: int = MAX_BYTES,
        backup_count: int = BACKUP_COUNT,
    ) -> None:
        self.path = Path(path)
        self.fd = fd
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        # Reentrant, as in logging's handlers: a signal handler that prints
        # while this thread is mid-write must not deadlock on itself.
        self._lock = threading.RLock()
        self._retry_at = 0.0

    def backup(self, index: int) -> Path:
        return self.path.with_name(f"{self.path.name}.{index}")

    def write(self, data: bytes) -> None:
        with self._lock:
            # Seeking to the end before each write also keeps this writer
            # from overwriting output that native code wrote through the same
            # descriptor.
            size = os.lseek(self.fd, 0, os.SEEK_END)
            if size and size + len(data) > self.max_bytes:
                self._rotate()
            view = memoryview(data)
            while view:
                view = view[os.write(self.fd, view) :]

    def rotate_if_full(self) -> None:
        with self._lock:
            if os.lseek(self.fd, 0, os.SEEK_END) >= self.max_bytes:
                self._rotate()

    def _rotate(self) -> None:
        now = time.monotonic()
        if now < self._retry_at:
            return
        try:
            for index in range(self.backup_count - 1, 0, -1):
                if self.backup(index).exists():
                    os.replace(self.backup(index), self.backup(index + 1))
            if self.backup_count > 0:
                shutil.copyfile(self.path, self.backup(1))
            os.ftruncate(self.fd, 0)
        except OSError:
            # Nothing is emptied unless its copy was saved; keep appending.
            self._retry_at = now + _RETRY_SECONDS
            return
        os.lseek(self.fd, 0, os.SEEK_SET)


class TimestampedStream(io.TextIOBase):
    """Text stream that writes each complete line to a log with the time."""

    def __init__(self, sink: RotatingLogFile) -> None:
        super().__init__()
        self._sink = sink
        self._lock = threading.RLock()
        # Unfinished lines per thread, so two threads printing at the same
        # time do not splice their output into one line.
        self._pending: dict[int, str] = {}

    @property
    def encoding(self) -> str:
        return "utf-8"

    @property
    def errors(self) -> str:
        return "replace"

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False

    def fileno(self) -> int:
        return self._sink.fd

    def write(self, text: str) -> int:
        if not isinstance(text, str):
            raise TypeError(f"write() argument must be str, not {type(text).__name__}")
        if self.closed:
            raise ValueError("I/O operation on closed file.")
        thread = threading.get_ident()
        with self._lock:
            lines = (self._pending.pop(thread, "") + text).split("\n")
            rest = lines.pop()
            if len(rest) >= _MAX_PENDING_CHARS:
                lines.append(rest)
            elif rest:
                self._pending[thread] = rest
        if lines:
            self._emit(lines)
        return len(text)

    def drain(self) -> None:
        """Write out unfinished lines, for when the process exits."""
        with self._lock:
            lines = list(self._pending.values())
            self._pending.clear()
        if lines:
            self._emit(lines)

    def _emit(self, lines: list[str]) -> None:
        stamp = datetime.now().isoformat(sep=" ", timespec="milliseconds")
        stamped = []
        for line in lines:
            line = line.rstrip("\r")
            stamped.append(f"{stamp} {line}" if line else stamp)
        data = (os.linesep.join(stamped) + os.linesep).encode("utf-8", "replace")
        try:
            self._sink.write(data)
        except OSError:
            # A full or vanished disk must not break the code that logged.
            pass


def install(
    path: Path,
    *,
    max_bytes: int = MAX_BYTES,
    backup_count: int = BACKUP_COUNT,
) -> RotatingLogFile:
    """Send this process's output to *path*, as described in the module docstring."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            try:
                stream.flush()
            except (OSError, ValueError):
                pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        # Native libraries and inherited handles write to the standard
        # descriptors directly, bypassing sys.stdout and sys.stderr.
        for target in (1, 2):
            if fd != target:
                os.dup2(fd, target)
    finally:
        # A process started without standard streams can get 1 or 2 here.
        if fd not in (1, 2):
            os.close(fd)
    sink = RotatingLogFile(path, 2, max_bytes=max_bytes, backup_count=backup_count)
    sink.rotate_if_full()
    stdout, stderr = TimestampedStream(sink), TimestampedStream(sink)
    sys.stdout, sys.stderr = stdout, stderr
    atexit.register(stdout.drain)
    atexit.register(stderr.drain)
    # Uvicorn's logging setup replaces this logger's handlers but keeps its
    # filters, so the filter survives the server starting.
    logging.getLogger("uvicorn.access").addFilter(HealthCheckFilter())
    return sink


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else list(argv)
    if not args:
        sys.exit(
            "usage: python -m openjarvis.cli.server_log LOG_FILE COMMAND [ARGS]..."
        )
    try:
        install(Path(args[0]))
    except OSError as exc:
        # The server matters more than its log: keep the plain output that
        # the launching process already sends to the same file.
        print(f"Could not set up the rotating server log: {exc}", file=sys.stderr)
    sys.argv = [sys.argv[0], *args[1:]]
    from openjarvis.cli import main as cli_main

    cli_main()


if __name__ == "__main__":
    main()
