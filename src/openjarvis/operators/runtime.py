"""Operator tick runtime: metrics, capability allow-lists and rate limits.

Every operator tick (scheduled or ``run_once``) goes through
:func:`execute_operator_tick`.  It

* checks the operator's sliding-window rate limits and skips the tick with a
  ``rate_limited`` outcome when they are exhausted,
* records a per-run row in the telemetry database,
* exposes an :class:`OperatorRunContext` through a context variable so the
  query orchestrator can scope the capability policy and wrap the inference
  engine, and so the ``record_metric`` tool knows which operator is running.
"""

from __future__ import annotations

import contextvars
import fnmatch
import logging
import math
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from openjarvis.operators.types import OperatorLimits, OperatorManifest

logger = logging.getLogger(__name__)

TICK_PROMPT = "[OPERATOR TICK] Execute your operational protocol."

WINDOW_SECONDS = 3600.0

# Conservative defaults that never trip for the shipped operators (the most
# frequent one runs every five minutes with at most ten turns per tick) but
# stop a misconfigured or looping operator from hammering inference.
DEFAULT_LIMITS = OperatorLimits(
    max_runs_per_hour=60,
    max_inference_calls_per_hour=600,
    max_inference_calls_per_run=0,
)

# Built-in per-operator statistics returned by ``collect_metrics``.
BUILTIN_METRICS: Tuple[str, ...] = (
    "runs",
    "successes",
    "failures",
    "rate_limited",
    "inference_limited",
    "success_rate",
    "total_duration_seconds",
    "avg_duration_seconds",
    "inference_calls",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "energy_joules",
    "cost_usd",
    "inference_latency_seconds",
    "last_run_at",
    "last_status",
    "last_error",
)

# Older manifests could name whole-system telemetry summary keys.  The ones
# with a per-operator equivalent are mapped onto it.
LEGACY_METRIC_ALIASES: Dict[str, str] = {
    "total_calls": "inference_calls",
    "total_cost": "cost_usd",
    "total_energy_joules": "energy_joules",
    "total_latency": "inference_latency_seconds",
}

# Remaining legacy summary keys have no per-operator meaning and are ignored.
LEGACY_UNSUPPORTED_METRICS = frozenset(
    {
        "avg_throughput_tok_per_sec",
        "avg_gpu_utilization_pct",
        "avg_energy_per_output_token_joules",
        "avg_throughput_per_watt",
        "total_prefill_energy_joules",
        "total_decode_energy_joules",
        "avg_mean_itl_ms",
        "avg_median_itl_ms",
        "avg_p95_itl_ms",
    }
)

_MAX_METRIC_NAME = 64


def custom_metric_names(metrics: Iterable[str]) -> List[str]:
    """Return the declared metric names that are custom counters."""
    names: List[str] = []
    for name in metrics:
        if (
            name in BUILTIN_METRICS
            or name in LEGACY_METRIC_ALIASES
            or name in LEGACY_UNSUPPORTED_METRICS
        ):
            continue
        if name not in names:
            names.append(name)
    return names


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class OperatorRateLimitExceeded(RuntimeError):
    """Raised when an operator exceeds one of its rate limits."""

    def __init__(self, operator_id: str, kind: str, limit: int, message: str):
        super().__init__(message)
        self.operator_id = operator_id
        self.kind = kind
        self.limit = limit


class OperatorInferenceLimitExceeded(OperatorRateLimitExceeded):
    """Raised by the engine proxy when a run exhausts its inference budget."""


class OperatorCapabilityError(PermissionError):
    """Raised when an operator's tools need capabilities it does not declare."""

    def __init__(self, operator_id: str, violations: Sequence[Tuple[str, str]]):
        self.operator_id = operator_id
        self.violations = list(violations)
        details = "; ".join(f"{tool} needs {cap}" for tool, cap in self.violations)
        super().__init__(
            f"Operator '{operator_id}' cannot be activated: its tools need "
            f"capabilities outside required_capabilities ({details}). Add the "
            "missing capabilities to required_capabilities or remove the tools."
        )


# ---------------------------------------------------------------------------
# Capability allow-list
# ---------------------------------------------------------------------------


def _cap_value(cap: Any) -> str:
    return str(cap.value if hasattr(cap, "value") else cap)


