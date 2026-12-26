"""What the server is in the middle of, so that a restart can wait for it."""

from __future__ import annotations

import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

from openjarvis.core.events import Event, EventType

REPLY = "A reply is being written."
MESSAGE = "A message is being answered."
SCHEDULED = "A scheduled task is running."
CHANGE = "Something is being saved or processed."

_READS = frozenset({"GET", "HEAD", "OPTIONS"})
_REPLY_PATHS = ("/v1/chat/completions", "/v1/research")
# Asking for a restart is not work, and a model can load again afterwards.
_NOT_WORK = ("/v1/server/restart", "/v1/buddy/warm")


class WorkTracker:
    """Counts what is under way, by the sentence that describes it."""

    def __init__(self, bus: Any = None) -> None:
        self._lock = threading.Lock()
        self._counts: Counter[str] = Counter()
        self._tasks: set[str] = set()
        if bus is not None:
            bus.subscribe(EventType.SCHEDULER_TASK_START, self._task_started)
            bus.subscribe(EventType.SCHEDULER_TASK_END, self._task_ended)

    @contextmanager
    def doing(self, what: str) -> Iterator[None]:
        with self._lock:
            self._counts[what] += 1
        try:
            yield
        finally:
            with self._lock:
                self._counts[what] -= 1

    def _task_started(self, event: Event) -> None:
        with self._lock:
            self._tasks.add(str((event.data or {}).get("task_id")))

    def _task_ended(self, event: Event) -> None:
        with self._lock:
            self._tasks.discard(str((event.data or {}).get("task_id")))

    def current(self) -> list[str]:
        with self._lock:
            found = [what for what, count in self._counts.items() if count > 0]
            return [*found, SCHEDULED] if self._tasks else found


class WorkMiddleware:
    """Counts a request that changes something until its answer is complete.

    Reads are left out: they can be repeated, and some stay open for as long as
    a page does.
    """

    def __init__(self, app: ASGIApp, tracker: WorkTracker) -> None:
        self.app = app
        self.tracker = tracker

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in _READS:
            await self.app(scope, receive, send)
            return
        path = scope["path"].rstrip("/")
        if path in _NOT_WORK:
            await self.app(scope, receive, send)
            return
        agent_chat = path.startswith("/v1/managed-agents/") and path.endswith(
            "/messages"
        )
        reply = agent_chat or path in _REPLY_PATHS
        with self.tracker.doing(REPLY if reply else CHANGE):
            await self.app(scope, receive, send)


def running_agents(manager: Any) -> list[str]:
    """The names of the agents that are running, in a sentence each."""
    if manager is None:
        return []
    # One that has not been heard of for this long ended without saying so.
    oldest = time.time() - manager._STALE_TICK_SECONDS
    return [
        f"The agent {agent['name']} is running."
        for agent in manager.list_agents()
        if agent["status"] == "running" and (agent.get("updated_at") or 0) > oldest
    ]


__all__ = [
    "CHANGE",
    "MESSAGE",
    "REPLY",
    "SCHEDULED",
    "WorkMiddleware",
    "WorkTracker",
    "running_agents",
]
