"""Tests for operator metrics, capability allow-lists and rate limits."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from openjarvis.core.config import JarvisConfig
from openjarvis.core.events import EventBus, EventType
from openjarvis.core.registry import AgentRegistry, ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.operators.loader import load_operator
from openjarvis.operators.manager import OperatorManager
from openjarvis.operators.runtime import (
    OperatorCapabilityError,
    OperatorCapabilityPolicy,
    OperatorRunSpec,
    capability_allowed,
    current_operator_run,
    execute_operator_tick,
    find_capability_violations,
)
from openjarvis.operators.types import OperatorLimits, OperatorManifest
from openjarvis.security.capabilities import CapabilityPolicy
from openjarvis.telemetry.operator_metrics import OperatorMetricsStore
from openjarvis.tools._stubs import BaseTool, ToolSpec

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class ScriptedEngine:
    """Engine that replays scripted responses, then answers plainly."""

    engine_id = "scripted"

    def __init__(self, responses: Optional[List[Dict[str, Any]]] = None) -> None:
        self._responses = list(responses or [])
        self.calls = 0

    def generate(self, messages, **kwargs):
        self.calls += 1
        if self._responses:
            return self._responses.pop(0)
        return {
            "content": "Done.",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "cost_usd": 0.001,
        }

    def list_models(self):
        return ["test-model"]

    def health(self):
        return True


def _tool_call(name: str, arguments: Dict[str, Any], call_id: str = "c1"):
    return {
        "content": "",
        "tool_calls": [
            {"id": call_id, "name": name, "arguments": json.dumps(arguments)}
        ],
        "usage": {"prompt_tokens": 20, "completion_tokens": 3},
    }


class FetchTool(BaseTool):
    """Third-party style tool that declares network access."""

    tool_id = "fake_fetch"

    def __init__(self) -> None:
        self.calls = 0

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="fake_fetch",
            description="Fetch something.",
            parameters={"type": "object", "properties": {}},
            required_capabilities=["network:fetch"],
        )

    def execute(self, **params: Any) -> ToolResult:
        self.calls += 1
        return ToolResult(tool_name="fake_fetch", content="fetched")


class ReadTool(BaseTool):
    tool_id = "fake_read"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="fake_read",
            description="Read a file.",
            parameters={"type": "object", "properties": {}},
            required_capabilities=["file:read"],
        )

    def execute(self, **params: Any) -> ToolResult:
        return ToolResult(tool_name="fake_read", content="read")


@pytest.fixture
def registries():
    from openjarvis.agents.operative import OperativeAgent
    from openjarvis.tools.record_metric import RecordMetricTool
    from openjarvis.tools.think import ThinkTool

    # First imports register through decorators; later tests start from a
    # cleared registry, so only add what is missing.
    for registry, key, value in (
        (AgentRegistry, "operative", OperativeAgent),
        (ToolRegistry, "fake_fetch", FetchTool),
        (ToolRegistry, "fake_read", ReadTool),
        (ToolRegistry, "record_metric", RecordMetricTool),
        (ToolRegistry, "think", ThinkTool),
    ):
        if not registry.contains(key):
            registry.register_value(key, value)


def _system(engine, *, capability_policy=None):
    from openjarvis.system import JarvisSystem

    config = JarvisConfig()
    config.agent.context_from_memory = False
    system = JarvisSystem(
        config=config,
        bus=EventBus(record_history=True),
        engine=engine,
        engine_key="test",
        model="test-model",
        agent_name="operative",
    )
    system.capability_policy = capability_policy
    return system


def _manager(system, store=None, **kwargs):
    return OperatorManager(
        system, metrics_store=store or OperatorMetricsStore(":memory:"), **kwargs
    )


def _events(system, event_type):
    return [e for e in system.bus.history if e.event_type == event_type]


# ---------------------------------------------------------------------------
# Manifest parsing
# ---------------------------------------------------------------------------


class TestManifestParsing:
    def test_limits_and_capabilities_parsed(self, tmp_path):
        path = tmp_path / "op.toml"
        path.write_text(
            "[operator]\n"
            'id = "op"\n'
            'name = "Op"\n'
            'required_capabilities = ["memory:*", "network:fetch"]\n'
            "[operator.limits]\n"
            "max_runs_per_hour = 4\n"
            "max_inference_calls_per_run = 7\n",
            encoding="utf-8",
        )
        manifest = load_operator(path)
        assert manifest.required_capabilities == ["memory:*", "network:fetch"]
        assert manifest.limits.max_runs_per_hour == 4
        assert manifest.limits.max_inference_calls_per_run == 7
        assert manifest.limits.max_inference_calls_per_hour is None

    def test_negative_limit_rejected(self, tmp_path):
        path = tmp_path / "bad.toml"
        path.write_text(
            '[operator]\nid = "bad"\n[operator.limits]\nmax_runs_per_hour = -1\n',
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="max_runs_per_hour"):
            load_operator(path)

    def test_resolved_limits_use_defaults(self):
        limits = OperatorLimits(max_runs_per_hour=3)
        resolved = limits.resolved(
            OperatorLimits(
                max_runs_per_hour=60,
                max_inference_calls_per_hour=100,
                max_inference_calls_per_run=None,
            )
        )
        assert resolved.max_runs_per_hour == 3
        assert resolved.max_inference_calls_per_hour == 100
        assert resolved.max_inference_calls_per_run == 0

    def test_config_defaults_feed_manager(self):
        system = MagicMock()
        system.config = JarvisConfig()
        system.config.operators.max_runs_per_hour = 9
        mgr = OperatorManager(system, metrics_store=OperatorMetricsStore(":memory:"))
        assert mgr.default_limits.max_runs_per_hour == 9
        assert mgr.default_limits.max_inference_calls_per_hour == 600

    def test_shipped_manifests_pass_capability_validation(self):
        from pathlib import Path

        import openjarvis.tools  # noqa: F401  (registers built-in tools)

        data = Path(__file__).resolve().parents[2] / "src/openjarvis/operators/data"
        for toml_path in sorted(data.glob("*.toml")):
            manifest = load_operator(toml_path)
            assert manifest.required_capabilities, toml_path.name
            assert (
                find_capability_violations(
                    manifest.tools, manifest.required_capabilities
                )
                == []
            ), toml_path.name
            if manifest.metrics:
                assert "record_metric" in manifest.tools, toml_path.name
                assert "record_metric" in manifest.system_prompt, toml_path.name


# ---------------------------------------------------------------------------
# Capability allow-list
# ---------------------------------------------------------------------------


class TestCapabilityAllowList:
    def test_fnmatch_patterns(self):
        assert capability_allowed("file:read", ["file:*"])
        assert capability_allowed("memory:write", ["memory:read", "memory:write"])
        assert not capability_allowed("network:fetch", ["file:*", "memory:*"])

    def test_policy_denies_outside_allow_list(self):
        policy = OperatorCapabilityPolicy("op", ["memory:*"])
        assert policy.check("operative", "memory:write", "memory_store")
        assert not policy.check("operative", "network:fetch", "web_search")

    def test_global_explicit_deny_still_wins(self):
        inner = CapabilityPolicy()
        inner.deny("operative", "memory:write")
        policy = OperatorCapabilityPolicy("op", ["memory:*"], inner)
        assert policy.check("operative", "memory:read", "memory_search")
        assert not policy.check("operative", "memory:write", "memory_store")

    def test_global_operator_scoped_deny_applies(self):
        inner = CapabilityPolicy()
        inner.deny("operator:op", "memory:write")
        policy = OperatorCapabilityPolicy("op", [], inner)
        assert not policy.check("operative", "memory:write", "memory_store")
        other = OperatorCapabilityPolicy("other", [], inner)
        assert other.check("operative", "memory:write", "memory_store")

    def test_static_violations_list_tool_and_capability(self, registries):
        violations = find_capability_violations(
            ["think", "web_search", "fake_read", "record_metric"], ["memory:*"]
        )
        assert ("web_search", "network:fetch") in violations
        assert ("fake_read", "file:read") in violations
        assert all(tool not in {"think", "record_metric"} for tool, _ in violations)

    def test_activation_refused_with_clear_error(self, registries):
        system = MagicMock()
        system.config = JarvisConfig()
        mgr = _manager(system)
        mgr.register(
            OperatorManifest(
                id="narrow",
                name="Narrow",
                tools=["web_search", "think"],
                required_capabilities=["memory:read"],
            )
        )
        with pytest.raises(OperatorCapabilityError) as info:
            mgr.activate("narrow")
        assert "web_search needs network:fetch" in str(info.value)
        system.scheduler.create_task.assert_not_called()

        with pytest.raises(OperatorCapabilityError):
            mgr.run_once("narrow")

    def test_unrestricted_operator_warns_once(self, caplog):
        system = MagicMock()
        system.config = JarvisConfig()
        mgr = _manager(system)
        manifest = OperatorManifest(id="open", name="Open")
        with caplog.at_level("WARNING", logger="openjarvis.operators.manager"):
            mgr.register(manifest)
            mgr.register(manifest)
        warnings = [
            r for r in caplog.records if "no required_capabilities" in r.message
        ]
        assert len(warnings) == 1

    def test_runtime_denial_is_enforced_and_audited(self, registries):
        engine = ScriptedEngine([_tool_call("fake_fetch", {})])
        system = _system(engine)
        mgr = _manager(system)
        # The static check cannot see this tool's capabilities if it is
        # supplied by the system's global tool list rather than the manifest.
        fetch = FetchTool()
        system.tools = [fetch]
        mgr.register(
            OperatorManifest(
                id="mem_only",
                name="Mem",
                system_prompt="p",
                required_capabilities=["memory:*"],
            )
        )

        outcome = mgr.run_tick("mem_only")

        assert outcome.status == "success"
        assert fetch.calls == 0
        denied = _events(system, EventType.CAPABILITY_DENIED)
        assert denied and denied[0].data["capability"] == "network:fetch"
        assert denied[0].data["operator_id"] == "mem_only"

    def test_allowed_tool_runs(self, registries):
        engine = ScriptedEngine([_tool_call("fake_fetch", {})])
        system = _system(engine)
        mgr = _manager(system)
        mgr.register(
            OperatorManifest(
                id="net",
                name="Net",
                system_prompt="p",
                tools=["fake_fetch"],
                required_capabilities=["network:*"],
            )
        )
        outcome = mgr.run_tick("net")
        assert outcome.status == "success"
        assert not _events(system, EventType.CAPABILITY_DENIED)
        tool_ends = _events(system, EventType.TOOL_CALL_END)
        assert tool_ends and tool_ends[0].data["success"] is True

    def test_scheduled_tick_with_violating_tools_is_denied(self, registries):
        system = _system(ScriptedEngine())
        store = OperatorMetricsStore(":memory:")
        spec = OperatorRunSpec(
            operator_id="sched",
            tools=["fake_read"],
            required_capabilities=["memory:*"],
        )
        outcome = execute_operator_tick(system, spec, store=store)
        assert outcome.status == "denied"
        assert "fake_read needs file:read" in outcome.error
        assert system.engine.calls == 0


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------


class TestRateLimits:
    def test_runs_over_hourly_limit_are_skipped(self, registries):
        system = _system(ScriptedEngine())
        mgr = _manager(system)
        mgr.register(
            OperatorManifest(
                id="busy",
                name="Busy",
                system_prompt="p",
                required_capabilities=["memory:*"],
                limits=OperatorLimits(max_runs_per_hour=2),
            )
        )
        assert mgr.run_tick("busy").status == "success"
        assert mgr.run_tick("busy").status == "success"
        skipped = mgr.run_tick("busy")

        assert skipped.status == "rate_limited"
        assert "2 runs per hour" in skipped.error
        assert system.engine.calls == 2
        events = _events(system, EventType.OPERATOR_RATE_LIMITED)
        assert events and events[0].data["limit"] == "max_runs_per_hour"
        assert "runs per hour" in mgr.run_once("busy")
        metrics = mgr.collect_metrics("busy")
        assert metrics["runs"] == 2
        assert metrics["successes"] == 2
        assert metrics["rate_limited"] == 2

    def test_window_slides(self, registries):
        store = OperatorMetricsStore(":memory:")
        # A run older than an hour does not count towards the limit.
        old = store.start_run("slide", started_at=time.time() - 4000)
        store.finish_run(old, status="success", success=True)
        system = _system(ScriptedEngine())
        mgr = _manager(system, store)
        mgr.register(
            OperatorManifest(
                id="slide",
                name="Slide",
                system_prompt="p",
                required_capabilities=["memory:*"],
                limits=OperatorLimits(max_runs_per_hour=1),
            )
        )
        assert mgr.run_tick("slide").status == "success"
        assert mgr.run_tick("slide").status == "rate_limited"

    def test_per_run_inference_cap_stops_run(self, registries):
        # The model keeps calling a tool; the cap ends the run cleanly.
        engine = ScriptedEngine(
            [_tool_call("think", {"thought": str(i)}, f"c{i}") for i in range(10)]
        )
        system = _system(engine)
        mgr = _manager(system)
        mgr.register(
            OperatorManifest(
                id="loop",
                name="Loop",
                system_prompt="p",
                tools=["think"],
                required_capabilities=["memory:*"],
                limits=OperatorLimits(max_inference_calls_per_run=3),
            )
        )
        outcome = mgr.run_tick("loop")

        assert outcome.status == "inference_limited"
        assert "3 inference calls per run" in outcome.error
        assert engine.calls == 3
        assert "inference calls per run" in mgr.run_once("loop")
        metrics = mgr.collect_metrics("loop")
        assert metrics["inference_limited"] == 2
        assert metrics["inference_calls"] == 6

    def test_hourly_inference_budget(self, registries):
        store = OperatorMetricsStore(":memory:")
        prior = store.start_run("budget")
        store.finish_run(prior, status="success", success=True, inference_calls=4)
        engine = ScriptedEngine(
            [_tool_call("think", {"thought": str(i)}, f"c{i}") for i in range(10)]
        )
        system = _system(engine)
        mgr = _manager(system, store)
        mgr.register(
            OperatorManifest(
                id="budget",
                name="Budget",
                system_prompt="p",
                tools=["think"],
                required_capabilities=["memory:*"],
                limits=OperatorLimits(max_inference_calls_per_hour=5),
            )
        )
        outcome = mgr.run_tick("budget")
        assert outcome.status == "inference_limited"
        assert engine.calls == 1
        # Budget now exhausted: the next tick is skipped before it starts.
        assert mgr.run_tick("budget").status == "rate_limited"
        assert engine.calls == 1

    def test_scheduler_skips_rate_limited_operator(self, registries):
        from openjarvis.scheduler.scheduler import ScheduledTask, TaskScheduler

        from .test_operators import FakeSchedulerStore

        system = _system(ScriptedEngine())
        store = OperatorMetricsStore(":memory:")
        mgr = _manager(system, store)
        manifest = OperatorManifest(
            id="tick",
            name="Tick",
            system_prompt="p",
            required_capabilities=["memory:*"],
            limits=OperatorLimits(max_runs_per_hour=1, max_inference_calls_per_run=5),
        )
        mgr.register(manifest)
        sched_store = FakeSchedulerStore()
        scheduler = TaskScheduler(sched_store, system=system)
        system.scheduler = scheduler
        mgr.activate("tick")
        task = ScheduledTask.from_dict(sched_store.get_task("operator:tick"))
        assert task.metadata["limits"]["max_runs_per_hour"] == 1
        assert task.metadata["required_capabilities"] == ["memory:*"]

        scheduler._execute_task(task)
        scheduler._execute_task(task)

        runs = sched_store.get_runs("operator:tick")
        assert runs[0]["success"] is True
        assert runs[1]["success"] is False
        assert "runs per hour" in runs[1]["error"]
        stats = store.run_stats("tick")
        assert stats["successes"] == 1 and stats["rate_limited"] == 1
        assert sched_store.get_task("operator:tick")["next_run"] is not None

    def test_scheduler_passes_manifest_temperature_and_max_turns(self):
        from openjarvis.scheduler.scheduler import ScheduledTask, TaskScheduler

        from .test_operators import FakeSchedulerStore

        system = MagicMock()
        system.ask = MagicMock(return_value={"content": "ok"})
        scheduler = TaskScheduler(FakeSchedulerStore(), system=system)
        task = ScheduledTask(
            id="operator:t",
            prompt="tick",
            schedule_type="interval",
            schedule_value="300",
            agent="operative",
            metadata={"operator_id": "t", "temperature": 0.1, "max_turns": 4},
        )
        scheduler._execute_task(task)
        kwargs = system.ask.call_args.kwargs
        assert kwargs["temperature"] == 0.1
        assert kwargs["operator_id"] == "t"


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


class TestMetrics:
    def test_run_row_and_builtin_metrics(self, registries):
        engine = ScriptedEngine()
        system = _system(engine)
        store = OperatorMetricsStore(":memory:")
        mgr = _manager(system, store)
        mgr.register(
            OperatorManifest(
                id="m",
                name="M",
                system_prompt="p",
                required_capabilities=["memory:*"],
                metrics=["total_calls", "total_cost"],
            )
        )
        mgr.run_once("m")
        mgr.run_once("m")

        metrics = mgr.collect_metrics("m")
        assert metrics["runs"] == 2
        assert metrics["successes"] == 2
        assert metrics["failures"] == 0
        assert metrics["inference_calls"] == 2
        assert metrics["prompt_tokens"] == 20
        assert metrics["completion_tokens"] == 10
        assert metrics["total_tokens"] == 30
        assert metrics["cost_usd"] == pytest.approx(0.002)
        assert metrics["last_status"] == "success"
        assert metrics["last_run_at"] is not None
        # Legacy names map onto per-operator values.
        assert metrics["total_calls"] == 2
        assert metrics["total_cost"] == pytest.approx(0.002)
        assert metrics["custom"] == {}

        rows = store.recent_runs("m")
        assert len(rows) == 2 and rows[0]["trigger"] == "manual"
        ends = _events(system, EventType.OPERATOR_TICK_END)
        assert len(ends) == 2 and ends[0].data["status"] == "success"

    def test_metrics_are_per_operator_and_windowed(self):
        store = OperatorMetricsStore(":memory:")
        system = MagicMock()
        system.config = JarvisConfig()
        mgr = _manager(system, store)
        mgr.register(OperatorManifest(id="a", name="A"))
        mgr.register(OperatorManifest(id="b", name="B"))
        old = store.start_run("a", started_at=time.time() - 10 * 86400)
        store.finish_run(old, status="success", success=True, inference_calls=9)
        new = store.start_run("a")
        store.finish_run(new, status="error", success=False, error="boom")
        other = store.start_run("b")
        store.finish_run(other, status="success", success=True, inference_calls=1)

        recent = mgr.collect_metrics("a", since=time.time() - 86400)
        assert recent["runs"] == 1
        assert recent["failures"] == 1
        assert recent["inference_calls"] == 0
        assert recent["last_error"] == "boom"
        assert mgr.collect_metrics("a")["runs"] == 2
        assert mgr.collect_metrics("b")["successes"] == 1

    def test_failed_tick_recorded_as_error(self, registries):
        class BrokenEngine(ScriptedEngine):
            def generate(self, messages, **kwargs):
                raise ConnectionError("engine offline")

        system = _system(BrokenEngine())
        mgr = _manager(system)
        mgr.register(
            OperatorManifest(
                id="bad", name="Bad", system_prompt="p", required_capabilities=["x"]
            )
        )
        with pytest.raises(RuntimeError, match="engine offline"):
            mgr.run_once("bad")
        metrics = mgr.collect_metrics("bad")
        assert metrics["failures"] == 1
        assert "engine offline" in metrics["last_error"]

    def test_custom_metric_recorded_via_tool(self, registries):
        engine = ScriptedEngine(
            [
                _tool_call("record_metric", {"name": "articles", "value": 3}, "c1"),
                _tool_call("record_metric", {"name": "articles"}, "c2"),
                _tool_call("record_metric", {"name": "undeclared"}, "c3"),
            ]
        )
        system = _system(engine)
        mgr = _manager(system)
        mgr.register(
            OperatorManifest(
                id="news",
                name="News",
                system_prompt="p",
                tools=["record_metric"],
                metrics=["articles", "digests"],
                required_capabilities=["memory:read"],
            )
        )
        outcome = mgr.run_tick("news")
        assert outcome.status == "success"

        metrics = mgr.collect_metrics("news")
        assert metrics["custom"] == {"articles": 4.0, "digests": 0.0}
        results = [
            tr
            for tr in outcome.result["tool_results"]
            if tr["tool_name"] == "record_metric"
        ]
        assert [tr["success"] for tr in results] == [True, True, False]
        assert "not a declared metric" in results[2]["content"]

    def test_record_metric_outside_run_fails(self):
        from openjarvis.tools.record_metric import RecordMetricTool

        assert current_operator_run() is None
        result = RecordMetricTool().execute(name="x", value=1)
        assert result.success is False
        assert "only available during an operator run" in result.content
