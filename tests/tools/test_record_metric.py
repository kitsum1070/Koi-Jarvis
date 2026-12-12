"""Tests for the record_metric tool."""

from __future__ import annotations

import json

from openjarvis.core.types import ToolCall
from openjarvis.operators.runtime import (
    _CURRENT_RUN,
    OperatorRunContext,
    OperatorRunSpec,
)
from openjarvis.security.capabilities import (
    CapabilityPolicy,
    canonical_tool_capabilities,
)
from openjarvis.telemetry.operator_metrics import OperatorMetricsStore
from openjarvis.tools._stubs import ToolExecutor
from openjarvis.tools.record_metric import RecordMetricTool


def _context(metrics):
    store = OperatorMetricsStore(":memory:")
    spec = OperatorRunSpec(operator_id="op", metrics=metrics)
    run_id = store.start_run("op")
    return OperatorRunContext(spec, run_id=run_id, store=store), store


def test_needs_no_capability():
    assert canonical_tool_capabilities(RecordMetricTool()) == []


def test_records_through_executor_worker_thread():
    """The run context reaches the tool on the executor's worker thread."""
    ctx, store = _context(["items"])
    executor = ToolExecutor(
        [RecordMetricTool()],
        capability_policy=CapabilityPolicy(default_deny=True),
        agent_id="operative",
    )
    token = _CURRENT_RUN.set(ctx)
    try:
        result = executor.execute(
            ToolCall(
                id="1",
                name="record_metric",
                arguments=json.dumps({"name": "items", "value": 2.5}),
            )
        )
    finally:
        _CURRENT_RUN.reset(token)
    assert result.success, result.content
    assert store.custom_metric_totals("op") == {"items": 2.5}


def test_rejects_builtin_undeclared_and_bad_values():
    ctx, store = _context(["items", "runs"])
    tool = RecordMetricTool()
    token = _CURRENT_RUN.set(ctx)
    try:
        assert "built-in" in tool.execute(name="runs").content
        assert "not a declared metric" in tool.execute(name="other").content
        assert "number" in tool.execute(name="items", value="lots").content
        assert "finite" in tool.execute(name="items", value=float("nan")).content
        assert tool.execute(name="items", value="3").success
    finally:
        _CURRENT_RUN.reset(token)
    assert store.custom_metric_totals("op") == {"items": 3.0}


def test_operator_without_custom_metrics():
    ctx, _ = _context([])
    token = _CURRENT_RUN.set(ctx)
    try:
        result = RecordMetricTool().execute(name="x")
    finally:
        _CURRENT_RUN.reset(token)
    assert not result.success
    assert "declares no custom metrics" in result.content