def capability_allowed(capability: Any, patterns: Iterable[str]) -> bool:
    """Return whether *capability* matches any fnmatch pattern in *patterns*."""
    value = _cap_value(capability)
    return any(fnmatch.fnmatchcase(value, pattern) for pattern in patterns)


def tool_capability_requirements(name: str) -> Optional[List[str]]:
    """Return the capabilities a tool needs, or ``None`` if it is unknown.

    The canonical inventory in :mod:`openjarvis.security.capabilities` is the
    source of truth for in-tree tools.  Registered tools outside the
    inventory are inspected through their ``ToolSpec`` when they can be
    built without arguments.  Runtime enforcement in ``ToolExecutor`` still
    applies to every call, so this static check is an early, friendly error
    rather than the only gate.
    """
    from openjarvis.security.capabilities import DEFAULT_TOOL_CAPABILITIES

    if name in DEFAULT_TOOL_CAPABILITIES:
        return [_cap_value(c) for c in DEFAULT_TOOL_CAPABILITIES[name]]

    try:
        from openjarvis.core.registry import ToolRegistry

        if not ToolRegistry.contains(name):
            return None
        tool = ToolRegistry.create(name)
    except Exception:
        return None

    from openjarvis.security.capabilities import canonical_tool_capabilities

    caps = [_cap_value(c) for c in getattr(tool.spec, "required_capabilities", [])]
    for cap in canonical_tool_capabilities(tool):
        value = _cap_value(cap)
        if value not in caps:
            caps.append(value)
    return caps


def find_capability_violations(
    tools: Iterable[str], allowed: Sequence[str]
) -> List[Tuple[str, str]]:
    """List ``(tool, capability)`` pairs not covered by the *allowed* patterns."""
    if not allowed:
        return []
    violations: List[Tuple[str, str]] = []
    for name in tools:
        caps = tool_capability_requirements(name)
        if caps is None:
            logger.warning(
                "Operator tool %r is not a known tool; its capabilities are "
                "checked when it is called.",
                name,
            )
            continue
        for cap in caps:
            if not capability_allowed(cap, allowed):
                violations.append((name, cap))
    return violations


class OperatorCapabilityPolicy:
    """Capability policy scoped to one operator run.

    * A non-empty *allowed* list is an allow-list of capability patterns;
      anything outside it is denied.
    * The wrapped system policy (if any) is still consulted for the agent
      identity, so explicit global denials keep winning.
    * Global policy entries for ``operator:<id>`` apply as well, which lets an
      administrator restrict a single operator further.
    """

    def __init__(
        self,
        operator_id: str,
        allowed: Sequence[str],
        inner: Any = None,
    ) -> None:
        self.operator_id = operator_id
        self.allowed = list(allowed)
        self._inner = inner
        self._scoped_id = f"operator:{operator_id}"

    def check(self, agent_id: str, capability: Any, resource: str = "") -> bool:
        cap = _cap_value(capability)
        if self.allowed and not capability_allowed(cap, self.allowed):
            logger.warning(
                "Operator %s denied capability %s for %s: not in "
                "required_capabilities %s",
                self.operator_id,
                cap,
                resource or "<operation>",
                self.allowed,
            )
            return False
        inner = self._inner
        if inner is None:
            return True
        if not inner.check(agent_id, cap, resource):
            return False
        try:
            scoped = self._scoped_id in inner.list_agents()
        except Exception:
            scoped = False
        if scoped and not inner.check(self._scoped_id, cap, resource):
            return False
        return True

    def __getattr__(self, name: str) -> Any:
        # Delegate everything else (list_grants, save, ...) to the wrapped
        # policy so callers that introspect the policy keep working.
        inner = self.__dict__.get("_inner")
        if inner is None:
            raise AttributeError(name)
        return getattr(inner, name)


