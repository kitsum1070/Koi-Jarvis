"""Stop and follow one agent run without touching the shared agent.

The server runs every chat request on the same agent, so a run cannot be
stopped or watched through the agent itself, or through the process-wide event
bus that other runs publish to. A ``RunControl`` belongs to one request and
travels with it in a context variable. Code that finds no active run behaves
as if this module did not exist.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import threading
from collections.abc import Callable, Iterator
from typing import Any

logger = logging.getLogger(__name__)

EventHandler = Callable[[str, dict[str, Any]], None]


class RunStopped(Exception):
    """The run was stopped, so its next step must not start."""


class RunControl:
    """The stop signal, event listener and changes of one agent run."""

    def __init__(
        self, on_event: EventHandler | None = None, *, preview: bool = False
    ) -> None:
        self._on_event = on_event
        # Whether the listener shows replies while they are being written.
        self.preview = preview and on_event is not None
        self._stopped = threading.Event()
        self._lock = threading.Lock()
        self._stop_callbacks: list[Callable[[], None]] = []
        self._changes: list[str] = []

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    @property
    def changes(self) -> tuple[str, ...]:
        """What the tools of this run have changed so far, oldest first."""
        with self._lock:
            return tuple(self._changes)

    def note_change(self, done: str) -> None:
        """Keep *done*, one line on what a tool of this run has just changed.

        A reply that fails later can then say what is already done.
        """
        with self._lock:
            self._changes.append(done)

    def stop(self) -> None:
        """Stop the run before its next step. Safe to call more than once."""
        with self._lock:
            if self._stopped.is_set():
                return
            self._stopped.set()
            callbacks = list(self._stop_callbacks)
        for callback in callbacks:
            self._call(callback)

    def check(self) -> None:
        """Raise :class:`RunStopped` once the run has been stopped."""
        if self._stopped.is_set():
            raise RunStopped("The run was stopped.")

    @contextlib.contextmanager
    def on_stop(self, callback: Callable[[], None]) -> Iterator[None]:
        """Call *callback* if the run is stopped while the block runs.

        The callback runs on the stopping thread. It runs straight away when
        the run has already been stopped.
        """
        with self._lock:
            already_stopped = self._stopped.is_set()
            if not already_stopped:
                self._stop_callbacks.append(callback)
        if already_stopped:
            self._call(callback)
        try:
            yield
        finally:
            with self._lock:
                if callback in self._stop_callbacks:
                    self._stop_callbacks.remove(callback)

    def emit(self, event: str, data: dict[str, Any]) -> None:
        """Report *event* to this run's listener, never to another run's."""
        if self._on_event is None or self._stopped.is_set():
            return
        try:
            self._on_event(event, data)
        except Exception:  # noqa: BLE001 - a listener must not break the run
            logger.debug("Run event %s could not be reported", event, exc_info=True)

    @staticmethod
    def _call(callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception:  # noqa: BLE001 - the stop signal is already set
            logger.debug("Stop callback failed", exc_info=True)


_current_run: contextvars.ContextVar[RunControl | None] = contextvars.ContextVar(
    "openjarvis_current_run", default=None
)


def current_run() -> RunControl | None:
    """The run this code is part of, or None outside a controlled run."""
    return _current_run.get()


@contextlib.contextmanager
def use_run(run: RunControl | None) -> Iterator[None]:
    """Make *run* the current run inside the block."""
    token = _current_run.set(run)
    try:
        yield
    finally:
        _current_run.reset(token)


def check_stopped() -> None:
    """Raise :class:`RunStopped` if the current run has been stopped."""
    run = _current_run.get()
    if run is not None:
        run.check()


__all__ = ["RunControl", "RunStopped", "check_stopped", "current_run", "use_run"]
