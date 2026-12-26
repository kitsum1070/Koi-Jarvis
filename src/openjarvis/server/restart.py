"""Restart the server from the dashboard.

A process cannot replace itself on Windows, so the running server starts its
successor first and then stops the way it always does. The successor waits for
it to be gone before it opens any data (``daemon_cmd.wait_for_predecessor``).
The registration in ``server.json`` passes from one to the other in one step, so
``jarvis start``, ``jarvis gui`` and Koi see a server that is starting, not one
that is missing.
"""

from __future__ import annotations

import inspect
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from openjarvis.server.work import running_agents

logger = logging.getLogger(__name__)

# How long a reply or an open stream may go on once the server is to stop.
_CLOSING_SECONDS = 3
_CHECK_SECONDS = 0.5


class RestartRefused(Exception):
    """Why the server will not restart; the message is for the user."""


def _managed_elsewhere() -> bool:
    """Whether something starts and stops this process itself.

    It would stop the successor together with this server, or start a second one.
    """
    return (
        os.getpid() == 1
        or os.environ.get("SYSTEMD_EXEC_PID") == str(os.getpid())
        or os.environ.get("XPC_SERVICE_NAME", "").startswith("com.openjarvis")
    )


def _check_settings() -> None:
    """Refuse when the next start would fail on config.toml."""
    from openjarvis.core.config import load_config

    try:
        # Past its cache, which still has what this server was started with.
        inspect.unwrap(load_config)()
    except Exception as exc:  # noqa: BLE001 - whatever it is, a start would fail
        raise RestartRefused(
            "Jarvis would not start again, because config.toml has a mistake. "
            f"Correct it first. {exc}"
        ) from exc


class Restarter:
    """Starts this server's successor, now or once nothing is under way."""

    def __init__(self, options: list[str], environment: Mapping[str, str]) -> None:
        # Tells the page that a different server answers now.
        self.instance = uuid.uuid4().hex
        self.waiting = False
        self.restarting = False
        self.error = ""
        self.start_seconds = 0.0
        self._options = options
        self._environment = dict(environment)
        self._server: Any = None
        self._lock = threading.Lock()
        self._cancelled = threading.Event()

    def ready(self, server: Any) -> None:
        """*server* (Uvicorn's) is listening now."""
        import psutil

        self._server = server
        self.start_seconds = max(0.0, time.time() - psutil.Process().create_time())

    def problem(self) -> str:
        """Why a restart cannot be offered, or nothing."""
        if self._server is None:
            return "Jarvis has not finished starting."
        if _managed_elsewhere():
            return (
                "This Jarvis is run by a service manager or a container. "
                "Restart it there."
            )
        return ""

    def request(self, busy: Callable[[], list[str]], *, now: bool) -> None:
        """Restart when *busy* is empty, or straight away.

        Raises :class:`RestartRefused` when it cannot be done.
        """
        problem = self.problem()
        if problem:
            raise RestartRefused(problem)
        _check_settings()
        with self._lock:
            self.error = ""
            if self.restarting or (self.waiting and not now):
                return
            if now:
                self._go()
                return
            self.waiting = True
            self._cancelled = cancelled = threading.Event()
        threading.Thread(
            target=self._wait, args=(busy, cancelled), daemon=True, name="restart"
        ).start()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled.set()
            self.waiting = False

    def _wait(self, busy: Callable[[], list[str]], cancelled: threading.Event) -> None:
        # Quiet twice in a row: one piece of work is often followed by the next.
        quiet = 0
        while quiet < 2:
            if cancelled.wait(_CHECK_SECONDS):
                return
            try:
                quiet = 0 if busy() else quiet + 1
            except Exception:  # noqa: BLE001 - for example a locked database
                logger.debug("Could not see what is under way", exc_info=True)
                quiet = 0
        with self._lock:
            if cancelled.is_set() or self.restarting:
                return
            try:
                self._go()
            except RestartRefused as exc:
                self.waiting = False
                self.error = str(exc)

    def _go(self) -> None:
        """Start the successor and stop this server. Called with the lock held."""
        from openjarvis.cli.daemon_cmd import start_successor

        try:
            start_successor(self._options, self._environment)
        except Exception as exc:  # noqa: BLE001 - this server simply goes on
            logger.warning("Could not start a new server", exc_info=True)
            raise RestartRefused(
                f"Jarvis could not restart and is still running. {exc}"
            ) from exc
        logger.info("Restarting")
        self.waiting = False
        self.restarting = True
        self._server.config.timeout_graceful_shutdown = _CLOSING_SECONDS
        self._server.should_exit = True


router = APIRouter(prefix="/v1/server/restart", tags=["server"])


class RestartRequest(BaseModel):
    when: Literal["idle", "now"] = "idle"


def _busy(state: Any) -> list[str]:
    found = state.work.current()
    agents = running_agents(getattr(state, "agent_manager", None))
    return [*found, *agents]


def _restarter(request: Request) -> Restarter:
    restarter = getattr(request.app.state, "restarter", None)
    if restarter is None:
        raise HTTPException(409, "This Jarvis cannot restart itself.")
    return restarter


def _shown(request: Request) -> dict[str, Any]:
    from openjarvis.cli.daemon_cmd import _LOG_FILE

    restarter = _restarter(request)
    return {
        "instance": restarter.instance,
        "problem": restarter.problem(),
        "busy": _busy(request.app.state),
        "waiting": restarter.waiting,
        "restarting": restarter.restarting,
        "error": restarter.error,
        "start_seconds": round(restarter.start_seconds, 1),
        "log": str(_LOG_FILE),
    }


@router.get("")
def show(request: Request) -> dict[str, Any]:
    return _shown(request)


@router.post("")
def restart(body: RestartRequest, request: Request) -> dict[str, Any]:
    state = request.app.state
    try:
        _restarter(request).request(lambda: _busy(state), now=body.when == "now")
    except RestartRefused as exc:
        raise HTTPException(409, str(exc)) from exc
    return _shown(request)


@router.delete("")
def cancel(request: Request) -> dict[str, Any]:
    _restarter(request).cancel()
    return _shown(request)


__all__ = ["RestartRefused", "Restarter", "router"]
