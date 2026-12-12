"""Task scheduler — cron/interval/once execution with background polling."""

from __future__ import annotations

import logging
import os
import socket
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

from openjarvis.scheduler.store import SchedulerStore

logger = logging.getLogger(__name__)

# Event type strings (avoids editing core EventType enum)
SCHEDULER_TASK_START = "scheduler_task_start"
SCHEDULER_TASK_END = "scheduler_task_end"


@dataclass(slots=True)
class ScheduledTask:
    """A task scheduled for future or recurring execution."""

    id: str
    prompt: str
    schedule_type: str  # "cron" | "interval" | "once"
    schedule_value: str  # cron expression, interval seconds, ISO datetime
    context_mode: str = "isolated"
    status: str = "active"
    next_run: Optional[str] = None
    last_run: Optional[str] = None
    agent: str = "simple"
    tools: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dict for store persistence."""
        return {
            "id": self.id,
            "prompt": self.prompt,
            "schedule_type": self.schedule_type,
            "schedule_value": self.schedule_value,
            "context_mode": self.context_mode,
            "status": self.status,
            "next_run": self.next_run,
            "last_run": self.last_run,
            "agent": self.agent,
            "tools": self.tools,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> ScheduledTask:
        """Deserialize from a plain dict."""
        return cls(
            id=d["id"],
            prompt=d["prompt"],
            schedule_type=d["schedule_type"],
            schedule_value=d["schedule_value"],
            context_mode=d.get("context_mode", "isolated"),
            status=d.get("status", "active"),
            next_run=d.get("next_run"),
            last_run=d.get("last_run"),
            agent=d.get("agent", "simple"),
            tools=d.get("tools", ""),
            metadata=d.get("metadata", {}),
        )


def _now_iso() -> str:
    """Return current UTC time as ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# Name of the database lease that elects the one process allowed to execute
# due tasks when several share a scheduler database.
LEASE_NAME = "task_scheduler"