# ---------------------------------------------------------------------------
# Run context
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class OperatorRunSpec:
    """Everything needed to execute one operator tick."""

    operator_id: str
    prompt: str = TICK_PROMPT
    agent: str = "operative"
    tools: List[str] = field(default_factory=list)
    system_prompt: str = ""
    temperature: Optional[float] = None
    max_turns: Optional[int] = None
    metrics: List[str] = field(default_factory=list)
    required_capabilities: List[str] = field(default_factory=list)
    limits: OperatorLimits = field(default_factory=OperatorLimits)
    trigger: str = "manual"

    @classmethod
    def from_manifest(
        cls,
        manifest: OperatorManifest,
        *,
        default_limits: Optional[OperatorLimits] = None,
        trigger: str = "manual",
    ) -> OperatorRunSpec:
        return cls(
            operator_id=manifest.id,
            tools=list(manifest.tools),
            system_prompt=manifest.system_prompt,
            temperature=manifest.temperature,
            max_turns=manifest.max_turns,
            metrics=list(manifest.metrics),
            required_capabilities=list(manifest.required_capabilities),
            limits=manifest.limits.resolved(default_limits or DEFAULT_LIMITS),
            trigger=trigger,
        )

    @classmethod
    def from_task_metadata(
        cls,
        metadata: Dict[str, Any],
        *,
        prompt: str,
        agent: str,
        tools: Sequence[str],
        default_limits: Optional[OperatorLimits] = None,
    ) -> OperatorRunSpec:
        try:
            limits = OperatorLimits.from_dict(metadata.get("limits"))
        except ValueError:
            logger.warning("Ignoring invalid limits in scheduler task metadata")
            limits = OperatorLimits()
        temperature = metadata.get("temperature")
        max_turns = metadata.get("max_turns")
        return cls(
            operator_id=str(metadata["operator_id"]),
            prompt=prompt,
            agent=agent or "operative",
            tools=list(tools),
            system_prompt=str(metadata.get("system_prompt", "") or ""),
            temperature=(
                float(temperature)
                if isinstance(temperature, (int, float))
                and not isinstance(temperature, bool)
                else None
            ),
            max_turns=(
                int(max_turns)
                if isinstance(max_turns, int) and not isinstance(max_turns, bool)
                else None
            ),
            metrics=[str(m) for m in metadata.get("metrics", []) or []],
            required_capabilities=[
                str(c) for c in metadata.get("required_capabilities", []) or []
            ],
            limits=limits.resolved(default_limits or DEFAULT_LIMITS),
            trigger="schedule",
        )


