"""Blocking HTTP requests that another thread can cut short.

A model server generates until it has finished or the client goes away. httpx
has no way to cancel a blocking request from another thread, so the socket is
closed underneath it, which the server notices at once.
"""

from __future__ import annotations

import contextlib
import socket
import threading
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from openjarvis.core.run_control import RunControl, RunStopped

_SOCKET_EVENTS = frozenset(
    {"connection.connect_tcp.complete", "connection.start_tls.complete"}
)


class _Connection:
    """One client with one connection, whose socket is therefore known."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self._socket: socket.socket | None = None

    def post(self, path: str, payload: dict[str, Any], run: RunControl):
        return self.client.post(path, json=payload, extensions=self._trace(run))

    def stream(self, path: str, payload: dict[str, Any], run: RunControl):
        return self.client.stream(
            "POST", path, json=payload, extensions=self._trace(run)
        )

    def _trace(self, run: RunControl) -> dict[str, Any]:
        def trace(event: str, info: dict[str, Any]) -> None:
            if event in _SOCKET_EVENTS:
                self._socket = info["return_value"].get_extra_info("socket")
                # Stopped while still connecting, when there was no socket yet.
                run.check()

        return {"trace": trace}

    def cut(self) -> None:
        """Make a request that is waiting on another thread fail now."""
        sock = self._socket
        if sock is None:
            return
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
        # Windows leaves a waiting thread asleep until the socket is closed.
        with contextlib.suppress(OSError):
            sock.close()


class InterruptibleClient:
    """Posts for a run and gives up as soon as the run is stopped.

    Connections are kept for later requests, except the ones that were cut.
    """

    def __init__(self, make_client: Callable[[], httpx.Client]) -> None:
        self._make_client = make_client
        self._idle: list[_Connection] = []
        self._lock = threading.Lock()

    def post(
        self, path: str, payload: dict[str, Any], run: RunControl
    ) -> httpx.Response:
        """POST *payload*; raises ``RunStopped`` if *run* is stopped meanwhile."""
        with self._connection(run) as connection:
            return connection.post(path, payload, run)

    @contextlib.contextmanager
    def stream(
        self, path: str, payload: dict[str, Any], run: RunControl
    ) -> Iterator[httpx.Response]:
        """Like ``post``, for reading the response as it arrives."""
        with self._connection(run) as connection:
            with connection.stream(path, payload, run) as response:
                yield response

    @contextlib.contextmanager
    def _connection(self, run: RunControl) -> Iterator[_Connection]:
        """A connection for one request, cut when *run* is stopped."""
        run.check()
        with self._lock:
            connection = self._idle.pop() if self._idle else None
        if connection is None:
            connection = _Connection(self._make_client())
        try:
            with run.on_stop(connection.cut):
                yield connection
        except Exception as exc:
            connection.client.close()
            if run.stopped and not isinstance(exc, RunStopped):
                raise RunStopped("The run was stopped.") from exc
            raise
        if run.stopped:
            connection.client.close()
            run.check()
        with self._lock:
            self._idle.append(connection)

    def close(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for connection in idle:
            connection.client.close()


__all__ = ["InterruptibleClient"]
