"""AgentScheduler — cron/interval tick scheduling for managed agents."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from openjarvis.agents.budget import over_budget
from openjarvis.agents.schedule import schedule_of, schedule_problem
from openjarvis.core.events import EventType

if TYPE_CHECKING:
    from openjarvis.agents.executor import AgentExecutor
    from openjarvis.agents.manager import AgentManager

logger = logging.getLogger(__name__)

#: How long after the start an agent runs whose time passed while Jarvis was closed.
CATCH_UP_DELAY = 60.0


def _next_cron_fire(
    cron_expr: str,
    now: float | None = None,
    timezone_name: str | None = None,
) -> float:
    """Calculate the next fire time for a cron expression.

    ``timezone_name`` is an optional IANA timezone. Without one, preserve the
    historical host-local interpretation. Missing cron support is fatal: an
    hourly approximation would silently change the schedule's meaning.
    """
    try:
        from croniter import croniter
    except ImportError as exc:
        raise RuntimeError(
            "croniter is required for cron schedules; reinstall OpenJarvis"
        ) from exc

    base = time.time() if now is None else now
    tz = ZoneInfo(timezone_name) if timezone_name else None
    dt = (
        datetime.fromtimestamp(base, tz=tz)
        if tz is not None
        else datetime.fromtimestamp(base).astimezone()
    )
    cron = croniter(cron_expr, dt)
    next_dt = cron.get_next(datetime)
    return next_dt.timestamp()


def _next_fire(
    schedule_type: str, value: Any, timezone_name: str | None, after: float
) -> float:
    """When a schedule is due next after the moment *after*."""
    if schedule_type == "cron":
        return _next_cron_fire(str(value), after, timezone_name)
    if schedule_type == "interval":
        return after + float(value)
    return float("inf")  # Manual: never auto-fires


class AgentScheduler:
    """Schedules managed agent ticks based on cron/interval configs.

    Runs a background thread that checks for due agents and dispatches
    ticks to the executor. Each agent's database row says what its schedule
    counts from, so closing Jarvis does not start the count again. An agent
    whose time passed meanwhile runs once, soon after the start, however many
    times it missed.
    """

    def __init__(
        self,
        manager: AgentManager,
        executor: AgentExecutor | Any,
        tick_interval: float = 1.0,
        event_bus: Any = None,
    ) -> None:
        self._manager = manager
        self._executor = executor
        self._tick_interval = tick_interval
        self._bus = event_bus
        # agent_id -> {schedule_type, schedule_value, next_fire}
        self._agents: dict[str, dict] = {}
        # agent_id -> the schedule already reported as unable to run
        self._unreadable: dict[str, tuple] = {}
        self._tick_counts: dict[str, int] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    @property
    def registered_agents(self) -> set[str]:
        with self._lock:
            return set(self._agents.keys())

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def register_agent(self, agent_id: str, *, from_now: bool = True) -> None:
        """Register an agent for scheduling.

        The schedule counts from now, as for one that has just been set, or
        with ``from_now=False`` from where it was when Jarvis was closed.
        """
        agent = self._manager.get_agent(agent_id)
        if agent is None:
            raise ValueError(f"Agent {agent_id} not found")

        config = agent.get("config", {})
        schedule_type = config.get("schedule_type", "manual")
        schedule_value = config.get("schedule_value", 0)
        timezone_name = config.get("timezone") or None

        now = time.time()
        # Agents from before this was recorded have only their last run.
        since = agent["scheduled_from"] or agent["last_run_at"] or agent["created_at"]
        # A clock that was set back must not hold up the schedule.
        after = now if from_now else min(now, since)
        next_fire = _next_fire(schedule_type, schedule_value, timezone_name, after)
        if next_fire <= now and not from_now:
            logger.info("Agent %s missed its time and will run shortly", agent_id)
            next_fire = now + CATCH_UP_DELAY
        if from_now and next_fire != float("inf"):
            self._manager.mark_scheduled(agent_id, now)

        with self._lock:
            self._agents[agent_id] = {
                "schedule_type": schedule_type,
                "schedule_value": schedule_value,
                "timezone": timezone_name,
                "schedule": schedule_of(config),
                "next_fire": next_fire,
            }

        logger.info(
            "Registered agent %s (%s), next fire: %s",
            agent_id,
            schedule_type,
            next_fire,
        )

    def deregister_agent(self, agent_id: str) -> None:
        """Remove an agent from scheduling."""
        with self._lock:
            self._agents.pop(agent_id, None)
        logger.info("Deregistered agent %s", agent_id)

    def sync(self) -> None:
        """Match the registered agents to the saved ones.  Never raises.

        Other processes change agents too (``jarvis agents launch``), and an
        agent that failed must keep its schedule, so this runs at start-up and
        regularly after it. An agent whose schedule cannot run is left out
        without holding up the others.
        """
        try:
            agents = self._manager.list_agents()
        except Exception:
            logger.exception("Could not read the agents to schedule")
            return
        for agent in agents:
            try:
                self._sync_agent(agent)
            except Exception:
                logger.exception("Could not schedule agent %s", agent.get("id"))
        saved = {agent["id"] for agent in agents}
        for agent_id in self.registered_agents - saved:
            # Created after the list was read, unless it is gone or archived.
            agent = self._manager.get_agent(agent_id)
            if agent is None or agent["status"] == "archived":
                self.deregister_agent(agent_id)

    def _sync_agent(self, agent: dict) -> None:
        agent_id = agent["id"]
        if agent["status"] == "budget_exceeded" and not over_budget(agent):
            # Its limit was raised, or never was one (see ``over_budget``).
            self._manager.resume_agent(agent_id)
            self.deregister_agent(agent_id)
        wanted = schedule_of(agent.get("config") or {})
        with self._lock:
            known = self._agents.get(agent_id)
        if wanted[0] == "manual" and known is None:
            return
        problem = schedule_problem(agent.get("config") or {})
        if problem:
            if known is not None:
                self.deregister_agent(agent_id)
            if self._unreadable.get(agent_id) != wanted:
                self._unreadable[agent_id] = wanted
                logger.warning(
                    "Agent %s (%s) will not run by itself: %s",
                    agent.get("name"),
                    agent_id,
                    problem,
                )
            return
        self._unreadable.pop(agent_id, None)
        if known is None or known["schedule"] != wanted:
            self.register_agent(agent_id, from_now=known is not None)

    def start(self) -> None:
        """Start the scheduler background thread."""
        if self.is_running:
            return
        if self._bus:
            self._bus.subscribe(EventType.AGENT_TICK_END, self._on_tick_event)
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="agent-scheduler"
        )
        self._thread.start()
        logger.info("Agent scheduler started")

    def request_stop(self) -> None:
        """Prevent new scheduled ticks without waiting for the worker."""

        self._stop_event.set()
        if self._bus:
            self._bus.unsubscribe(EventType.AGENT_TICK_END, self._on_tick_event)

    def wait_stopped(self, timeout: float = 10.0) -> bool:
        """Wait for an active tick to finish, retaining live thread state."""

        thread = self._thread
        if thread is None:
            return True
        if thread is threading.current_thread():
            return False
        thread.join(timeout=timeout)
        if thread.is_alive():
            logger.warning("Agent scheduler did not stop within %.1fs", timeout)
            return False
        if self._thread is thread:
            self._thread = None
        return True

    def stop(self, timeout: float = 10.0) -> None:
        """Stop dispatching and wait for the scheduler worker."""

        self.request_stop()
        if self.wait_stopped(timeout=timeout):
            logger.info("Agent scheduler stopped")

    def _loop(self) -> None:
        """Main scheduler loop."""
        last_reconcile = 0.0
        reconcile_interval = 30
        while not self._stop_event.is_set():
            try:
                self._check_due_agents()
                now = time.time()
                if now - last_reconcile >= reconcile_interval:
                    self.sync()
                    self._reconcile()
                    last_reconcile = now
            except Exception:
                logger.exception("Scheduler tick error")
            self._stop_event.wait(self._tick_interval)

    def _check_due_agents(self) -> None:
        """Check all registered agents and fire those that are due."""
        now = time.time()

        with self._lock:
            due = [
                (aid, info)
                for aid, info in self._agents.items()
                if info["next_fire"] <= now
            ]

        for agent_id, info in due:
            if self._stop_event.is_set():
                break
            agent = self._manager.get_agent(agent_id)
            if agent is None or agent["status"] in (
                "paused",
                "archived",
                "running",
                "budget_exceeded",
                "stalled",
            ):
                continue

            logger.info("Firing tick for agent %s", agent_id)
            # Before the run: one that is cut short may already have acted, so
            # it is not repeated at the next start.
            self._manager.mark_scheduled(agent_id, now)
            try:
                self._executor.execute_tick(agent_id)
            except Exception:
                logger.exception("Error executing tick for agent %s", agent_id)

            # Update next fire time, unless the schedule changed during the run
            with self._lock:
                if self._agents.get(agent_id) is info:
                    info["next_fire"] = _next_fire(
                        info["schedule_type"],
                        info["schedule_value"],
                        info.get("timezone"),
                        now,
                    )

    def _reconcile(self) -> None:
        """Check running agents for stalls and handle retries."""
        agents = self._manager.list_agents()
        now = time.time()

        for agent in agents:
            if agent["status"] != "running":
                continue

            config = agent.get("config", {})
            timeout = config.get("timeout_seconds", 0)
            if timeout <= 0:
                continue

            last_activity = agent.get("last_activity_at")
            if last_activity is None:
                continue

            if now - last_activity <= timeout:
                continue

            # Agent is stalled
            max_retries = config.get("max_stall_retries", 5)
            current_retries = agent.get("stall_retries", 0)

            if current_retries >= max_retries:
                self._manager.end_tick(agent["id"], "error")
                logger.warning(
                    "Agent %s stall retries exhausted (%d/%d), setting error",
                    agent["id"],
                    current_retries,
                    max_retries,
                )
            else:
                self._manager.end_tick(agent["id"])  # Release concurrency guard
                self._manager.update_agent(
                    agent["id"],
                    stall_retries=current_retries + 1,
                )
                if self._bus:
                    self._bus.publish(
                        EventType.AGENT_STALL_DETECTED,
                        {
                            "agent_id": agent["id"],
                            "last_activity_at": last_activity,
                            "stall_retries": current_retries + 1,
                        },
                    )
                logger.warning(
                    "Agent %s stalled (retry %d/%d)",
                    agent["id"],
                    current_retries + 1,
                    max_retries,
                )

    # -- Learning tick counting ------------------------------------------------

    def _on_tick_completed(self, agent_id: str) -> None:
        """Track completed ticks and trigger learning if schedule is met."""
        self._tick_counts[agent_id] = self._tick_counts.get(agent_id, 0) + 1

        agent = self._manager.get_agent(agent_id)
        if agent is None:
            return

        config = agent.get("config", {})
        if not config.get("learning_enabled", False):
            return

        schedule = config.get("learning_schedule", "every_20_ticks")
        if schedule.startswith("every_"):
            try:
                threshold = int(schedule.split("_")[1].replace("ticks", ""))
            except (IndexError, ValueError):
                threshold = 20
        else:
            return

        if self._tick_counts[agent_id] >= threshold:
            self._tick_counts[agent_id] = 0
            if self._bus:
                self._bus.publish(
                    EventType.AGENT_LEARNING_STARTED,
                    {
                        "agent_id": agent_id,
                    },
                )
            logger.info(
                "Learning triggered for agent %s after %d ticks",
                agent_id,
                threshold,
            )

    def _on_tick_event(self, event: Any) -> None:
        """Handle AGENT_TICK_END to count ticks."""
        agent_id = event.data.get("agent_id")
        if agent_id and event.data.get("status") == "ok":
            self._on_tick_completed(agent_id)
