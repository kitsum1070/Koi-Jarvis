"""Whether a managed agent's schedule can run."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from typing import Any

logger = logging.getLogger(__name__)


class ScheduleError(ValueError):
    """A schedule that cannot run; the message is for the user."""


def schedule_of(config: Mapping[str, Any]) -> tuple[Any, Any, Any]:
    return (
        config.get("schedule_type") or "manual",
        config.get("schedule_value"),
        config.get("timezone") or None,
    )


def check_schedule(config: Mapping[str, Any]) -> None:
    """Refuse a schedule the scheduler could not run."""
    kind, value, timezone = schedule_of(config)
    if kind == "manual":
        return
    if kind == "interval":
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            seconds = 0.0
        if not math.isfinite(seconds) or seconds <= 0:
            raise ScheduleError("Choose how often the agent should run.")
        return
    if kind != "cron":
        raise ScheduleError(f"Unknown schedule: {kind}.")
    from openjarvis.agents.scheduler import _next_cron_fire

    try:
        _next_cron_fire(str(value or ""), timezone_name=timezone)
    except (ValueError, KeyError, OSError) as exc:
        raise ScheduleError("That schedule is not a valid cron expression.") from exc


def schedule_problem(config: Mapping[str, Any]) -> str:
    """Why a saved schedule will not run, or an empty string."""
    try:
        check_schedule(config)
    except ScheduleError as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001 - one odd agent must not hide the rest
        logger.debug("Could not check a schedule", exc_info=True)
        return f"The schedule could not be read: {exc}"
    return ""


__all__ = ["ScheduleError", "check_schedule", "schedule_of", "schedule_problem"]
