"""Operator type definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(slots=True)
class OperatorLimits:
    """Per-operator rate limits declared in ``[operator.limits]``.

    ``None`` means "use the manager/config default"; ``0`` means unlimited.
    Hourly limits use a sliding one-hour window backed by the operator run
    history, so they also hold across process restarts when telemetry is
    persisted to disk.
    """

    max_runs_per_hour: Optional[int] = None
    max_inference_calls_per_hour: Optional[int] = None
    max_inference_calls_per_run: Optional[int] = None

    def resolved(self, defaults: "OperatorLimits") -> "OperatorLimits":
        """Return a copy with unset values filled from *defaults* (0 if unset)."""

        def pick(own: Optional[int], fallback: Optional[int]) -> int:
            if own is not None:
                return max(0, int(own))
            if fallback is not None:
                return max(0, int(fallback))
            return 0

        return OperatorLimits(
            max_runs_per_hour=pick(self.max_runs_per_hour, defaults.max_runs_per_hour),
            max_inference_calls_per_hour=pick(
                self.max_inference_calls_per_hour,
                defaults.max_inference_calls_per_hour,
            ),
            max_inference_calls_per_run=pick(
                self.max_inference_calls_per_run,
                defaults.max_inference_calls_per_run,
            ),
        )

    def to_dict(self) -> Dict[str, Optional[int]]:
        return {
            "max_runs_per_hour": self.max_runs_per_hour,
            "max_inference_calls_per_hour": self.max_inference_calls_per_hour,
            "max_inference_calls_per_run": self.max_inference_calls_per_run,
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "OperatorLimits":
        data = data or {}

        def as_int(key: str) -> Optional[int]:
            value = data.get(key)
            if value is None:
                return None
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"[operator.limits] {key} must be an integer")
            if value < 0:
                raise ValueError(f"[operator.limits] {key} must be >= 0")
            return int(value)

        return cls(
            max_runs_per_hour=as_int("max_runs_per_hour"),
            max_inference_calls_per_hour=as_int("max_inference_calls_per_hour"),
            max_inference_calls_per_run=as_int("max_inference_calls_per_run"),
        )


@dataclass(slots=True)
class OperatorManifest:
    """Manifest describing a persistent autonomous operator."""

    id: str
    name: str
    version: str = "0.1.0"
    description: str = ""
    author: str = ""
    # Agent config
    tools: List[str] = field(default_factory=list)
    system_prompt: str = ""
    system_prompt_path: str = ""
    max_turns: int = 20
    temperature: float = 0.3
    # Schedule
    schedule_type: str = "interval"
    schedule_value: str = "300"
    # IANA zone for cron schedules; empty = the [operators] timezone default.
    schedule_timezone: str = ""
    # Monitoring
    metrics: List[str] = field(default_factory=list)
    # Security: when non-empty, an allow-list of capability patterns
    # (fnmatch syntax, e.g. ``file:*``) the operator's tool calls may use.
    required_capabilities: List[str] = field(default_factory=list)
    # Rate limits
    limits: OperatorLimits = field(default_factory=OperatorLimits)
    # Extra
    settings: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)


__all__ = ["OperatorLimits", "OperatorManifest"]
