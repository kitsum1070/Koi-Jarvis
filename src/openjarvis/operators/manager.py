"""Operator manager — lifecycle management for autonomous operators."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from openjarvis.operators.loader import load_operator
from openjarvis.operators.runtime import (
    LEGACY_METRIC_ALIASES,
    LEGACY_UNSUPPORTED_METRICS,
    TICK_PROMPT,
    OperatorCapabilityError,
    OperatorRunSpec,
    OperatorTickOutcome,
    attach_operator_metrics_store,
    custom_metric_names,
    default_limits_from_config,
    execute_operator_tick,
    find_capability_violations,
    get_operator_metrics_store,
)
from openjarvis.operators.types import OperatorLimits, OperatorManifest

logger = logging.getLogger(__name__)

# Default tick prompt sent to the operative agent
_TICK_PROMPT = TICK_PROMPT

# Manifests shipped with the package.
BUILTIN_OPERATORS_DIR = Path(__file__).resolve().parent / "data"


class OperatorManager:
    """Manages operator manifests and their lifecycle via the TaskScheduler.

    Parameters
    ----------
    system:
        A ``JarvisSystem`` instance (used to access scheduler, session_store,
        memory_backend, and to run operators via ``system.ask()``).
    default_limits:
        Rate limits applied when a manifest's ``[operator.limits]`` leaves a
        value unset. Defaults to the ``[operators]`` config section.
    metrics_store:
        Optional ``OperatorMetricsStore``. Defaults to one backed by the
        telemetry database.
    default_timezone:
        IANA zone for cron schedules whose manifest sets none. Defaults to
        ``[operators] timezone``, else the machine's local zone.
    """

    def __init__(
        self,
        system: Any,
        *,
        default_limits: Optional[OperatorLimits] = None,
        metrics_store: Any = None,
        default_timezone: Optional[str] = None,
    ) -> None:
        self._system = system
        self._manifests: Dict[str, OperatorManifest] = {}
        self._default_timezone = default_timezone
        self._default_limits = default_limits or default_limits_from_config(
            getattr(system, "config", None)
        )
        if metrics_store is not None:
            attach_operator_metrics_store(system, metrics_store)
        self._metrics_store = metrics_store

    @property
    def default_limits(self) -> OperatorLimits:
        return self._default_limits

    @property
    def default_timezone(self) -> str:
        if not self._default_timezone:
            from openjarvis.scheduler.timezones import default_operator_timezone

            self._default_timezone = default_operator_timezone(
                getattr(self._system, "config", None)
            )
        return self._default_timezone

    def schedule_timezone(self, operator_id: str) -> str:
        """Return the zone the operator's cron schedule is evaluated in."""
        manifest = self._manifests.get(operator_id)
        if manifest is None:
            raise KeyError(f"Operator not registered: {operator_id}")
        return manifest.schedule_timezone or self.default_timezone

    @property
    def metrics_store(self) -> Any:
        if self._metrics_store is None:
            self._metrics_store = get_operator_metrics_store(self._system)
        return self._metrics_store

    # -- Registration --------------------------------------------------------

    def register(self, manifest: OperatorManifest) -> None:
        """Register an operator manifest."""
        previous = self._manifests.get(manifest.id)
        self._manifests[manifest.id] = manifest
        if not manifest.required_capabilities and (
            previous is None or previous.required_capabilities
        ):
            logger.warning(
                "Operator %s declares no required_capabilities; its tool calls "
                "are limited only by the global capability policy.",
                manifest.id,
            )
        logger.info("Registered operator: %s", manifest.id)

    def validate_capabilities(self, operator_id: str) -> None:
        """Raise ``OperatorCapabilityError`` if tools exceed the allow-list."""
        manifest = self._manifests.get(operator_id)
        if manifest is None:
            raise KeyError(f"Operator not registered: {operator_id}")
        violations = find_capability_violations(
            manifest.tools, manifest.required_capabilities
        )
        if violations:
            raise OperatorCapabilityError(operator_id, violations)

    def effective_limits(self, operator_id: str) -> OperatorLimits:
        """Return the operator's limits with defaults filled in."""
        manifest = self._manifests.get(operator_id)
        if manifest is None:
            raise KeyError(f"Operator not registered: {operator_id}")
        return manifest.limits.resolved(self._default_limits)

    def discover(self, directory: str | Path) -> List[OperatorManifest]:
        """Discover and register operator manifests from a directory.

        Scans for ``*.toml`` files in *directory* and loads each as an
        operator manifest.
        """
        directory = Path(directory).expanduser()
        found: List[OperatorManifest] = []
        if not directory.is_dir():
            return found
        for toml_path in sorted(directory.glob("*.toml")):
            try:
                manifest = load_operator(toml_path)
                self.register(manifest)
                found.append(manifest)
            except Exception:
                logger.warning("Failed to load operator from %s", toml_path)
        return found

    # -- Lifecycle -----------------------------------------------------------

    def activate(self, operator_id: str) -> str:
        """Activate an operator by creating (or refreshing) its scheduler task.

        Returns the scheduler task ID (deterministic: ``operator:{id}``).
        Activation is stored in the scheduler database, so it survives
        restarts. Activating an operator that is already active refreshes the
        task from the current manifest and keeps its next run unless the
        schedule changed.

        Raises ``KeyError`` if the operator is not registered,
        ``OperatorCapabilityError`` if its tools need capabilities outside
        ``required_capabilities``, or ``RuntimeError`` if the scheduler is
        not available.
        """
        manifest = self._manifests.get(operator_id)
        if manifest is None:
            raise KeyError(f"Operator not registered: {operator_id}")
        self.validate_capabilities(operator_id)

        scheduler = self._system.scheduler
        if scheduler is None:
            raise RuntimeError(
                "TaskScheduler not available. Enable [scheduler] in config."
            )

        task_id = f"operator:{operator_id}"
        tools_str = ",".join(manifest.tools) if manifest.tools else ""
        metadata: Dict[str, Any] = {
            "operator_id": operator_id,
            "system_prompt": manifest.system_prompt,
            "temperature": manifest.temperature,
            "max_turns": manifest.max_turns,
            "metrics": manifest.metrics,
            "required_capabilities": manifest.required_capabilities,
            # Only explicit manifest values: the runtime fills unset ones from
            # the config of the process that executes the tick.
            "limits": manifest.limits.to_dict(),
            # Cron expressions are evaluated in this zone, not in UTC.
            "timezone": self.schedule_timezone(operator_id),
        }

        existing = None
        try:
            existing = scheduler.get_task(task_id)
        except Exception:
            existing = None

        if existing is not None and existing.status == "active":
            schedule_changed = (
                existing.schedule_type != manifest.schedule_type
                or existing.schedule_value != manifest.schedule_value
                or (existing.metadata or {}).get("timezone") != metadata["timezone"]
            )
            existing.prompt = _TICK_PROMPT
            existing.schedule_type = manifest.schedule_type
            existing.schedule_value = manifest.schedule_value
            existing.agent = "operative"
            existing.tools = tools_str
            existing.metadata = metadata
            scheduler.save_task(existing, reschedule=schedule_changed)
            logger.info("Operator %s already active; task refreshed", operator_id)
            return task_id

        scheduler.create_task(
            prompt=_TICK_PROMPT,
            schedule_type=manifest.schedule_type,
            schedule_value=manifest.schedule_value,
            agent="operative",
            tools=tools_str,
            metadata=metadata,
            task_id=task_id,
        )
        logger.info("Activated operator %s (task_id=%s)", operator_id, task_id)
        return task_id

    def activate_configured(self, operator_ids: Any) -> List[str]:
        """Activate each operator in *operator_ids* (list or comma string).

        Unknown or invalid operators are logged and skipped so one bad entry
        does not stop the others. Returns the activated operator IDs.
        """
        if isinstance(operator_ids, str):
            ids = [part.strip() for part in operator_ids.split(",")]
        else:
            ids = [str(part).strip() for part in operator_ids or []]
        activated: List[str] = []
        for op_id in dict.fromkeys(i for i in ids if i):
            try:
                self.activate(op_id)
                activated.append(op_id)
            except Exception as exc:
                logger.warning("Could not activate operator %s: %s", op_id, exc)
        return activated

    def discover_default(self) -> List[OperatorManifest]:
        """Register manifests from the user and built-in operator directories.

        The user's manifests (``[operators] manifests_dir`` and
        ``~/.openjarvis/operators``) take precedence over built-in ones with
        the same ID.
        """
        from openjarvis.core.config import DEFAULT_CONFIG_DIR

        dirs: List[Path] = []
        config = getattr(self._system, "config", None)
        configured = getattr(getattr(config, "operators", None), "manifests_dir", "")
        if isinstance(configured, str) and configured:
            dirs.append(Path(configured).expanduser())
        dirs.append(DEFAULT_CONFIG_DIR / "operators")
        dirs.append(BUILTIN_OPERATORS_DIR)
        found: List[OperatorManifest] = []
        for directory in dict.fromkeys(dirs):
            for manifest in self._load_dir(directory):
                if manifest.id in self._manifests:
                    continue
                self.register(manifest)
                found.append(manifest)
        return found

    @staticmethod
    def _load_dir(directory: Path) -> List[OperatorManifest]:
        if not directory.is_dir():
            return []
        manifests: List[OperatorManifest] = []
        for toml_path in sorted(directory.glob("*.toml")):
            try:
                manifests.append(load_operator(toml_path))
            except Exception:
                logger.warning("Failed to load operator from %s", toml_path)
        return manifests

    def deactivate(self, operator_id: str) -> None:
        """Deactivate an operator by cancelling its scheduler task."""
        scheduler = self._system.scheduler
        if scheduler is None:
            raise RuntimeError("TaskScheduler not available.")
        task_id = f"operator:{operator_id}"
        try:
            scheduler.cancel_task(task_id)
            logger.info("Deactivated operator %s", operator_id)
        except KeyError:
            logger.warning("No active task for operator %s", operator_id)

    def pause(self, operator_id: str) -> None:
        """Pause an active operator."""
        scheduler = self._system.scheduler
        if scheduler is None:
            raise RuntimeError("TaskScheduler not available.")
        scheduler.pause_task(f"operator:{operator_id}")
        logger.info("Paused operator %s", operator_id)

    def resume(self, operator_id: str) -> None:
        """Resume a paused operator."""
        scheduler = self._system.scheduler
        if scheduler is None:
            raise RuntimeError("TaskScheduler not available.")
        scheduler.resume_task(f"operator:{operator_id}")
        logger.info("Resumed operator %s", operator_id)

    def status(self) -> List[Dict[str, Any]]:
        """Return status of all registered operators.

        Merges manifest info with scheduler task state.
        """
        results: List[Dict[str, Any]] = []
        scheduler = self._system.scheduler
        for op_id, manifest in self._manifests.items():
            info: Dict[str, Any] = {
                "id": op_id,
                "name": manifest.name,
                "description": manifest.description,
                "schedule_type": manifest.schedule_type,
                "schedule_value": manifest.schedule_value,
                "tools": manifest.tools,
                "metrics": manifest.metrics,
                "required_capabilities": manifest.required_capabilities,
                "limits": manifest.limits.resolved(self._default_limits).to_dict(),
                "status": "registered",
                "next_run": None,
                "last_run": None,
            }
            if scheduler is not None:
                task_id = f"operator:{op_id}"
                try:
                    tasks = scheduler.list_tasks()
                    for t in tasks:
                        if t.id == task_id:
                            info["status"] = t.status
                            info["next_run"] = t.next_run
                            info["last_run"] = t.last_run
                            break
                except Exception:
                    pass
            results.append(info)
        return results

    def run_once(self, operator_id: str) -> str:
        """Execute a single tick of an operator immediately.

        Useful for development and testing. Returns the agent's response, or
        a short explanation when the tick was rate limited or stopped by its
        inference budget. Raises ``OperatorCapabilityError`` when the
        manifest's tools need capabilities outside ``required_capabilities``
        and ``RuntimeError`` when the tick itself failed.
        """
        outcome = self.run_tick(operator_id)
        if outcome.status == "rate_limited":
            return outcome.error
        if outcome.status == "error":
            raise RuntimeError(outcome.error)
        return outcome.content

    def run_tick(
        self, operator_id: str, *, trigger: str = "manual"
    ) -> OperatorTickOutcome:
        """Execute one tick and return its full outcome."""
        manifest = self._manifests.get(operator_id)
        if manifest is None:
            raise KeyError(f"Operator not registered: {operator_id}")
        self.validate_capabilities(operator_id)
        spec = OperatorRunSpec.from_manifest(
            manifest, default_limits=self._default_limits, trigger=trigger
        )
        return execute_operator_tick(self._system, spec, store=self.metrics_store)

    # -- Metrics -------------------------------------------------------------

    def collect_metrics(
        self,
        operator_id: str,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Collect per-operator metrics from the operator run history.

        Built-in statistics (``runs``, ``successes``, ``failures``,
        ``rate_limited``, durations, ``inference_calls``, tokens,
        ``energy_joules``, ``cost_usd``, ``last_run_at`` and so on) are always
        returned. Custom counters reported through the ``record_metric`` tool
        are returned under ``"custom"``, limited to the names declared in the
        manifest's ``metrics`` list (a declared name with no reports is 0).
        Legacy summary names such as ``total_calls`` or ``total_cost`` are
        mapped to their per-operator equivalent when declared.

        Parameters
        ----------
        operator_id:
            ID of the registered operator.
        since:
            Optional Unix timestamp; restrict stats to runs after this time.
        until:
            Optional Unix timestamp; restrict stats to runs before this time.

        Raises
        ------
        KeyError
            If *operator_id* is not registered.
        """
        manifest = self._manifests.get(operator_id)
        if manifest is None:
            raise KeyError(f"Operator not registered: {operator_id}")

        store = self.metrics_store
        stats = store.run_stats(operator_id, since=since, until=until)
        custom_names = custom_metric_names(manifest.metrics)
        totals = (
            store.custom_metric_totals(operator_id, since=since, until=until)
            if custom_names
            else {}
        )

        collected: Dict[str, Any] = {
            "operator_id": operator_id,
            "since": since,
            "until": until,
        }
        collected.update(stats)
        for name in manifest.metrics:
            if name in LEGACY_METRIC_ALIASES:
                collected[name] = stats[LEGACY_METRIC_ALIASES[name]]
            elif name in LEGACY_UNSUPPORTED_METRICS:
                logger.debug(
                    "Operator %s declares system-wide metric '%s', which has "
                    "no per-operator value; skipping.",
                    operator_id,
                    name,
                )
        collected["custom"] = {name: totals.get(name, 0.0) for name in custom_names}
        return collected

    def get_manifest(self, operator_id: str) -> Optional[OperatorManifest]:
        """Return the manifest for an operator, or None."""
        return self._manifests.get(operator_id)

    @property
    def manifests(self) -> Dict[str, OperatorManifest]:
        """All registered manifests."""
        return dict(self._manifests)


__all__ = ["OperatorManager"]
