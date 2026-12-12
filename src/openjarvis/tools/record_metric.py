"""Record metric tool: lets a running operator report custom counters."""

from __future__ import annotations

from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


@ToolRegistry.register("record_metric")
class RecordMetricTool(BaseTool):
    """Add a value to one of the running operator's declared metrics.

    The operator is taken from the active operator run context, so the model
    cannot write counters for another operator.  Outside an operator run the
    tool returns an error instead of recording anything.
    """

    tool_id = "record_metric"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="record_metric",
            description=(
                "Record a custom metric for the current operator run. The value "
                "is added to a running total for that metric name. Only the "
                "metric names declared by the operator are accepted."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Metric name, one of the declared metrics.",
                    },
                    "value": {
                        "type": "number",
                        "description": "Amount to add (default 1).",
                    },
                },
                "required": ["name"],
            },
            category="operators",
            cost_estimate=0.0,
            latency_estimate=0.0,
            timeout_seconds=10.0,
        )

    def execute(self, **params: Any) -> ToolResult:
        from openjarvis.operators.runtime import current_operator_run

        run = current_operator_run()
        if run is None:
            return ToolResult(
                tool_name="record_metric",
                content="record_metric is only available during an operator run.",
                success=False,
            )
        name = params.get("name", "")
        value = params.get("value", 1)
        try:
            recorded = run.record_metric(name, value)
        except ValueError as exc:
            return ToolResult(
                tool_name="record_metric", content=str(exc), success=False
            )
        except Exception as exc:
            return ToolResult(
                tool_name="record_metric",
                content=f"Failed to record metric: {exc}",
                success=False,
            )
        return ToolResult(
            tool_name="record_metric",
            content=f"Recorded {name.strip()} += {recorded:g}",
            success=True,
        )


__all__ = ["RecordMetricTool"]