class OperatorRunContext:
    """Mutable state for one in-flight operator tick."""

    def __init__(
        self,
        spec: OperatorRunSpec,
        *,
        run_id: str,
        store: Any,
        prior_hour_inference_calls: int = 0,
    ) -> None:
        self.spec = spec
        self.run_id = run_id
        self.store = store
        self.prior_hour_inference_calls = prior_hour_inference_calls
        self.inference_calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.cost_usd = 0.0
        self.limit_hit: Optional[OperatorInferenceLimitExceeded] = None
        self._lock = threading.Lock()

    @property
    def operator_id(self) -> str:
        return self.spec.operator_id

    # -- inference budget ----------------------------------------------------

    def consume_inference(self) -> None:
        """Account for one inference call or raise if the budget is spent."""
        limits = self.spec.limits
        with self._lock:
            per_run = limits.max_inference_calls_per_run or 0
            if per_run and self.inference_calls >= per_run:
                exc = OperatorInferenceLimitExceeded(
                    self.operator_id,
                    "max_inference_calls_per_run",
                    per_run,
                    f"Operator '{self.operator_id}' reached its limit of "
                    f"{per_run} inference calls per run; the run was stopped.",
                )
                self.limit_hit = exc
                raise exc
            hourly = limits.max_inference_calls_per_hour or 0
            if hourly and (
                self.prior_hour_inference_calls + self.inference_calls >= hourly
            ):
                exc = OperatorInferenceLimitExceeded(
                    self.operator_id,
                    "max_inference_calls_per_hour",
                    hourly,
                    f"Operator '{self.operator_id}' reached its limit of "
                    f"{hourly} inference calls per hour; the run was stopped.",
                )
                self.limit_hit = exc
                raise exc
            self.inference_calls += 1

    def observe_result(self, result: Any) -> None:
        if not isinstance(result, dict):
            return
        usage = result.get("usage") or {}
        with self._lock:
            if isinstance(usage, dict):
                self.prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
                self.completion_tokens += int(usage.get("completion_tokens", 0) or 0)
            cost = result.get("cost_usd", 0.0)
            if isinstance(cost, (int, float)) and not isinstance(cost, bool):
                self.cost_usd += float(cost)

    def wrap_engine(self, engine: Any) -> Any:
        if isinstance(engine, OperatorLimitedEngine):
            return engine
        return OperatorLimitedEngine(engine, self)

    def capability_policy(self, inner: Any) -> Any:
        """Return the effective policy for this run (``None`` keeps defaults)."""
        if not self.spec.required_capabilities and inner is None:
            return None
        return OperatorCapabilityPolicy(
            self.operator_id, self.spec.required_capabilities, inner
        )

    # -- custom metrics ------------------------------------------------------

    def record_metric(self, name: Any, value: Any = 1) -> float:
        """Add *value* to the custom counter *name*; return the value stored."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Metric name must be a non-empty string.")
        name = name.strip()
        if len(name) > _MAX_METRIC_NAME:
            raise ValueError(
                f"Metric name is too long (max {_MAX_METRIC_NAME} characters)."
            )
        declared = custom_metric_names(self.spec.metrics)
        if name in BUILTIN_METRICS or name in LEGACY_METRIC_ALIASES:
            raise ValueError(
                f"'{name}' is a built-in metric and is recorded automatically."
            )
        if name not in declared:
            if declared:
                raise ValueError(
                    f"'{name}' is not a declared metric for operator "
                    f"'{self.operator_id}'. Declared metrics: {', '.join(declared)}."
                )
            raise ValueError(
                f"Operator '{self.operator_id}' declares no custom metrics."
            )
        if isinstance(value, bool):
            raise ValueError("Metric value must be a number.")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError("Metric value must be a number.") from None
        if not math.isfinite(number):
            raise ValueError("Metric value must be a finite number.")
        self.store.record_custom_metric(
            self.operator_id, name, number, run_id=self.run_id
        )
        return number


_CURRENT_RUN: contextvars.ContextVar[Optional[OperatorRunContext]] = (
    contextvars.ContextVar("openjarvis_operator_run", default=None)
)


def current_operator_run() -> Optional[OperatorRunContext]:
    """Return the operator run active in this context, if any."""
    return _CURRENT_RUN.get()


class OperatorLimitedEngine:
    """Engine proxy that enforces an operator run's inference budget.

    Every attribute other than the generation entry points is delegated to
    the wrapped engine, so instrumentation flags such as
    ``_publishes_events`` keep their meaning.
    """

    def __init__(self, inner: Any, run: OperatorRunContext) -> None:
        self._inner = inner
        self._run = run

    def generate(self, messages: Any, **kwargs: Any) -> Dict[str, Any]:
        self._run.consume_inference()
        result = self._inner.generate(messages, **kwargs)
        self._run.observe_result(result)
        return result

    async def stream(self, messages: Any, **kwargs: Any) -> Any:
        self._run.consume_inference()
        async for token in self._inner.stream(messages, **kwargs):
            yield token

    async def stream_full(self, messages: Any, **kwargs: Any) -> Any:
        self._run.consume_inference()
        async for chunk in self._inner.stream_full(messages, **kwargs):
            yield chunk

    def __getattr__(self, name: str) -> Any:
        return getattr(self.__dict__["_inner"], name)


# ---------------------------------------------------------------------------
# Store resolution
# ---------------------------------------------------------------------------

_STORE_ATTR = "_operator_metrics_store"


def default_limits_from_config(config: Any) -> OperatorLimits:
    """Read ``[operators]`` default limits, falling back to built-in defaults."""
    ops = getattr(config, "operators", None)

    def read(key: str, fallback: Optional[int]) -> Optional[int]:
        value = getattr(ops, key, None) if ops is not None else None
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        return fallback

    return OperatorLimits(
        max_runs_per_hour=read("max_runs_per_hour", DEFAULT_LIMITS.max_runs_per_hour),
        max_inference_calls_per_hour=read(
            "max_inference_calls_per_hour",
            DEFAULT_LIMITS.max_inference_calls_per_hour,
        ),
        max_inference_calls_per_run=read(
            "max_inference_calls_per_run",
            DEFAULT_LIMITS.max_inference_calls_per_run,
        ),
    )


def _resolve_db_path(system: Any) -> str:
    config = getattr(system, "config", None)
    telemetry = getattr(config, "telemetry", None)
    enabled = getattr(telemetry, "enabled", False)
    db_path = getattr(telemetry, "db_path", None)
    if enabled is True and isinstance(db_path, (str, Path)) and str(db_path):
        return str(Path(db_path).expanduser())
    # Telemetry disabled (or a stub system): keep run accounting in memory so
    # rate limits still hold for the lifetime of the process.
    return ":memory:"


def get_operator_metrics_store(system: Any) -> Any:
    """Return the operator metrics store attached to *system*, creating it."""
    from openjarvis.telemetry.operator_metrics import OperatorMetricsStore

    cache = vars(system) if hasattr(system, "__dict__") else {}
    store = cache.get(_STORE_ATTR)
    if store is None:
        store = OperatorMetricsStore(_resolve_db_path(system))
        if hasattr(system, "__dict__"):
            vars(system)[_STORE_ATTR] = store
    return store


def attach_operator_metrics_store(system: Any, store: Any) -> None:
    """Attach an explicit store to *system* (used by tests and the manager)."""
    if hasattr(system, "__dict__"):
        vars(system)[_STORE_ATTR] = store


# ---------------------------------------------------------------------------
# Tick execution
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class OperatorTickOutcome:
    """Result of one operator tick."""

    operator_id: str
    run_id: str
    status: str  # success | error | rate_limited | inference_limited | denied
    content: str = ""
    error: str = ""
    duration_seconds: float = 0.0
    result: Any = None

    @property
    def success(self) -> bool:
        return self.status == "success"


_OPERATOR_LOCKS: Dict[str, threading.Lock] = {}
_OPERATOR_LOCKS_GUARD = threading.Lock()


def _operator_lock(operator_id: str) -> threading.Lock:
    with _OPERATOR_LOCKS_GUARD:
        lock = _OPERATOR_LOCKS.get(operator_id)
        if lock is None:
            lock = threading.Lock()
            _OPERATOR_LOCKS[operator_id] = lock
        return lock


def _publish(bus: Any, event_name: str, data: Dict[str, Any]) -> None:
    if bus is None or not hasattr(bus, "publish"):
        return
    try:
        from openjarvis.core.events import EventType

        bus.publish(getattr(EventType, event_name), data)
    except Exception:
        logger.debug("Failed to publish %s", event_name, exc_info=True)


def _rate_limit_reason(
    spec: OperatorRunSpec, store: Any, now: float
) -> Tuple[Optional[str], str, int, int]:
    """Return ``(reason, kind, limit, prior_inference_calls)``."""
    limits = spec.limits
    window_start = now - WINDOW_SECONDS
    max_runs = limits.max_runs_per_hour or 0
    if max_runs and store.count_runs_since(spec.operator_id, window_start) >= max_runs:
        return (
            f"Operator '{spec.operator_id}' skipped: limit of {max_runs} runs "
            "per hour reached.",
            "max_runs_per_hour",
            max_runs,
            0,
        )
    prior = store.inference_calls_since(spec.operator_id, window_start)
    hourly = limits.max_inference_calls_per_hour or 0
    if hourly and prior >= hourly:
        return (
            f"Operator '{spec.operator_id}' skipped: limit of {hourly} inference "
            "calls per hour reached.",
            "max_inference_calls_per_hour",
            hourly,
            prior,
        )
    return None, "", 0, prior


def execute_operator_tick(
    system: Any,
    spec: OperatorRunSpec,
    *,
    store: Any = None,
) -> OperatorTickOutcome:
    """Run one operator tick with metrics, capability scoping and limits.

    Never raises for rate limits, capability refusals or agent errors: the
    outcome carries the status so the scheduler can log it without an
    exception storm.
    """
    store = store if store is not None else get_operator_metrics_store(system)
    bus = getattr(system, "bus", None)
    op_id = spec.operator_id

    violations = find_capability_violations(spec.tools, spec.required_capabilities)
    if violations:
        message = str(OperatorCapabilityError(op_id, violations))
        logger.error(message)
        run_id = store.record_skipped_run(
            op_id, status="denied", error=message, trigger=spec.trigger
        )
        return OperatorTickOutcome(op_id, run_id, "denied", error=message)

    with _operator_lock(op_id):
        reason, kind, limit, prior = _rate_limit_reason(spec, store, time.time())
        if reason is not None:
            run_id = store.record_skipped_run(
                op_id, status="rate_limited", error=reason, trigger=spec.trigger
            )
        else:
            run_id = store.start_run(op_id, trigger=spec.trigger)

    if reason is not None:
        logger.warning(reason)
        _publish(
            bus,
            "OPERATOR_RATE_LIMITED",
            {
                "operator_id": op_id,
                "run_id": run_id,
                "limit": kind,
                "value": limit,
                "reason": reason,
            },
        )
        return OperatorTickOutcome(op_id, run_id, "rate_limited", error=reason)

    ctx = OperatorRunContext(
        spec, run_id=run_id, store=store, prior_hour_inference_calls=prior
    )
    _publish(
        bus,
        "OPERATOR_TICK_START",
        {"operator_id": op_id, "run_id": run_id, "trigger": spec.trigger},
    )

    started = time.time()
    status = "success"
    error = ""
    result: Any = None
    token = _CURRENT_RUN.set(ctx)
    try:
        ask_kwargs: Dict[str, Any] = {
            "agent": spec.agent,
            "tools": list(spec.tools) or None,
            "system_prompt": spec.system_prompt,
            "operator_id": op_id,
        }
        if spec.temperature is not None:
            ask_kwargs["temperature"] = spec.temperature
        result = system.ask(spec.prompt, **ask_kwargs)
    except OperatorRateLimitExceeded as exc:
        status = "inference_limited"
        error = str(exc)
    except Exception as exc:
        status = "error"
        error = str(exc) or type(exc).__name__
        logger.error("Operator %s tick failed: %s", op_id, error)
    finally:
        _CURRENT_RUN.reset(token)

    if status == "success" and ctx.limit_hit is not None:
        # The agent swallowed the limit exception; still report it.
        status = "inference_limited"
        error = str(ctx.limit_hit)
    if status == "success" and isinstance(result, dict) and result.get("error"):
        status = "error"
        error = str(result.get("content", "")) or "Agent reported an error"
    if status == "inference_limited":
        logger.warning(error)
        limit_exc = ctx.limit_hit
        _publish(
            bus,
            "OPERATOR_RATE_LIMITED",
            {
                "operator_id": op_id,
                "run_id": run_id,
                "limit": getattr(limit_exc, "kind", "inference"),
                "value": getattr(limit_exc, "limit", 0),
                "reason": error,
            },
        )

    content = ""
    telemetry: Dict[str, Any] = {}
    if isinstance(result, dict):
        content = str(result.get("content", "") or "")
        telemetry = result.get("_telemetry") or {}
    elif result is not None:
        content = str(result)

    meta = result.get("metadata", {}) if isinstance(result, dict) else {}
    meta = meta if isinstance(meta, dict) else {}
    prompt_tokens = ctx.prompt_tokens or int(meta.get("prompt_tokens", 0) or 0)
    completion_tokens = ctx.completion_tokens or int(
        meta.get("completion_tokens", 0) or 0
    )
    inference_calls = max(
        ctx.inference_calls, int(telemetry.get("inference_calls", 0) or 0)
    )
    ended = time.time()
    try:
        store.finish_run(
            run_id,
            status=status,
            success=status == "success",
            ended_at=ended,
            inference_calls=inference_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            energy_joules=float(telemetry.get("energy_joules", 0.0) or 0.0),
            cost_usd=ctx.cost_usd,
            inference_latency_seconds=float(
                telemetry.get("total_inference_latency", 0.0) or 0.0
            ),
            error=error,
        )
    except Exception:
        logger.exception("Failed to record run for operator %s", op_id)

    _publish(
        bus,
        "OPERATOR_TICK_END",
        {
            "operator_id": op_id,
            "run_id": run_id,
            "status": status,
            "duration_seconds": ended - started,
            "inference_calls": inference_calls,
            "error": error,
        },
    )
    if status == "inference_limited" and not content:
        content = error
    return OperatorTickOutcome(
        op_id,
        run_id,
        status,
        content=content,
        error=error,
        duration_seconds=ended - started,
        result=result,
    )


__all__ = [
    "BUILTIN_METRICS",
    "DEFAULT_LIMITS",
    "LEGACY_METRIC_ALIASES",
    "OperatorCapabilityError",
    "OperatorCapabilityPolicy",
    "OperatorInferenceLimitExceeded",
    "OperatorLimitedEngine",
    "OperatorRateLimitExceeded",
    "OperatorRunContext",
    "OperatorRunSpec",
    "OperatorTickOutcome",
    "TICK_PROMPT",
    "attach_operator_metrics_store",
    "capability_allowed",
    "current_operator_run",
    "custom_metric_names",
    "default_limits_from_config",
    "execute_operator_tick",
    "find_capability_violations",
    "get_operator_metrics_store",
    "tool_capability_requirements",
]