class TaskScheduler:
    """Scheduler that polls for due tasks and executes them.

    Parameters
    ----------
    store:
        The persistence backend.
    system:
        Optional ``JarvisSystem`` instance for executing prompts.
    poll_interval:
        Seconds between poll cycles (default 60).
    bus:
        Optional event bus for publishing scheduler events.
    clock:
        Returns the current time as an aware ``datetime`` (UTC by default).
        Injected by tests.
    owner:
        Identity used for the database lease. Only the process holding the
        lease executes due tasks, so ``jarvis serve`` and
        ``jarvis scheduler start`` can share a database without running a
        task twice. Defaults to ``host:pid:random``.
    lease_ttl:
        Seconds a lease stays valid without renewal. A process that dies
        hands over to a standby process after at most this long.
    """

    def __init__(
        self,
        store: SchedulerStore,
        system: Any = None,
        *,
        poll_interval: int = 60,
        bus: Any = None,
        clock: Optional[Callable[[], datetime]] = None,
        owner: Optional[str] = None,
        lease_ttl: float = 90.0,
    ) -> None:
        self._store = store
        self._system = system
        self._poll_interval = poll_interval
        self._bus = bus
        self._clock = clock or _utc_now
        self._owner = owner or (
            f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        )
        self._lease_ttl = max(float(lease_ttl), 1.0)
        self._holds_lease = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._heartbeat: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    @property
    def owner(self) -> str:
        return self._owner

    @property
    def holds_lease(self) -> bool:
        return self._holds_lease

    def set_system(self, system: Any) -> None:
        """Deferred system injection, called once ``JarvisSystem`` exists."""
        self._system = system

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc)

    def _now_iso(self) -> str:
        return self._now().isoformat()

    # -- Public API ----------------------------------------------------------

    def start(self) -> None:
        """Start the background polling daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        # Take the lease before returning so callers can report whether this
        # process executes tasks or stands by.
        self.renew_lease()
        self._thread = threading.Thread(
            target=self._poll_loop, daemon=True, name="jarvis-scheduler"
        )
        self._thread.start()
        self._heartbeat = threading.Thread(
            target=self._heartbeat_loop, daemon=True, name="jarvis-scheduler-lease"
        )
        self._heartbeat.start()
        logger.info("Scheduler started (poll_interval=%ds)", self._poll_interval)

    def stop(self) -> None:
        """Signal the background thread to stop and wait for it."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=self._poll_interval + 5)
            self._thread = None
        if self._heartbeat is not None:
            self._heartbeat.join(timeout=5)
            self._heartbeat = None
        self._release_lease()
        logger.info("Scheduler stopped")

    # -- Lease ----------------------------------------------------------------

    def renew_lease(self) -> bool:
        """Acquire or renew the execution lease; return whether it is held."""
        acquire = getattr(self._store, "acquire_lease", None)
        if acquire is None:
            # Stores without lease support (in-memory test doubles) behave as
            # a single-process scheduler.
            self._holds_lease = True
            return True
        held_before = self._holds_lease
        try:
            with self._lock:
                held = bool(
                    acquire(
                        LEASE_NAME,
                        self._owner,
                        self._now().timestamp(),
                        self._lease_ttl,
                    )
                )
        except Exception:
            logger.exception("Scheduler lease renewal failed")
            held = False
        self._holds_lease = held
        if held and not held_before:
            logger.info("Scheduler %s is now executing due tasks", self._owner)
        elif not held and held_before:
            logger.warning("Scheduler %s lost its lease; standing by", self._owner)
        return held

    def lease_holder(self) -> Optional[str]:
        """Return the owner currently executing tasks, if any."""
        holder = getattr(self._store, "lease_holder", None)
        if holder is None:
            return self._owner if self._holds_lease else None
        with self._lock:
            return holder(LEASE_NAME, self._now().timestamp())

    def _release_lease(self) -> None:
        release = getattr(self._store, "release_lease", None)
        if release is None or not self._holds_lease:
            self._holds_lease = False
            return
        try:
            with self._lock:
                release(LEASE_NAME, self._owner)
        except Exception:
            logger.debug("Scheduler lease release failed", exc_info=True)
        self._holds_lease = False

    def _heartbeat_loop(self) -> None:
        # Renew independently of the poll loop so a long-running task does not
        # let the lease lapse and invite a second process to start executing.
        interval = max(self._lease_ttl / 3.0, 0.5)
        while not self._stop_event.wait(timeout=interval):
            if self._holds_lease:
                self.renew_lease()

    def create_task(
        self,
        prompt: str,
        schedule_type: str,
        schedule_value: str,
        **kwargs: Any,
    ) -> ScheduledTask:
        """Create and persist a new scheduled task.

        Pass ``task_id`` for a deterministic ID (used by operators).
        """
        task = ScheduledTask(
            id=kwargs.get("task_id") or uuid.uuid4().hex[:16],
            prompt=prompt,
            schedule_type=schedule_type,
            schedule_value=schedule_value,
            agent=kwargs.get("agent", "simple"),
            tools=kwargs.get("tools", ""),
            context_mode=kwargs.get("context_mode", "isolated"),
            metadata=kwargs.get("metadata", {}),
        )
        task.next_run = self._compute_next_run(task)
        with self._lock:
            self._store.save_task(task.to_dict())
        return task

    def get_task(self, task_id: str) -> Optional[ScheduledTask]:
        """Return one task, or ``None`` if it does not exist."""
        with self._lock:
            d = self._store.get_task(task_id)
        return ScheduledTask.from_dict(d) if d is not None else None

    def save_task(self, task: ScheduledTask, *, reschedule: bool = False) -> None:
        """Persist *task*; recompute ``next_run`` from now if *reschedule*."""
        if reschedule:
            task.next_run = self._compute_next_run(task)
        with self._lock:
            self._store.save_task(task.to_dict())

    def list_tasks(self, *, status: Optional[str] = None) -> List[ScheduledTask]:
        """Return tasks, optionally filtered by *status*."""
        with self._lock:
            rows = self._store.list_tasks(status=status)
        return [ScheduledTask.from_dict(r) for r in rows]

    def pause_task(self, task_id: str) -> None:
        """Pause an active task."""
        with self._lock:
            d = self._store.get_task(task_id)
            if d is None:
                raise KeyError(f"Task not found: {task_id}")
            d["status"] = "paused"
            self._store.update_task(d)

    def resume_task(self, task_id: str) -> None:
        """Resume a paused task."""
        with self._lock:
            d = self._store.get_task(task_id)
            if d is None:
                raise KeyError(f"Task not found: {task_id}")
            d["status"] = "active"
            # Recompute next_run from now
            task = ScheduledTask.from_dict(d)
            task.next_run = self._compute_next_run(task)
            self._store.update_task(task.to_dict())

    def cancel_task(self, task_id: str) -> None:
        """Cancel a task (sets status to cancelled)."""
        with self._lock:
            d = self._store.get_task(task_id)
            if d is None:
                raise KeyError(f"Task not found: {task_id}")
            d["status"] = "cancelled"
            d["next_run"] = None
            self._store.update_task(d)

    # -- Background loop -----------------------------------------------------

    def _poll_loop(self) -> None:
        """Poll for due tasks and execute them until stopped."""
        while not self._stop_event.is_set():
            try:
                self.run_pending()
            except Exception:
                logger.exception("Scheduler poll error")
            self._stop_event.wait(timeout=self._poll_interval)

    def run_pending(self) -> int:
        """Execute every task that is due now; return how many ran.

        Does nothing unless this scheduler holds the execution lease. Each
        due task is claimed atomically first, which moves its ``next_run`` to
        the next occurrence after *now*. A task that missed several
        occurrences while no scheduler was running therefore runs once, not
        once per missed occurrence.
        """
        if not self.renew_lease():
            return 0
        now = self._now_iso()
        with self._lock:
            due = self._store.get_due_tasks(now)
        ran = 0
        for task_dict in due:
            if self._stop_event.is_set():
                break
            task = ScheduledTask.from_dict(task_dict)
            if not self._claim(task, now):
                continue
            self._execute_task(task)
            ran += 1
        return ran

    def _claim(self, task: ScheduledTask, now_iso: str) -> bool:
        claim = getattr(self._store, "claim_task", None)
        if claim is None:
            return True
        probe = ScheduledTask.from_dict(task.to_dict())
        probe.last_run = now_iso
        try:
            following = self._compute_next_run(probe)
        except Exception:
            logger.exception("Cannot compute next run for task %s", task.id)
            return False
        with self._lock:
            return bool(claim(task.id, task.next_run, following))

    def _execute_task(self, task: ScheduledTask) -> None:
        """Execute a single due task and log the result."""
        started_at = self._now_iso()

        # Publish start event
        if self._bus is not None:
            self._bus.publish(
                SCHEDULER_TASK_START,
                {"task_id": task.id, "prompt": task.prompt},
            )

        success = False
        result_text = ""
        error_text = ""

        try:
            if self._system is not None:
                raw_tools = (
                    task.tools
                    if isinstance(task.tools, list)
                    else task.tools.split(",")
                )
                tools_list = (
                    [t.strip() for t in raw_tools if t.strip()] if task.tools else []
                )
                meta = task.metadata or {}
                if meta.get("operator_id"):
                    # Operator ticks go through the operator runtime, which
                    # records per-run metrics and enforces the manifest's
                    # capability allow-list and rate limits. Rate-limited or
                    # refused ticks come back as an outcome, not an exception.
                    outcome = self._execute_operator_tick(task, tools_list)
                    result_text = outcome.content
                    error_text = outcome.error
                    success = outcome.success
                else:
                    ask_kwargs: Dict[str, Any] = {
                        "agent": task.agent,
                        "tools": tools_list if tools_list else None,
                    }
                    result = self._system.ask(
                        task.prompt,
                        **ask_kwargs,
                    )
                    # ``JarvisSystem.ask`` returns a result dict; the run log
                    # stores the answer text.
                    if isinstance(result, dict):
                        result_text = str(result.get("content", "") or "")
                    else:
                        result_text = "" if result is None else str(result)
                    success = True
            else:
                result_text = f"[dry-run] Would execute: {task.prompt}"
                success = True
        except Exception as exc:
            error_text = str(exc)
            logger.error("Task %s failed: %s", task.id, exc)

        finished_at = self._now_iso()

        # Log the run
        with self._lock:
            self._store.log_run(
                task_id=task.id,
                started_at=started_at,
                finished_at=finished_at,
                success=success,
                result=result_text,
                error=error_text,
            )

            # Update task state
            d = self._store.get_task(task.id)
            if d is not None:
                d["last_run"] = finished_at
                next_run = self._compute_next_run(ScheduledTask.from_dict(d))
                d["next_run"] = next_run
                if next_run is None:
                    d["status"] = "completed"
                self._store.update_task(d)

        # Publish end event
        if self._bus is not None:
            self._bus.publish(
                SCHEDULER_TASK_END,
                {
                    "task_id": task.id,
                    "success": success,
                    "result": result_text,
                    "error": error_text,
                },
            )

    def _execute_operator_tick(self, task: ScheduledTask, tools_list: List[str]) -> Any:
        from openjarvis.operators.runtime import (
            OperatorRunSpec,
            default_limits_from_config,
            execute_operator_tick,
        )

        spec = OperatorRunSpec.from_task_metadata(
            task.metadata or {},
            prompt=task.prompt,
            agent=task.agent,
            tools=tools_list,
            default_limits=default_limits_from_config(
                getattr(self._system, "config", None)
            ),
        )
        outcome = execute_operator_tick(self._system, spec)
        if outcome.status == "rate_limited":
            logger.info("Task %s skipped: %s", task.id, outcome.error)
        elif not outcome.success:
            logger.error("Task %s failed: %s", task.id, outcome.error)
        return outcome

    def _compute_next_run(self, task: ScheduledTask) -> Optional[str]:
        """Compute the next run time for a task.

        Returns an ISO 8601 string, or ``None`` if the task should not run again.
        """
        now = self._now()

        if task.schedule_type == "once":
            # If already run, no more runs
            if task.last_run is not None:
                return None
            # Otherwise the schedule_value is the target ISO datetime
            return task.schedule_value

        if task.schedule_type == "interval":
            seconds = float(task.schedule_value)
            next_time = now + timedelta(seconds=seconds)
            return next_time.isoformat()

        if task.schedule_type == "cron":
            timezone_name = str((task.metadata or {}).get("timezone") or "") or None
            return self._compute_next_cron(task.schedule_value, now, timezone_name)

        return None

    @staticmethod
    def _compute_next_cron(
        cron_expr: str,
        now: datetime,
        timezone_name: str | None = None,
    ) -> Optional[str]:
        """Compute the next run time from a cron expression.

        Evaluate in the configured IANA timezone and persist the result in UTC.
        Missing cron support is fatal instead of silently changing semantics.
        """
        try:
            from croniter import croniter  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "croniter is required for cron schedules; reinstall OpenJarvis"
            ) from exc

        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        local_now = now.astimezone(ZoneInfo(timezone_name)) if timezone_name else now
        next_local = croniter(cron_expr, local_now).get_next(datetime)
        if next_local.tzinfo is None:
            next_local = next_local.replace(tzinfo=local_now.tzinfo)
        return next_local.astimezone(timezone.utc).isoformat()


__all__ = [
    "LEASE_NAME",
    "SCHEDULER_TASK_END",
    "SCHEDULER_TASK_START",
    "ScheduledTask",
    "TaskScheduler",
]
