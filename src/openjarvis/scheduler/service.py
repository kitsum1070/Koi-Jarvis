"""Run the task scheduler inside a long-running process.

Two processes can host the scheduler: ``jarvis serve`` (when
``[scheduler] enabled = true``) and ``jarvis scheduler start``. Both use
:class:`SchedulerService`. They may run at the same time against the same
database: a lease stored in that database elects one of them to execute due
tasks, and the other stands by and takes over if the first one stops.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, List, Optional

logger = logging.getLogger(__name__)


def scheduler_db_path(config: Any) -> str:
    """Return the scheduler database path configured in ``[scheduler]``."""
    configured = getattr(getattr(config, "scheduler", None), "db_path", "") or ""
    if configured:
        return str(Path(configured).expanduser())
    from openjarvis.core.config import DEFAULT_CONFIG_DIR

    return str(DEFAULT_CONFIG_DIR / "scheduler.db")


class SchedulerService:
    """Owns a running :class:`~openjarvis.scheduler.scheduler.TaskScheduler`.

    Parameters
    ----------
    system:
        A ``JarvisSystem`` used to execute tasks. If it has no scheduler yet,
        one is created from ``[scheduler]`` settings.
    label:
        Short name for this process in the lease owner (``serve``, ``cli``).
    poll_interval:
        Overrides ``[scheduler] poll_interval`` when given.
    """

    def __init__(
        self,
        system: Any,
        *,
        label: str = "",
        poll_interval: Optional[int] = None,
        close_on_stop: Optional[List[Any]] = None,
    ) -> None:
        self._system = system
        self._close_on_stop = list(close_on_stop or [])
        self._label = label
        self._poll_interval = poll_interval
        self._owned_store: Any = None
        self._started = False
        self.activated_operators: List[str] = []

    @property
    def scheduler(self) -> Any:
        return self._system.scheduler

    def start(self) -> bool:
        """Start polling; return whether this process holds the lease now."""
        from openjarvis.scheduler.scheduler import TaskScheduler
        from openjarvis.scheduler.store import SchedulerStore

        config = getattr(self._system, "config", None)
        scheduler = getattr(self._system, "scheduler", None)
        if scheduler is None:
            store = SchedulerStore(db_path=scheduler_db_path(config))
            self._owned_store = store
            scheduler = TaskScheduler(
                store,
                system=self._system,
                poll_interval=self._poll_interval
                or getattr(getattr(config, "scheduler", None), "poll_interval", 60),
                bus=getattr(self._system, "bus", None),
            )
            self._system.scheduler = scheduler
            self._system.scheduler_store = store
        else:
            scheduler.set_system(self._system)
            if self._poll_interval:
                scheduler._poll_interval = self._poll_interval
        if self._label:
            scheduler._owner = f"{scheduler.owner}:{self._label}"

        self.activated_operators = self._activate_configured_operators(config)

        holds = scheduler.renew_lease()
        scheduler.start()
        self._started = True
        if not holds:
            logger.info(
                "Another scheduler process (%s) is executing tasks; this one "
                "stands by.",
                scheduler.lease_holder(),
            )
        return holds

    def _activate_configured_operators(self, config: Any) -> List[str]:
        ids = getattr(getattr(config, "operators", None), "auto_activate", "")
        if not ids:
            return []
        try:
            from openjarvis.operators.manager import OperatorManager

            manager = getattr(self._system, "operator_manager", None)
            if manager is None:
                manager = OperatorManager(self._system)
                self._system.operator_manager = manager
            manager.discover_default()
            return manager.activate_configured(ids)
        except Exception:
            logger.exception("Failed to activate configured operators")
            return []

    def lease_holder(self) -> Optional[str]:
        scheduler = getattr(self._system, "scheduler", None)
        return scheduler.lease_holder() if scheduler is not None else None

    def stop(self) -> None:
        """Stop polling, release the lease and close what this service opened."""
        scheduler = getattr(self._system, "scheduler", None)
        if scheduler is not None and self._started:
            scheduler.stop()
        self._started = False
        if self._owned_store is not None:
            try:
                self._owned_store.close()
            except Exception:
                logger.debug("Scheduler store close failed", exc_info=True)
            self._owned_store = None
        metrics_store = vars(self._system).get("_operator_metrics_store")
        if metrics_store is not None and self._close_on_stop:
            # Only when this service built the system (serve); a CLI system
            # closes its own stores in ``JarvisSystem.close``.
            self._close_on_stop.append(metrics_store)
        for resource in self._close_on_stop:
            try:
                resource.close()
            except Exception:
                logger.debug("Close failed for %r", resource, exc_info=True)
        self._close_on_stop = []


def start_serve_scheduler(config: Any, **components: Any) -> SchedulerService:
    """Build a scheduler system from ``jarvis serve`` components and start it.

    *components* are ``JarvisSystem`` fields already built by the server
    (engine, model, tools, memory backend, security objects, ...). A session
    store is added so operators keep their tick history.
    """
    from openjarvis.system import JarvisSystem

    session_store = components.pop("session_store", None)
    if session_store is None:
        try:
            from openjarvis.sessions.session import SessionStore

            session_store = SessionStore(
                db_path=Path(config.sessions.db_path).expanduser(),
                max_age_hours=config.sessions.max_age_hours,
                consolidation_threshold=config.sessions.consolidation_threshold,
            )
        except Exception as exc:
            logger.debug("Scheduler session store init failed: %s", exc)
    system = JarvisSystem(config=config, session_store=session_store, **components)
    service = SchedulerService(
        system,
        label="serve",
        close_on_stop=[session_store] if session_store is not None else [],
    )
    service.start()
    return service


__all__ = ["SchedulerService", "scheduler_db_path", "start_serve_scheduler"]
